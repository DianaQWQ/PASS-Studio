"""Prepare differential gene lists and query DAVID's stateful Web Service.

Every invocation creates a new run directory.  Source workbooks are read only;
the user's registered email is used for authentication and is never persisted.
"""

from __future__ import annotations

import csv
import hashlib
import http.cookiejar
import math
import re
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook

from app.acetylation import load_acetyl_preprocess_result
from app.gene_annotation import load_gene_annotation_result
from app.proteomics import _read_manifest
from app.proteomics import PipelineError, RUNS_DIR, RunResult, load_preprocess_result


SOAP_ENDPOINT = (
    "https://davidbioinformatics.nih.gov/webservice/services/"
    "DAVIDWebService.DAVIDWebServiceHttpSoap11Endpoint/"
)
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SERVICE_NS = "http://service.session.sample"
ID_TYPE = "OFFICIAL_GENE_SYMBOL"
ID_TYPES = (ID_TYPE, "ENTREZ_GENE_ID")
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
AUDIT_FIELDS = ("source_row", "raw_gene_name", "gene_symbol", "decision")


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
    manifest = Path(source_dir).expanduser() / "run_info.tsv"
    if manifest.is_file() and _read_manifest(manifest).get("stage") == "gene-annotation":
        result = load_gene_annotation_result(source_dir)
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
    return result, workbook, sheet


def extract_gene_selection(
    source_dir: str | Path,
    dataset: str,
    direction: str,
    cancel_event: threading.Event | None = None,
    id_type: str = ID_TYPE,
) -> GeneSelection:
    """Read a verified preprocessing result and audit each gene-name cell."""
    _cancelled(cancel_event)
    if id_type not in ID_TYPES:
        raise PipelineError("DAVID 编号类型须为 Official Gene Symbol 或 NCBI GeneID。")
    result, workbook, sheet_name = _source(source_dir, dataset, direction)
    annotated = result.metrics.get("stage") == "gene-annotation"
    if id_type == "ENTREZ_GENE_ID" and not annotated:
        raise PipelineError("NCBI GeneID 模式需要先运行 LOC 基因注释并选择其结果目录。")
    column = "NCBI GeneID" if id_type == "ENTREZ_GENE_ID" else "Gene name annotated" if annotated else "Gene name"
    try:
        book = load_workbook(workbook, read_only=True, data_only=True)
    except Exception as exc:
        raise PipelineError(f"无法读取预处理结果 Excel：{exc}") from exc
    try:
        if sheet_name not in book.sheetnames:
            raise PipelineError(f"预处理结果缺少 {sheet_name} 工作表。")
        rows = book[sheet_name].iter_rows(values_only=True)
        headers = next(rows, None)
        if not headers or headers.count(column) != 1 or headers.count("Gene name") != 1:
            raise PipelineError(f"{sheet_name} 工作表缺少唯一的 {column} 或 Gene name 列。")
        gene_col = headers.index(column)
        original_col = headers.index("Gene name")
        status_col = headers.index("Annotation status") if annotated else None
        genes: list[str] = []
        audit: list[dict[str, str]] = []
        seen: set[str] = set()
        for position, row in enumerate(rows, start=2):
            _cancelled(cancel_event)
            raw = "" if gene_col >= len(row) or row[gene_col] is None else str(row[gene_col])
            symbol = raw.strip()
            state = str(row[status_col] or "") if status_col is not None else ""
            if annotated and (state == "ambiguous" or (id_type == "ENTREZ_GENE_ID" and state not in {"confirmed", "still_LOC"})):
                decision = "unverified_annotation"
            elif id_type == "ENTREZ_GENE_ID" and symbol and not re.fullmatch(r"[1-9]\d*", symbol):
                decision = "invalid_gene_id"
            elif not symbol or symbol.upper() in {"NA", "N/A", "NULL", "NAN"}:
                decision = "missing"
            elif re.search(r"[;,|/\r\n]|\s", symbol):
                # A composite or ambiguous cell is recorded, never silently split.
                decision = "ambiguous"
            elif symbol.casefold() in seen:
                decision = "duplicate"
            else:
                decision = "included"
                seen.add(symbol.casefold())
                genes.append(symbol)
            audit.append({
                "source_row": str(position), "raw_gene_name": str(row[original_col] or ""),
                "gene_symbol": symbol, "decision": decision,
            })
    finally:
        book.close()
    if not genes:
        raise PipelineError(
            f"{sheet_name} 没有可提交的单一基因名；请检查基因列与筛选条件。"
        )
    return GeneSelection(
        source_dir=result.run_dir,
        source_file=workbook,
        source_sha256=_digest(workbook),
        dataset=dataset.strip().lower(),
        direction=direction.strip().lower(),
        sheet=sheet_name,
        genes=tuple(genes),
        audit=tuple(audit),
        id_type=id_type, gene_column=column,
        source_species=result.metrics.get("species", "") if annotated else "",
    )


def _local(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _redact(message: str) -> str:
    return re.sub(r"[\w.+-]+@[\w.-]+", "[邮箱]", message)


class DavidSOAPClient:
    """Minimal SOAP 1.1 client; one cookie jar retains the DAVID session."""

    def __init__(self, endpoint: str = SOAP_ENDPOINT, timeout: float = 90.0) -> None:
        self.endpoint = endpoint
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def call(self, method: str, *arguments: object) -> tuple[ET.Element, bytes]:
        if method not in {
            "authenticate", "addList", "setCurrentSpecies", "getCurrentSpecies",
            "setCategories", "getChartReport", "getConversionTypes", "getSpecies",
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
            raise PipelineError(f"DAVID 服务返回 HTTP {exc.code}；请稍后重试。") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PipelineError("无法连接 DAVID Web Service；请检查网络后重试。") from exc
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
        "FDR": record.get("afdr", record.get("fdr", "")),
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


def _new_run_dir() -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        path = RUNS_DIR / f"david-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        try:
            path.mkdir()
        except FileExistsError:
            continue
        return path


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
) -> RunResult:
    """Prepare genes; optionally query DAVID and save chart-compatible CSVs.

    Online execution must be confirmed with a real registered email before its
    scientific output is treated as validated.  The default background is DAVID's.
    """
    species_name, taxid = _species_choice(species)
    if not 0 < ease_threshold <= 1 or not 1 <= min_count <= 100000:
        raise PipelineError("EASE 阈值须在 (0,1]，最小基因数须在 1–100000。")
    if not prepare_only and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip()):
        raise PipelineError("联网分析需要填写已在 DAVID Web Service 注册的邮箱。")
    selection = extract_gene_selection(source_dir, dataset, direction, cancel_event, id_type)
    if selection.source_species and selection.source_species.casefold() != species_name.casefold():
        raise PipelineError("DAVID 物种必须与基因注释时的物种一致。")
    _cancelled(cancel_event)
    run_dir = _new_run_dir()
    counts = {decision: sum(row["decision"] == decision for row in selection.audit)
              for decision in ("included", "duplicate", "missing", "ambiguous")}
    metrics = {
        "status": "prepared", "stage": "david-enrichment",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": selection.dataset, "direction": selection.direction,
        "source_dir": str(selection.source_dir),
        "source_file": str(selection.source_file),
        "source_sha256": selection.source_sha256,
        "source_sheet": selection.sheet,
        "species": species_name, "taxonomy_id": taxid,
        "id_type": id_type, "input_column": selection.gene_column, "background": "DAVID default",
        "categories": ",".join(CATEGORIES),
        "ease_threshold": str(ease_threshold), "min_count": str(min_count),
        "submitted_genes": str(len(selection.genes)),
        "duplicate_rows": str(counts["duplicate"]),
        "missing_rows": str(counts["missing"]),
        "ambiguous_rows": str(counts["ambiguous"]),
    }
    list_path = run_dir / "gene_list.csv"
    audit_path = run_dir / "gene_audit.csv"
    list_column = "gene_symbol" if id_type == ID_TYPE else "gene_id"
    _write_csv(list_path, (list_column,),
               [{list_column: name} for name in selection.genes])
    _write_csv(audit_path, AUDIT_FIELDS, selection.audit)
    files = {"基因列表 CSV": list_path, "基因检查 CSV": audit_path}
    _manifest(run_dir / "run_info.tsv", metrics)
    if prepare_only:
        metrics.update(status="complete", stage="david-list-prepared")
        _manifest(run_dir / "run_info.tsv", metrics)
        return RunResult(run_dir, metrics, files,
                         f"已准备 {len(selection.genes)} 个基因；尚未向 DAVID 提交。")

    try:
        _cancelled(cancel_event)
        client = DavidSOAPClient()
        auth, _ = client.call("authenticate", email.strip())
        if _return_text(auth).casefold() != "true":
            raise PipelineError("DAVID 未识别此邮箱；请先完成 Web Service 注册。")
        _cancelled(cancel_event)
        types, _ = client.call("getConversionTypes")
        if id_type not in ",".join(_return_values(types)):
            raise PipelineError(
                f"DAVID 当前不接受 {id_type}；未提交基因列表。"
            )
        _cancelled(cancel_event)
        added, _ = client.call(
            "addList", ",".join(selection.genes), id_type,
            f"ProMS_PASS_{selection.dataset}_{selection.direction}", 0,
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
        configured, _ = client.call("setCategories", ",".join(CATEGORIES))
        configured_categories = ",".join(_return_values(configured))
        metrics["david_categories"] = configured_categories
        if not all(category in configured_categories for category in CATEGORIES):
            raise PipelineError("DAVID 未接受全部 GO/KEGG 分类；请检查服务类别设置。")
        _cancelled(cancel_event)
        report, raw = client.call("getChartReport", ease_threshold, min_count)
        _cancelled(cancel_event)
        (run_dir / "david_chart_response.xml").write_bytes(raw)
        records = _chart_records(report)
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
        metrics["status"] = "complete"
        _manifest(run_dir / "run_info.tsv", metrics)
        return RunResult(
            run_dir, metrics, files,
            f"DAVID 分析完成：提交 {len(selection.genes)} 个基因，"
            f"DAVID 映射比例 {mapped_fraction:.1%}，"
            f"GO {len(rows['go'])} 条，KEGG {len(rows['kegg'])} 条。"
            + ("映射比例较低，请核对物种和基因名称。" if mapped_fraction < .5 else ""),
        )
    except Exception as exc:
        metrics["status"] = "cancelled" if cancel_event is not None and cancel_event.is_set() else "failed"
        metrics["error"] = _redact(str(exc))
        _manifest(run_dir / "run_info.tsv", metrics)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError("DAVID 在线分析失败；已保留基因列表供检查或手工导入。") from exc
