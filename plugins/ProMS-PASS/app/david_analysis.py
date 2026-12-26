"""Prepare differential gene lists and query DAVID's stateful Web Service.

Every invocation creates a new run directory.  Source workbooks are read only;
the registered email is used for authentication and never stored in analysis outputs.
"""

from __future__ import annotations

from app.output_paths import output_session

import csv
import hashlib
import http.cookiejar
import math
import json
import re
import ssl
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4


from app.acetylation import load_acetyl_preprocess_result
from app.legacy_results import load_legacy_annotation_result
from app.proteomics import _read_manifest
from app.proteomics import PipelineError, RUNS_DIR, RunResult, load_preprocess_result


SOAP_ENDPOINT = (
    "https://davidbioinformatics.nih.gov/webservice/services/"
    "DAVIDWebService.DAVIDWebServiceHttpSoap11Endpoint/"
)
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SERVICE_NS = "http://service.session.sample"
ID_TYPE = "OFFICIAL_GENE_SYMBOL"
CONNECTION_MODES = {"system": "跟随系统代理", "direct": "直接连接（不使用代理）"}


def validate_connection_mode(value):
    if value not in CONNECTION_MODES:
        raise PipelineError("DAVID 连接方式须为跟随系统代理或直接连接。")
    return value
ID_TYPES = (ID_TYPE, "ENTREZ_GENE_ID", "REFSEQ_PROTEIN")
CATEGORIES = (
    "GOTERM_BP_DIRECT", "GOTERM_CC_DIRECT", "GOTERM_MF_DIRECT",
    "KEGG_PATHWAY",
)
SPECIES_TAXIDS = {
    "Siniperca chuatsi": "119488",
    "Danio rerio": "7955",
    "Homo sapiens": "9606",
    "Mus musculus": "10090",
    "Rattus norvegicus": "10116",
}
CHART_FIELDS = (
    "Category", "Term", "Count", "List Total", "Pop Hits", "Pop Total",
    "P-Value", "Benjamini", "Fold Enrichment", "Bonferroni", "FDR",
    "Fisher Exact", "Full Term", "User Ids",
)
AUDIT_FIELDS = ("source_sheet", "source_row", "raw_gene_name", "gene_symbol", "decision")


@dataclass(frozen=True)
class GeneSelection:
    source_dir: Path
    source_file: Path
    source_sha256: str
    dataset: str
    direction: str
    sheet: str
    genes: tuple[str, ...]
    audit: tuple[dict[str, str], ...]
    id_type: str = ID_TYPE
    gene_column: str = "Gene name"
    source_species: str = ""


def _cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("DAVID 分析已取消；未完成的结果不可用于绘图。")


def _digest(path: Path, algorithm: str = "sha256") -> str:
    checksum = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _source(source_dir: str | Path, dataset: str, direction: str) -> tuple[RunResult, Path, str]:
    name = dataset.strip().lower()
    fold = direction.strip().lower()
    if name not in {"protein", "acetyl"}:
        raise PipelineError("富集输入类型须为 protein 或 acetyl。")
    if fold not in {"up", "down"}:
        raise PipelineError("请选择上调或下调基因。")
    from app.result_sources import resolve_result_dir
    source_dir = resolve_result_dir(source_dir, ("gene-annotation", "preprocess" if name == "protein" else "acetyl"))
    manifest = source_dir / "run_info.tsv"
    if manifest.is_file() and _read_manifest(manifest).get("stage") == "gene-annotation":
        result = load_legacy_annotation_result(source_dir)
        if result.metrics.get("dataset") != name:
            raise PipelineError("注释结果的数据类型与本次 DAVID 选择不一致。")
        sheet = result.metrics.get(fold + "_sheet", "")
        if not sheet:
            raise PipelineError("注释输入缺少唯一的上调/下调工作表，不能自动确定差异基因。")
        return result, result.files["注释结果 Excel"], sheet
    if name == "protein":
        result = load_preprocess_result(source_dir)
        workbook = result.files["差异分析表"]
        expected = result.metrics.get("pro_DE_md5", "").lower()
        if not re.fullmatch(r"[0-9a-f]{32}", expected):
            raise PipelineError("蛋白组预处理记录缺少有效的 pro_DE_md5 校验值。")
        if _digest(workbook, "md5") != expected:
            raise PipelineError("蛋白组差异分析表已发生变化，不能作为 DAVID 输入。")
        sheet = "Up" if fold == "up" else "Down"
    else:
        result = load_acetyl_preprocess_result(source_dir)
        workbook = result.files["乙酰化结果 Excel"]
        sheet = (
            "Up (FC>=1.5 & P<0.05)" if fold == "up"
            else "Down (FC<=0.667 & P<0.05)"
        )
    from app.analysis_data import table_for
    workbook, sheet = table_for(result, name, fold)
    return result, workbook, sheet


def extract_gene_selection(
    source_dir: str | Path,
    dataset: str,
    direction: str,
    cancel_event: threading.Event | None = None,
    id_type: str = ID_TYPE,
) -> GeneSelection:
    """Read a verified result; normalize RefSeq versions without editing sources."""
    from app.david_inputs import select_table
    _cancelled(cancel_event)
    selected = select_table(source_dir, dataset.strip().lower(), direction.strip().lower(), id_type, cancel_event=cancel_event)
    _cancelled(cancel_event)
    return selected


def _local(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _redact(message: str) -> str:
    message = re.sub(r"(https?://)[^/\s@]+@", r"\1[认证]@", message)
    return re.sub(r"[\w.+-]+@[\w.-]+", "[邮箱]", message)


from app.david_timing import timed_request, timed_run, timing_target, span


class DavidSOAPClient:
    """Minimal SOAP 1.1 client; one cookie jar retains the DAVID session."""

    def __init__(self, endpoint: str = SOAP_ENDPOINT, timeout: float = 90.0,
                 connection_mode: str = "system") -> None:
        self.endpoint = endpoint
        self.timeout = timeout
        self.connection_mode = validate_connection_mode(connection_mode)
        handlers = [urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())]
        if connection_mode == "direct":
            handlers.insert(0, urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)

    @timed_request
    def call(self, method: str, *arguments: object) -> tuple[ET.Element, bytes]:
        from app.runtime_progress import emit
        emit('DAVID 接口：'+method+' · '+CONNECTION_MODES[self.connection_mode], 'app/david_analysis.py → DavidSOAPClient.call')
        if method not in {
            "authenticate", "addList", "setCurrentSpecies", "getCurrentSpecies",
            "setCategories", "getChartReport", "getConversionTypes", "getSpecies",
            "getAllPopulationNames", "getCurrentPopulation", "setCurrentPopulation",
            "getCurrentList", "setCurrentList", "getListReport",
        }:
            raise ValueError(f"Unsupported DAVID method: {method}")
        envelope = ET.Element(f"{{{SOAP_NS}}}Envelope")
        body = ET.SubElement(envelope, f"{{{SOAP_NS}}}Body")
        operation = ET.SubElement(body, f"{{{SERVICE_NS}}}{method}")
        for index, argument in enumerate(arguments):
            item = ET.SubElement(operation, f"{{{SERVICE_NS}}}args{index}")
            item.text = str(argument)
        request = urllib.request.Request(
            self.endpoint,
            data=ET.tostring(envelope, encoding="utf-8", xml_declaration=True),
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": f"urn:{method}",
            },
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise PipelineError(f"DAVID {method} 返回 HTTP {exc.code}（{CONNECTION_MODES[self.connection_mode]}）；请稍后重试。") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            kind = ("TLS 连接提前关闭" if isinstance(reason, ssl.SSLEOFError) else
                    "证书验证失败" if isinstance(reason, ssl.SSLCertVerificationError) else
                    "请求超时" if isinstance(reason, TimeoutError) else "连接失败")
            suggestion = "可选择直接连接后重试。" if self.connection_mode == "system" else "请检查网络后重试。"
            raise PipelineError(f"DAVID {method}：{kind}（{CONNECTION_MODES[self.connection_mode]}）。"
                                + suggestion + " 原因：" + _redact(str(exc))) from exc
        with span("响应解析", "SOAP XML解析"):
            try:
                root = ET.fromstring(raw)
            except ET.ParseError as exc:
                raise PipelineError("DAVID 返回的 XML 无法解析。") from exc
            fault = next((item for item in root.iter() if _local(item) == "Fault"), None)
            if fault is not None:
                detail = next((item.text for item in fault.iter()
                               if _local(item) in {"faultstring", "Reason", "Text"}
                               and item.text), "未知 SOAP 错误")
                raise PipelineError("DAVID 服务错误：" + _redact(detail))
            if not any(_local(item) == f"{method}Response" for item in root.iter()):
                raise PipelineError(f"DAVID {method} 返回了非预期的服务响应。")
        return root, raw


def _return_text(root: ET.Element) -> str:
    item = next((node for node in root.iter() if _local(node) == "return"), None)
    return "" if item is None else (item.text or "").strip()


def _return_values(root: ET.Element) -> tuple[str, ...]:
    return tuple((node.text or "").strip() for node in root.iter()
                 if _local(node) == "return")


def _chart_records(root: ET.Element) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for item in root.iter():
        if _local(item) != "return":
            continue
        fields = {_local(child): (child.text or "").strip() for child in item}
        if "categoryName" in fields and "termName" in fields:
            records.append(fields)
    return records


def _numeric(value: str, field: str, record: int, *, integer: bool = False) -> str:
    try:
        number = float(value)
    except ValueError as exc:
        raise PipelineError(f"DAVID 第 {record} 条结果的 {field} 缺少有效数字。") from exc
    if not math.isfinite(number) or number < 0:
        raise PipelineError(f"DAVID 第 {record} 条结果的 {field} 超出有效范围。")
    if integer:
        if not number.is_integer():
            raise PipelineError(f"DAVID 第 {record} 条结果的 {field} 不是整数。")
        return str(int(number))
    return str(number)


def _probability(value: str, field: str, record: int) -> str:
    result = _numeric(value, field, record)
    if float(result) > 1:
        raise PipelineError(f"DAVID 第 {record} 条结果的 {field} 大于 1。")
    return result


def _fdr_probability(value: str, record: int) -> str:
    """Normalize the SOAP percentage to the 0-1 scale used by web Chart exports.

    Even an afdr below 1 is a percentage. Missing optional fields stay blank;
    the original response XML is retained without alteration.
    """
    if not value.strip():
        return ""
    percent = float(_numeric(value, "FDR 百分数", record))
    if percent > 100:
        raise PipelineError(f"DAVID 第 {record} 条结果的 FDR 百分数大于 100。")
    return str(percent / 100.0)


def _chart_row(record: dict[str, str], position: int) -> tuple[str, dict[str, str]] | None:
    category = record.get("categoryName", "").strip()
    kind = "go" if category in CATEGORIES[:3] else "kegg" if category == "KEGG_PATHWAY" else ""
    if not kind:
        return None
    term = record.get("termName", "").strip()
    pattern = r"GO:\d+" if kind == "go" else r"[A-Za-z]{2,8}\d{5}"
    match = re.search(pattern, term)
    if not match:
        raise PipelineError(f"DAVID 第 {position} 条 {category} 结果缺少稳定通路 ID。")
    full_term = term[match.start():]
    return kind, {
        "Category": category,
        "Term": full_term,
        "Count": _numeric(record.get("listHits", ""), "listHits", position, integer=True),
        "List Total": _numeric(record.get("listTotals", ""), "listTotals", position, integer=True),
        "Pop Hits": _numeric(record.get("popHits", ""), "popHits", position, integer=True),
        "Pop Total": _numeric(record.get("popTotals", ""), "popTotals", position, integer=True),
        "P-Value": _probability(record.get("ease", ""), "ease", position),
        "Benjamini": _probability(record.get("benjamini", ""), "benjamini", position),
        "Fold Enrichment": _numeric(record.get("foldEnrichment", ""), "foldEnrichment", position),
        "Bonferroni": record.get("bonferroni", ""),
        "FDR": _fdr_probability(record.get("afdr", record.get("fdr", "")), position),
        "Fisher Exact": record.get("fisher", ""),
        "Full Term": full_term,
        "User Ids": record.get("geneIds", ""),
    }


def _species_choice(species: str) -> tuple[str, str]:
    value = species.strip()
    if not value:
        raise PipelineError("请选择本次 DAVID 分析物种。")
    for name, taxid in SPECIES_TAXIDS.items():
        if value.casefold() == name.casefold() or value == taxid:
            return name, taxid
    if re.fullmatch(r"[A-Za-z][A-Za-z ._-]{1,100}", value) and " " in value:
        return value, ""
    raise PipelineError("物种须填写完整学名；常见物种也可输入其 Taxonomy ID。")


def _species_candidates(raw: str) -> tuple[tuple[str, str], ...]:
    """DAVID getSpecies returns list-order names with mapped-ID counts."""
    candidates: list[tuple[str, str]] = []
    for part in raw.split(","):
        entry = part.strip()
        if not entry:
            continue
        match = re.fullmatch(r"(.+?)\s*\((\d+)\)", entry)
        name, mapped = (match.group(1).strip(), match.group(2)) if match else (entry, "")
        candidates.append((name, mapped))
    return tuple(candidates)


def _species_index(name: str, candidates: tuple[tuple[str, str], ...]) -> int:
    for index, (candidate, _mapped) in enumerate(candidates):
        if candidate.casefold() == name.casefold():
            return index
    options = "、".join(candidate for candidate, _ in candidates[:12]) or "无"
    raise PipelineError(
        f"DAVID 未在当前基因列表中识别到 {name}；候选物种：{options}。"
    )


def _new_run_dir(dataset='protein'):
    from app.output_paths import new_run_dir
    return new_run_dir('david', dataset=dataset, root=RUNS_DIR)


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, str]] | tuple[dict[str, str], ...]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _manifest(path: Path, values: dict[str, str]) -> None:
    # The only replaced file belongs to this newly created run directory.
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(values.items())
    temp.replace(path)


from app.module_contracts import record_execution

@record_execution("david_enrichment")
@timed_run
@output_session
def run_david_analysis(
    source_dir: str | Path,
    dataset: str,
    direction: str,
    species: str,
    email: str,
    ease_threshold: float = 1.0,
    min_count: int = 2,
    cancel_event: threading.Event | None = None,
    prepare_only: bool = False,
    id_type: str = ID_TYPE,
    background_mode: str = "david",
    background_file: str = "",
    foreground_file: str = "",
    loc_policy: str = "keep",
    resume_from: str | Path | None = None,
    connection_mode: str = "system",
    analysis_mode: str = "preprocessed",
    custom_inputs: dict | None = None,
    background_import: dict | None = None,
) -> RunResult:
    """Prepare genes; optionally query DAVID and save chart-compatible CSVs.

    Online execution must be confirmed with a real registered email before its
    scientific output is treated as validated.  The default background is DAVID's.
    """
    connection_mode = validate_connection_mode(connection_mode)
    species_name, taxid = _species_choice(species)
    if not 0 < ease_threshold <= 1 or not 1 <= min_count <= 100000:
        raise PipelineError("EASE 阈值须在 (0,1]，最小基因数须在 1–100000。")
    if not prepare_only and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip()):
        raise PipelineError("联网分析需要填写已在 DAVID Web Service 注册的邮箱。")
    from app.david_inputs import select_table, apply_file, unique_source_genes
    if background_mode not in {"david", "source", "file"} or loc_policy not in {"keep", "exclude"}:
        raise PipelineError("背景选择或 LOC 策略无效。")
    if analysis_mode == "preprocessed" and background_mode == "file" and not background_file.strip():
        raise PipelineError("请选择自定义背景文件。")
    preview = None
    selected_background_digest = ""
    if analysis_mode == "custom":
        from app.david_custom import preview_inputs, require_valid
        if loc_policy!="keep":raise PipelineError("独立集合仅直接使用导入编号；LOC策略仅用于预处理结果模式。")
        custom_inputs = dict(custom_inputs or {})
        preview = preview_inputs(custom_inputs, id_type, species_name)
        require_valid(preview)
        def independent(value):
            path=Path(value['source']) if value['source']!='直接粘贴' else Path('直接粘贴')
            audit=tuple({'source_sheet':value['sheet'],'source_row':r['source_row'],'raw_gene_name':r['raw_id'],'gene_symbol':r['submitted_id'] or r['normalized_id'] or r['raw_id'],'decision':r['decision']} for r in value['audit'])
            return GeneSelection(path.parent,path,value['source_sha256'],'custom','custom',value['sheet'],tuple(value['identifiers']),audit,id_type,value['column'],species_name)
        selection=independent(preview['foreground'])
        background=independent(preview['background']) if preview['background'] else None
        dataset='custom';direction='custom';background_mode=preview['background_mode']
        foreground_file=custom_inputs.get('foreground',{}).get('path','')
        background_file=custom_inputs.get('background',{}).get('path','')
        if resume_from:raise PipelineError('独立集合请通过批处理检查点继续未完成步骤。')
    elif analysis_mode == "preprocessed":
        if direction.strip().lower() == "both":
            from app.david_pair import run_david_pair
            return run_david_pair(source_dir, dataset, species, email, ease_threshold=ease_threshold,
                min_count=min_count, cancel_event=cancel_event, prepare_only=prepare_only, id_type=id_type,
                background_mode=background_mode, background_file=background_file,
                foreground_file=foreground_file, loc_policy=loc_policy, resume_from=resume_from,
                connection_mode=connection_mode, background_import=background_import)
        if resume_from:
            raise PipelineError("方向续跑只支持上下调一起模式。")
        _cancelled(cancel_event)
        selection = select_table(source_dir, dataset, direction, id_type, background=bool(foreground_file), loc_policy=loc_policy, cancel_event=cancel_event)
        universe = selection if foreground_file else None
        if universe is None and background_mode != "david":
            universe = select_table(source_dir, dataset, direction, id_type, background=True, loc_policy=loc_policy, cancel_event=cancel_event)
        if foreground_file:
            selection = apply_file(universe, foreground_file, loc_policy)
        background = None
        if background_mode == "source": background = universe
        elif background_mode == "file":
            if background_import is not None:
                path = Path(background_file).expanduser().resolve()
                if not path.is_file():
                    raise PipelineError(f"列表文件不存在：{path}")
                selected_background_digest = _digest(path)
            background = apply_file(
                universe, background_file, loc_policy, selection=background_import, allow_external_ids=True
            )
        if background is not None:
            missing = {v.casefold() for v in selection.genes} - {v.casefold() for v in background.genes}
            if missing:
                raise PipelineError(f"分析列表有 {len(missing)} 个编号不在背景内；未提交。请对前景和背景采用相同数据集及 LOC 策略。")
    else:raise PipelineError("请选择预处理结果分析或自定义基因集分析。")
    _cancelled(cancel_event)
    for selected in (selection, background):
        if selected is not None and selected.source_species and selected.source_species.casefold() != species_name.casefold():
            raise PipelineError(f"DAVID 所选物种 {species_name} 与输入可提交编号的物种 {selected.source_species} 不一致。")
    _cancelled(cancel_event)
    run_dir = _new_run_dir(dataset)
    timing_target(run_dir, cancel_event)
    counts = {decision: sum(row["decision"] == decision for row in selection.audit)
              for decision in ("included", "duplicate", "missing", "ambiguous", "invalid_refseq", "invalid_gene_id", "unverified_annotation", "excluded_LOC")}
    metrics = {
        "status": "prepared", "stage": "david-enrichment",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": selection.dataset, "direction": selection.direction,
        "source_dir": str(selection.source_dir),
        "source_file": str(selection.source_file),
        "source_sha256": selection.source_sha256,
        "source_sheet": selection.sheet,
        "species": species_name, "taxonomy_id": taxid,
        "id_type": id_type, "input_column": selection.gene_column,
        "background": "DAVID default" if background is None else "custom",
        "background_label": "DAVID 默认背景" if background is None else "自定义背景",
        "background_mode": background_mode, "loc_policy": loc_policy,
        "connection_mode": connection_mode,
        "foreground_file": str(Path(foreground_file).resolve()) if foreground_file else "",
        "foreground_unique_source_genes": str(unique_source_genes(selection)),
        "background_ids": str(len(background.genes)) if background is not None else "",
        "background_unique_source_genes": str(unique_source_genes(background)) if background is not None else "",
        "background_sheet": background.sheet if background is not None else "",
        "background_file": str(Path(background_file).resolve()) if background_mode == "file" else "",
        "categories": ",".join(CATEGORIES),
        "ease_threshold": str(ease_threshold), "min_count": str(min_count),
        "submitted_genes": str(len(selection.genes)),
        "duplicate_rows": str(counts["duplicate"]),
        "missing_rows": str(counts["missing"]),
        "ambiguous_rows": str(counts["ambiguous"]),
        "invalid_id_rows": str(counts["invalid_refseq"] + counts["invalid_gene_id"]),
        "unverified_annotation_rows": str(counts["unverified_annotation"]),
        "excluded_LOC_rows": str(counts["excluded_LOC"]),
    }
    list_path = run_dir / "gene_list.csv"
    audit_path = run_dir / "gene_audit.csv"
    list_column = "refseq_protein" if id_type == "REFSEQ_PROTEIN" else "gene_symbol" if id_type == ID_TYPE else "gene_id"
    _write_csv(list_path, (list_column,),
               [{list_column: name} for name in selection.genes])
    _write_csv(audit_path, AUDIT_FIELDS, selection.audit)
    files = {"基因列表 CSV": list_path, "基因检查 CSV": audit_path}
    if background is not None:
        bg_path = run_dir / "background_list.csv"
        bg_audit = run_dir / "background_audit.csv"
        _write_csv(bg_path, (list_column,), [{list_column: value} for value in background.genes])
        _write_csv(bg_audit, AUDIT_FIELDS, background.audit)
        metrics["background_list_sha256"] = _digest(bg_path)
        files.update({"背景列表 CSV": bg_path, "背景检查 CSV": bg_audit})
        if selected_background_digest:
            metrics["background_column"] = background.gene_column
    for key, original in (("foreground", foreground_file), ("background", background_file if background_mode == "file" else "")):
        if original:
            import shutil
            original_path = Path(original).resolve()
            before = _digest(original_path)
            if key == "background" and selected_background_digest and before != selected_background_digest:
                raise PipelineError("读取期间自定义背景文件发生变化；请重新选择编号列。")
            snapshot = run_dir / (key + "_input" + original_path.suffix.lower())
            shutil.copyfile(original_path, snapshot)
            if _digest(snapshot) != before or _digest(original_path) != before:
                raise PipelineError("准备期间自定义输入文件发生变化；未联网提交。")
            metrics[key + "_file_sha256"] = before
    if preview is not None:
        metrics.update(analysis_mode='custom', set_name=preview['set_name'],
                       direction='custom', foreground_unique_source_genes='',background_unique_source_genes='',
                       original_rows=str(preview['foreground']['raw_count']),
                       submitted_id_count=str(preview['foreground']['unique_count']),local_issue_count=str(preview['issue_count']))
        local_counts=preview['foreground']['counts']
        metrics.update(missing_rows=str(local_counts.get('empty',0)),invalid_id_rows=str(local_counts.get('invalid',0)))
        preview_path=run_dir/'import-preview.json'
        preview_path.write_text(json.dumps({'configuration':custom_inputs,'preview':preview},ensure_ascii=False,indent=2),encoding='utf-8')
        files['导入预览与处理记录']=preview_path
        from app.david_custom import AUDIT_FIELDS as IMPORT_AUDIT_FIELDS
        for role in ('foreground','background'):
            if preview[role] is not None:
                audit_file=run_dir/(role+'_import_audit.csv')
                _write_csv(audit_file,IMPORT_AUDIT_FIELDS,preview[role]['audit']);files[role+' 导入审计']=audit_file
    _manifest(run_dir / "run_info.tsv", metrics)
    if prepare_only:
        metrics.update(status="complete", stage="david-list-prepared")
        _manifest(run_dir / "run_info.tsv", metrics)
        return RunResult(run_dir, metrics, files,
                         f"已准备 {len(selection.genes)} 个编号；背景：{metrics['background_label']}（{metrics['background_ids'] or '服务默认'}）。尚未向 DAVID 提交。")

    try:
        _cancelled(cancel_event)
        client = DavidSOAPClient(**({"connection_mode": connection_mode} if connection_mode != "system" else {}))
        auth, _ = client.call("authenticate", email.strip())
        if _return_text(auth).casefold() != "true":
            raise PipelineError("DAVID 未识别此邮箱；请先完成 Web Service 注册。")
        _cancelled(cancel_event)
        types, _ = client.call("getConversionTypes")
        if id_type not in {token.strip() for value in _return_values(types) for token in re.split(r"[,;\s]+",value) if token.strip()}:
            raise PipelineError(
                f"DAVID 当前接口未列出 {id_type}；未提交。可改用 RefSeq Protein（自动去版本号）或核验后的 NCBI GeneID。"
            )
        _cancelled(cancel_event)
        added, _ = client.call(
            "addList", ",".join(selection.genes), id_type,
            metrics.get("set_name") or f"ProMS_PASS_{selection.dataset}_{selection.direction}", 0,
        )
        add_list_return = _return_text(added)
        metrics["add_list_return"] = add_list_return
        try:
            mapped_fraction = float(add_list_return)
        except ValueError as exc:
            raise PipelineError("DAVID 未返回可解析的基因映射比例。") from exc
        if not math.isfinite(mapped_fraction) or not 0 <= mapped_fraction <= 1:
            raise PipelineError("DAVID 返回的基因映射比例超出 0–1 范围。")
        metrics["david_mapping_fraction"] = str(mapped_fraction)
        if mapped_fraction == 0:
            raise PipelineError("DAVID 未识别任何提交基因；请核对 ID 类型和物种。")
        _cancelled(cancel_event)
        available, _ = client.call("getSpecies")
        candidates = _species_candidates(_return_text(available))
        index = _species_index(species_name, candidates)
        metrics["david_species_candidates"] = _return_text(available)
        metrics["david_species_index"] = str(index)
        metrics["david_species_mapped_ids"] = candidates[index][1]
        if preview is not None:metrics["service_recognition_note"]="DAVID返回的addList映射比例及所选物种识别数量；本地格式通过不等于服务识别。"
        client.call("setCurrentSpecies", str(index))
        current, _ = client.call("getCurrentSpecies")
        current_species = _return_text(current)
        metrics["david_current_species"] = current_species
        current_indexes = tuple(part.strip() for part in current_species.split(",") if part.strip())
        if current_indexes != (str(index),):
            raise PipelineError(
                f"DAVID 当前物种序号为 {current_species or '空'}，与所选 {species_name} 不符。"
            )
        _cancelled(cancel_event)
        if background is not None:
            current_list, _ = client.call("getCurrentList")
            foreground_index = _return_text(current_list)
            if not re.fullmatch(r"\d+", foreground_index):
                raise PipelineError("无法确认 DAVID 当前前景列表；未进行背景统计。")
            bg_added, _ = client.call("addList", ",".join(background.genes), id_type,
                                      "ProMS_PASS_background", 1)
            bg_fraction = float(_return_text(bg_added))
            if not math.isfinite(bg_fraction) or not 0 < bg_fraction <= 1:
                raise PipelineError("DAVID 未识别自定义背景；已停止，未回退到默认背景。")
            metrics["background_mapping_fraction"] = str(bg_fraction)
            _cancelled(cancel_event)
            names, _ = client.call("getAllPopulationNames")
            population_names = _return_text(names)
            populations = _species_candidates(population_names)
            bg_index = _species_index("ProMS_PASS_background", populations)
            client.call("setCurrentList", foreground_index)
            # Restore and verify the foreground species after uploading the background.
            available, _ = client.call("getSpecies")
            index = _species_index(species_name, _species_candidates(_return_text(available)))
            client.call("setCurrentSpecies", str(index))
            current, _ = client.call("getCurrentSpecies")
            if _return_text(current) != str(index):
                raise PipelineError("上传背景后前景物种验证失败。")
            active, _ = client.call("getCurrentList")
            if _return_text(active) != foreground_index:
                raise PipelineError("上传背景后前景列表验证失败。")
            client.call("setCurrentPopulation", str(bg_index))
        else:
            names, _ = client.call("getAllPopulationNames")
            population_names = _return_text(names)
        active_population, _ = client.call("getCurrentPopulation")
        population_index = _return_text(active_population)
        populations = _species_candidates(population_names)
        if not population_index.isdigit() or int(population_index) >= len(populations):
            raise PipelineError("DAVID 返回的当前背景序号无效。")
        if background is not None and population_index != str(bg_index):
            raise PipelineError("DAVID 未启用所选自定义背景；已停止，未回退到默认背景。")
        metrics["david_population_index"] = population_index
        metrics["david_population_name"] = populations[int(population_index)][0]
        metrics["david_population_candidates"] = population_names
        _cancelled(cancel_event)
        configured, _ = client.call("setCategories", ",".join(CATEGORIES))
        configured_categories = ",".join(_return_values(configured))
        metrics["david_categories"] = configured_categories
        if not all(category in configured_categories for category in CATEGORIES):
            raise PipelineError("DAVID 未接受全部 GO/KEGG 分类；请检查服务类别设置。")
        _cancelled(cancel_event)
        report, raw = client.call("getChartReport", ease_threshold, min_count)
        _cancelled(cancel_event)
        (run_dir / "david_chart_response.xml").write_bytes(raw)
        with span("响应解析", "富集结果解析"):
            records = _chart_records(report)
            metrics.update(fdr_source_unit="percent", fdr_output_unit="probability_0_1",
                           fdr_conversion="divide_by_100")
            rows: dict[str, list[dict[str, str]]] = {"go": [], "kegg": []}
            for position, record in enumerate(records, start=1):
                _cancelled(cancel_event)
                parsed = _chart_row(record, position)
                if parsed is not None:
                    kind, row = parsed
                    rows[kind].append(row)
        for kind, label in (("go", "GO Chart"), ("kegg", "KEGG Chart")):
            _cancelled(cancel_event)
            path = run_dir / f"{kind}_chart.csv"
            _write_csv(path, CHART_FIELDS, rows[kind])
            files[label] = path
            metrics[f"{kind}_terms"] = str(len(rows[kind]))
        _cancelled(cancel_event)
        from app.pathway_gene_names import write_chart_workbook
        chart_file = run_dir / "DAVID_results.xlsx"
        write_chart_workbook(chart_file, {metrics.get('set_name',selection.direction): rows['go'] + rows['kegg']},
                             '' if preview else source_dir, 'custom' if preview else selection.dataset, species_name, id_type,
                             custom_preview=preview)
        files["富集结果 Excel"] = chart_file
        _cancelled(cancel_event)
        metrics["status"] = "complete"
        if preview is not None and not records:metrics["result_note"]="计算正常完成，无富集条目（EASE="+str(ease_threshold)+", Count≥"+str(min_count)+"）"
        _manifest(run_dir / "run_info.tsv", metrics)
        return RunResult(
            run_dir, metrics, files,
            f"DAVID 分析完成：提交 {len(selection.genes)} 个编号，"
            f"DAVID 映射比例 {mapped_fraction:.1%}，所选物种识别数量 {metrics['david_species_mapped_ids']}（服务返回口径），"
            f"GO {len(rows['go'])} 条，KEGG {len(rows['kegg'])} 条。背景：{metrics['david_population_name']}。"
            + ("映射比例较低，请核对物种和基因名称。" if mapped_fraction < .5 else ""),
        )
    except Exception as exc:
        metrics["status"] = "cancelled" if cancel_event is not None and cancel_event.is_set() else "failed"
        metrics["error"] = _redact(str(exc))
        if preview is not None:
            metrics['failure_kind']=('service_unrecognized' if '未识别任何' in str(exc) else 'unsupported_identifier_type' if '当前接口' in str(exc) else 'network_or_service')
        _manifest(run_dir / "run_info.tsv", metrics)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError("DAVID 在线分析失败；已保留基因列表供检查或手工导入。") from exc
