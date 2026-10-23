"""Add conservative species-specific gene annotations without changing inputs."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import threading
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from app.acetylation import load_acetyl_preprocess_result
from app.gene_reference import (GeneReference, check_cancelled, download_species_reference,
                                read_reference, write_reference, REFSEQ_PATTERN)
from app.proteomics import (RUNS_DIR, PipelineError, RunResult, _read_manifest,
                           load_preprocess_result)

ADDED_COLUMNS = ("Gene name annotated", "NCBI GeneID", "Annotation status",
                 "Annotation source", "Candidate symbols", "Protein functional annotation")
AUDIT_COLUMNS = ("sheet", "source_row", "original_gene", "protein_accession", *ADDED_COLUMNS)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source(source: str | Path, dataset: str) -> Path:
    path = Path(source).expanduser().resolve()
    if path.is_dir():
        result = load_preprocess_result(path) if dataset == "protein" else load_acetyl_preprocess_result(path)
        path = result.files["差异分析表" if dataset == "protein" else "乙酰化结果 Excel"]
        if dataset == "protein" and hashlib.md5(path.read_bytes()).hexdigest() != result.metrics.get("pro_DE_md5"):
            raise PipelineError("蛋白组差异表校验失败，不能进行基因注释。")
    if not path.is_file() or path.suffix.lower() != ".xlsx":
        raise PipelineError("请选择完整预处理结果目录或包含 Gene name 列的 Excel。")
    return path


def _functional(description: str) -> str:
    description = re.sub(r"\s*\[[^\[\]]+\]\s*$", "", description.strip())
    return re.sub(r"\s+isoform\s+\S+\s*$", "", description, flags=re.I).strip()


def _index(records: list[GeneReference], taxid: str):
    scoped = [r for r in records if r.tax_id == taxid]
    if not scoped:
        raise PipelineError("参考文件中没有所选物种的记录，请核对 Taxonomy ID。")
    by_id, by_name, by_protein = defaultdict(list), defaultdict(list), defaultdict(list)
    for record in scoped:
        by_id[record.gene_id].append(record)
        for name in (record.symbol, *record.synonyms):
            if name:
                by_name[name.casefold()].append(record)
        for accession in record.protein_accession:
            by_protein[accession.upper()].append(record)
            by_protein[accession.upper().partition(".")[0]].append(record)
    return scoped, by_id, by_name, by_protein


def _annotate(gene: str, protein: str, description: str, indexes) -> tuple[str, ...]:
    _records, by_id, by_name, by_protein = indexes
    loc = re.fullmatch(r"LOC(\d+)", gene, re.I)
    raw_id = loc.group(1) if loc else ""
    hits = list(by_id.get(raw_id, ())) if loc else list(by_name.get(gene.casefold(), ()))
    protein_hits = []
    for accession in REFSEQ_PATTERN.findall(protein):
        protein_hits.extend(by_protein.get(accession.upper(), ()) or
                            by_protein.get(accession.upper().partition(".")[0], ()))
    if hits and protein_hits and {r.gene_id for r in hits} != {r.gene_id for r in protein_hits}:
        hits += protein_hits
    elif not hits:
        hits = protein_hits
    unique = {(r.gene_id, r.symbol): r for r in hits}
    candidates = sorted({name for r in unique.values() for name in (r.symbol, *r.synonyms)
                         if name and not re.fullmatch(r"LOC\d+", name, re.I)})
    functional = _functional(description)
    if not gene or re.search(r"[;,|\s]", gene):
        return gene, "", "ambiguous" if gene else "unmatched", "input", ";".join(candidates), functional
    if len(unique) > 1:
        return gene, "", "ambiguous", "multiple reference matches", ";".join(candidates), functional
    if not unique:
        return gene, raw_id, "unverified_id" if loc else "unmatched", "input Protein description", "", functional
    match = next(iter(unique.values()))
    symbol = match.symbol.strip()
    official = bool(symbol and not re.fullmatch(r"LOC\d+", symbol, re.I))
    if official and re.search(r"[;,|\s]", symbol):
        return gene, "", "ambiguous", match.source, ";".join(candidates), functional
    annotated = symbol if official else gene
    status = "confirmed" if official else "still_LOC" if loc else "confirmed"
    return annotated, match.gene_id, status, match.source, ";".join(candidates), match.description or functional


def _manifest(folder: Path, metrics: dict[str, str]) -> None:
    with (folder / "run_info.tsv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(metrics.items())


from app.module_contracts import record_execution

@record_execution("gene_annotation")
def run_gene_annotation(source: str | Path, dataset: str, species: str,
                        taxonomy_id: str, reference_file: str | Path = "",
                        cancel_event: threading.Event | None = None) -> RunResult:
    if dataset not in {"protein", "acetyl"} or not species.strip():
        raise PipelineError("请选择数据类型并填写研究物种学名。")
    taxid = str(taxonomy_id).strip()
    if not taxid.isdigit() or int(taxid) <= 0:
        raise PipelineError("NCBI Taxonomy ID 必须为正整数。")
    known = {"siniperca chuatsi": "119488", "danio rerio": "7955", "homo sapiens": "9606",
             "mus musculus": "10090", "rattus norvegicus": "10116"}
    if species.strip().casefold() in known and known[species.strip().casefold()] != taxid:
        raise PipelineError("物种学名与 Taxonomy ID 不一致。")
    check_cancelled(cancel_event)
    workbook = _source(source, dataset)
    original_hash = _sha(workbook)
    records = read_reference(reference_file, cancel_event) if str(reference_file).strip() else download_species_reference(taxid, cancel_event)
    indexes = _index(records, taxid)
    check_cancelled(cancel_event)
    book = load_workbook(workbook, data_only=False)
    relevant = []
    for sheet in book:
        headers = [cell.value for cell in sheet[1]]
        if "Gene name" in headers:
            if headers.count("Gene name") != 1 or set(ADDED_COLUMNS).intersection(headers):
                book.close()
                raise PipelineError("输入含重复基因列或已经包含注释列；请选择原预处理结果。")
            relevant.append((sheet, headers))
    if not relevant:
        book.close()
        raise PipelineError("Excel 的首行没有找到唯一的 Gene name 列。")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    folder = RUNS_DIR / f"gene-annotation-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    folder.mkdir()
    snapshot_dir = folder / "source"
    snapshot_dir.mkdir()
    snapshot = snapshot_dir / workbook.name
    shutil.copyfile(workbook, snapshot)
    metrics = {"status": "running", "stage": "gene-annotation", "dataset": dataset,
               "species": species.strip(), "taxonomy_id": taxid,
               "created_at": datetime.now().isoformat(timespec="seconds"),
               "source_workbook": str(workbook), "source_sha256": original_hash,
               "source_snapshot": str(snapshot.relative_to(folder)),
               "reference_records": str(len(indexes[0]))}
    audits = []
    cache = {}
    base_name = next((name for name in ("All", "All_Filtered", "Merged_Data")
                      if name in {sheet.title for sheet, _ in relevant}), relevant[0][0].title)
    base_counts = Counter()
    try:
        reference = folder / "reference.csv"
        write_reference(reference, indexes[0])
        metrics["reference_sha256"] = _sha(reference)
        for sheet, headers in relevant:
            check_cancelled(cancel_event)
            gene_col = headers.index("Gene name") + 1
            protein_col = next((headers.index(n) + 1 for n in ("Protein accession", "ACE protein accession") if n in headers), None)
            description_col = headers.index("Protein description") + 1 if "Protein description" in headers else None
            for column, name in enumerate(ADDED_COLUMNS, len(headers) + 1):
                cell = sheet.cell(1, column, name)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="284A72")
            for row in range(2, sheet.max_row + 1):
                check_cancelled(cancel_event)
                gene = str(sheet.cell(row, gene_col).value or "").strip()
                protein = str(sheet.cell(row, protein_col).value or "") if protein_col else ""
                description = str(sheet.cell(row, description_col).value or "") if description_col else ""
                key = (gene, protein, description)
                if key not in cache:
                    cache[key] = _annotate(gene, protein, description, indexes)
                values = cache[key]
                for column, value in enumerate(values, len(headers) + 1):
                    sheet.cell(row, column, value).data_type = "s"
                audits.append(dict(zip(AUDIT_COLUMNS, (sheet.title, str(row), gene, protein, *values))))
                if sheet.title == base_name:
                    base_counts[values[2]] += 1
                    base_counts["rows"] += 1
                    if re.fullmatch(r"LOC\d+", gene, re.I):
                        base_counts["loc_rows"] += 1
                        if values[2] == "confirmed" and values[0] != gene:
                            base_counts["loc_named"] += 1
            for direction in ("up", "down"):
                if sheet.title.casefold() == direction or sheet.title.casefold().startswith(direction + " ("):
                    if metrics.get(direction + "_sheet"):
                        raise PipelineError("输入存在多个同方向工作表，无法唯一衔接 DAVID。")
                    metrics[direction + "_sheet"] = sheet.title
        output = folder / "annotated_results.xlsx"
        check_cancelled(cancel_event)
        book.save(output)
        book.close()
        if _sha(workbook) != original_hash or _sha(snapshot) != original_hash:
            raise PipelineError("注释期间源工作簿发生变化，请重新运行。")
        audit = folder / "annotation_audit.csv"
        with audit.open("x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=AUDIT_COLUMNS)
            writer.writeheader()
            writer.writerows(audits)
        check_cancelled(cancel_event)
        metrics.update({key: str(value) for key, value in base_counts.items()})
        metrics.update(status="complete", base_sheet=base_name,
                       annotated_workbook_sha256=_sha(output), audit_sha256=_sha(audit))
        _manifest(folder, metrics)
        log = f"基因注释完成：{base_counts['rows']} 行，LOC {base_counts['loc_rows']} 行，其中 {base_counts['loc_named']} 行获得已确认名称。原始 Gene name 和统计量保留。"
        (folder / "annotation.log").write_text(log, encoding="utf-8")
        return RunResult(folder, metrics, {"注释结果 Excel": output, "映射明细 CSV": audit, "注释参考": reference}, log)
    except Exception as exc:
        book.close()
        metrics.update(status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed", error=str(exc))
        if not (folder / "run_info.tsv").exists():
            _manifest(folder, metrics)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"基因注释失败：{exc}") from exc


def load_gene_annotation_result(path: str | Path) -> RunResult:
    folder = Path(path).expanduser().resolve()
    if not (folder / "run_info.tsv").is_file():
        raise PipelineError("基因注释目录缺少运行记录。")
    metrics = _read_manifest(folder / "run_info.tsv")
    if metrics.get("stage") != "gene-annotation" or metrics.get("status") != "complete":
        raise PipelineError("该目录不是已完成的基因注释结果。")
    files = {"注释结果 Excel": folder / "annotated_results.xlsx", "映射明细 CSV": folder / "annotation_audit.csv", "注释参考": folder / "reference.csv"}
    for label, key in (("注释结果 Excel", "annotated_workbook_sha256"), ("映射明细 CSV", "audit_sha256"), ("注释参考", "reference_sha256")):
        if not files[label].is_file() or _sha(files[label]) != metrics.get(key):
            raise PipelineError(f"基因注释文件校验失败：{label}")
    snapshot = (folder / metrics.get("source_snapshot", "")).resolve()
    if not snapshot.is_relative_to(folder) or not snapshot.is_file() or _sha(snapshot) != metrics.get("source_sha256"):
        raise PipelineError("基因注释的原始快照校验失败。")
    original = Path(metrics["source_workbook"])
    if original.is_file() and _sha(original) != metrics.get("source_sha256"):
        raise PipelineError("原始输入已变化；请选择与当前数据一致的新注释结果。")
    return RunResult(folder, metrics, files, "已核验基因注释结果。")
