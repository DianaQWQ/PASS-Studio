"""Read MaxQuant TSV results and export the two upstream input workbooks.

No normalization, imputation, protein correction, FC or statistical tests run
here. Experimental tables and original research code are always read-only.
"""
from __future__ import annotations

from app.output_paths import output_session

import csv
import hashlib
import json
import math
import re
import shutil
import tempfile
import threading
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from app.maxquant_peptides import PeptideDetails, literal_cell
from app.maxquant_flags import is_decoy
from app.module_contracts import record_execution
from app.maxquant_reference import search_reference, fasta_annotations, ncbi_annotations
from app.proteomics import RUNS_DIR, PipelineError, RunResult

PROTEIN_META = ("Protein accession", "Protein description", "Gene name", "Unique peptides")
ACE_META = ("Protein accession", "Position", "Amino acid", "Protein description", "Gene name", "Modified sequence")
DEFAULTS = {"mode": "both", "localization_min": "0.75", "min_unique_peptides": "0",
            "remove_reverse": "true", "remove_contaminants": "true", "remove_site_only": "true",
            "reference_file": "", "fasta_file": ""}


@dataclass(frozen=True)
class SampleMap:
    experiment: str
    group: str  # case, control, exclude


def cancelled(event):
    if event is not None and event.is_set():
        raise PipelineError("MaxQuant 整理已取消；未完成表格不能用于预处理。")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _natural(text):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", text)]


def _split(text):
    return tuple(dict.fromkeys(v.strip() for v in str(text or "").split(";") if v.strip()))


def _header(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        fields = next(csv.reader(stream, delimiter="\t"), [])
    if not fields or len(fields) != len(set(fields)) or any(not f for f in fields):
        raise PipelineError(f"{path.name} 表头为空或重复。")
    return fields


from app.david_timing import timed_step

@timed_step('识别MaxQuant目录')
def inspect_maxquant(source):
    selected = Path(source).expanduser().resolve()
    if selected.is_file():
        selected = selected.parent
    choices = (selected, selected / "txt", selected / "combined/txt", selected / "results/combined/txt")
    txt = next((p for p in choices if (p/"proteinGroups.txt").is_file() or (p/"Acetyl (K)Sites.txt").is_file()), None)
    if txt is None:
        raise PipelineError("未找到 proteinGroups.txt 或 Acetyl (K)Sites.txt。请选择 MaxQuant 工程、results、combined 或 txt 文件夹。")
    tables = {}
    for key, name, prefix in (("protein", "proteinGroups.txt", "LFQ intensity "), ("acetyl", "Acetyl (K)Sites.txt", "Intensity ")):
        path = txt / name
        if path.is_file():
            header = _header(path)
            samples = [h[len(prefix):] for h in header if h.startswith(prefix) and not re.search(r"___\d+$", h)]
            tables[key] = {"path": str(path), "columns": header, "samples": samples}
    all_samples = sorted({s for table in tables.values() for s in table["samples"]}, key=_natural)
    mapping = []
    for sample in all_samples:
        lowered = sample.casefold()
        group = "control" if re.match(r"^(con|ctrl|control)(?:[_\- .]|\d|$)", lowered) else "case" if re.match(r"^(scrav|case|treat|treated)(?:[_\- .]|\d|$)", lowered) else "exclude"
        mapping.append(asdict(SampleMap(sample, group)))
    return {"txt_dir": str(txt), "tables": tables, "samples": all_samples, "sample_mapping": mapping, "search_reference": search_reference(txt)}


def settings(values=None):
    supplied = dict(values or {})
    if set(supplied)-set(DEFAULTS):
        raise PipelineError("MaxQuant 未知参数："+"、".join(sorted(set(supplied)-set(DEFAULTS))))
    out = {**DEFAULTS, **{key: str(value).strip() for key, value in supplied.items()}}
    if out["mode"] not in ("both", "protein", "acetyl"):
        raise PipelineError("整理类型须为 both/protein/acetyl。")
    for key in ("remove_reverse", "remove_contaminants", "remove_site_only"):
        if out[key] not in ("true", "false"):
            raise PipelineError(key+" 须为 true/false。")
    try:
        probability = float(out["localization_min"]); peptides = float(out["min_unique_peptides"])
    except ValueError as error:
        raise PipelineError("位点概率和最少特异肽段须为数字。") from error
    if not math.isfinite(probability) or not 0 <= probability <= 1:
        raise PipelineError("位点定位概率须在 0–1 之间。")
    if not math.isfinite(peptides) or peptides < 0 or not peptides.is_integer():
        raise PipelineError("最少特异肽段须为非负整数。")
    return out


def selected_samples(info, mapping, mode):
    maps = tuple(SampleMap(**m) if isinstance(m, dict) else m for m in (mapping if mapping is not None else info["sample_mapping"]))
    if not all(isinstance(m, SampleMap) and m.group in ("case", "control", "exclude") for m in maps):
        raise PipelineError("样本分组须为实验组、对照组或不使用。")
    if len({m.experiment for m in maps}) != len(maps) or any(m.experiment not in info["samples"] for m in maps):
        raise PipelineError("样本映射重复或包含不存在的实验。")
    ordered = tuple(m for group in ("case", "control") for m in maps if m.group == group)
    counts = [sum(m.group == group for m in ordered) for group in ("case", "control")]
    if min(counts) < 2:
        raise PipelineError("每组至少选择两个样本；自动识别不了的样本请手动分组。")
    if mode != "protein" and counts != [3, 3]:
        raise PipelineError("当前乙酰化预处理要求两组各三重复；请映射三个实验和三个对照样本。")
    for key in (("protein", "acetyl") if mode == "both" else (mode,)):
        if key not in info["tables"]:
            raise PipelineError("所选整理类型缺少 "+("proteinGroups.txt" if key == "protein" else "Acetyl (K)Sites.txt"))
        missing = {m.experiment for m in ordered}-set(info["tables"][key]["samples"])
        if missing:
            raise PipelineError(key+" 缺少样本强度列："+"、".join(sorted(missing)))
    canonical = []; n = Counter()
    for sample in ordered:
        n[sample.group] += 1
        canonical.append(("SCRaV" if sample.group == "case" else "Con")+f"_{n[sample.group]}")
    return ordered, canonical


def _number(text, label, row, *, missing_zero=False, integer=False):
    value = str(text or "").strip()
    if value.upper() in ("", "NA", "N/A") and missing_zero:
        return 0.0
    try:
        number = float(value)
    except (ValueError, TypeError) as error:
        raise PipelineError(f"{label} 第{row}行不是有效数字。") from error
    if not math.isfinite(number) or number < 0 or (integer and not number.is_integer()):
        raise PipelineError(f"{label} 第{row}行须为有限非负"+("整数。" if integer else "数。"))
    return int(number) if integer else number


class Annotations:
    def __init__(self):
        self.exact = defaultdict(set); self.versionless = defaultdict(set); self.descriptions = {}; self.gene_ids = defaultdict(set)
    def add(self, accession, gene, description="", gene_id=""):
        accession = str(accession or "").strip(); gene = str(gene or "").strip()
        if not accession:
            return
        self.gene_ids[accession].add(str(gene_id or "").strip())
        if gene:
            self.exact[accession].add(gene)
            self.versionless[re.sub(r"\.\d+$", "", accession)].add(gene)
        if description:
            self.descriptions.setdefault(accession, str(description))
    def lookup(self, accession):
        names = self.exact.get(accession)
        if names and len(names) == 1:
            return next(iter(names)), "ncbi_reference_exact"
        return "", "reference_ambiguous" if names else "unmapped"

    def lookup_geneid(self, accession):
        values = self.gene_ids.get(accession)
        candidates = ";".join(sorted(v for v in values or () if v))
        if values is None: return "", "unmapped", candidates
        if len(values) > 1: return "", "reference_conflict" if "" not in values else "reference_incomplete", candidates
        value = next(iter(values))
        if not value: return "", "reference_missing_geneid", candidates
        if not re.fullmatch(r"[1-9]\d*", value): return "", "reference_invalid_geneid", candidates
        return value, "ncbi_reference_exact", candidates


@timed_step('读取同物种注释')
def read_annotations(path, event=None, expected_assembly=""):
    annotations = Annotations()
    for accession,gene,description,gene_id in ncbi_annotations(path,event,expected_assembly,include_geneid=True):
        annotations.add(accession,gene,description,gene_id)
    return annotations


def _description(row, accession):
    for item in str(row.get("Fasta headers", "")).split(";"):
        item = item.strip().lstrip(">")
        token, _, description = item.partition(" ")
        if token == accession or accession in token.split("|"):
            return description
    return str(row.get("Protein names", row.get("Protein description", "")) or "")


def _gene(row, accession, annotations):
    gene, status = annotations.lookup(accession)
    if gene:
        return gene, status
    # Do not override an explicitly contradictory reference with a guessed name.
    if status == "reference_ambiguous":
        return accession, status
    raw = _split(row.get("Gene names", row.get("Gene name", "")))
    if len(raw) == 1:
        return raw[0], "maxquant_gene"
    description = _description(row, accession)
    match = re.search(r"(?:\bGN=|\[gene=)([^\s\];]+)", description)
    if match:
        return match.group(1), "fasta_explicit_gene"
    loci = set(re.findall(r"\bLOC\d+\b", description))
    if len(loci) == 1:
        return next(iter(loci)), "fasta_explicit_LOC"
    return accession, "accession_placeholder"


def _flags(row, values, protein):
    reasons = []
    # Classify the row by MaxQuant's own flags, never by candidate accession prefixes.
    if values["remove_reverse"] == "true" and is_decoy(row):
        reasons.append("reverse")
    if values["remove_contaminants"] == "true" and row.get("Potential contaminant", row.get("Contaminant")) == "+":
        reasons.append("contaminant")
    if protein and values["remove_site_only"] == "true" and row.get("Only identified by site") == "+":
        reasons.append("only_identified_by_site")
    return reasons


@timed_step('整理Excel导出')
def _workbook(path, header, rows, title="", peptide_details=None):
    # Stream the large second part while keeping the scientific input sheet first.
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Sheet1")
    header_row = 2 if title else 1
    sheet.freeze_panes = f"E{header_row+1}" if not title else f"G{header_row+1}"
    for letter, width in (("A",26),("B",42 if not title else 12),("C",22),("D",18 if not title else 48)):
        sheet.column_dimensions[letter].width = width
    sheet.row_dimensions[header_row].height = 28
    partial = Path(path).with_suffix(".partial.xlsx")
    try:
        if title:
            sheet.append([literal_cell(sheet, title)])
        sheet.append([literal_cell(sheet, value, header=True) for value in header])
        count = 0
        for row in rows:
            sheet.append([literal_cell(sheet, value) for value in row])
            count += 1
        sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(header))}{count+header_row}"
        if peptide_details is not None:
            peptide_details.append_to(book)
        if Path(path).exists():
            raise PipelineError("输出工作簿已存在，未覆盖："+str(path))
        from app.david_timing import span
        from app.runtime_progress import emit
        emit('工作簿压缩保存', 'app.maxquant_import._workbook')
        with span('Excel导出', 'MaxQuant工作簿压缩保存', location='app.maxquant_import._workbook/save'):
            book.save(partial)
        cancelled(peptide_details.event if peptide_details else None)
        partial.replace(path)
    finally:
        for output_sheet in book.worksheets:
            if not output_sheet.closed:
                output_sheet.close()
            writer = output_sheet._writer
            if writer is not None and Path(writer.out).exists():
                writer.cleanup()
        book.close()
        if partial.exists():
            partial.unlink()


def _tsv(path, values):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t"); writer.writerow(("key", "value")); writer.writerows(values.items())


@record_execution("maxquant_import")
@output_session
def run_maxquant_import(source_dir, sample_mapping=None, options=None, cancel_event: threading.Event | None = None):
    """Export pro/ace without applying any downstream preprocessing math."""
    values = settings(options); info = inspect_maxquant(source_dir)
    for key in ("reference_file","fasta_file"):
        if not values[key]:values[key]=info["search_reference"].get(key,"")
    samples, canonical = selected_samples(info, sample_mapping, values["mode"])
    cancelled(cancel_event)
    targets = ("protein", "acetyl") if values["mode"] == "both" else (values["mode"],)
    paths = {key: Path(info["tables"][key]["path"]) for key in targets}
    for key, name in (("peptide_evidence", "evidence.txt"), ("peptide_index", "peptides.txt")):
        candidate = Path(info["txt_dir"]) / name
        if candidate.is_file():
            paths[key] = candidate
    if values["fasta_file"]:
        paths["search_fasta"] = Path(values["fasta_file"]).expanduser().resolve()
        if not paths["search_fasta"].is_file():raise PipelineError("本次搜索 FASTA 不存在。")
    if values["reference_file"]:
        paths["annotation_reference"] = Path(values["reference_file"]).expanduser().resolve()
        if not paths["annotation_reference"].is_file():
            raise PipelineError("注释参照不存在。")
    from app.runtime_progress import emit
    emit('校验 MaxQuant 输入与参考文件', 'app/maxquant_import.py → digest')
    from app.resume_store import input_digest
    from app.david_timing import span
    input_bytes = sum(path.stat().st_size for path in set(paths.values()))
    with span('步骤', f'MaxQuant读取输入SHA256：{len(set(paths.values()))}文件，{input_bytes}字节', location='app.maxquant_import.run_maxquant_import'):
        hashes = {key: input_digest(path) for key, path in paths.items()}
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    from app.output_paths import new_run_dir
    folder = new_run_dir('maxquant', dataset=values['mode'], root=RUNS_DIR)
    metrics = {"stage":"maxquant_import", "status":"running", "mode":values["mode"], "source_dir":info["txt_dir"]}
    files = {}; counts = Counter()
    warnings = ["本模块只整理表格，不进行归一化、缺失值填补、蛋白丰度矫正或差异检验。"]
    try:
        emit('读取 FASTA 和同版注释', 'app/maxquant_reference.py')
        fasta = fasta_annotations(values["fasta_file"], cancel_event)
        annotations = read_annotations(values["reference_file"], cancel_event, info["search_reference"].get("assembly", ""))
        for accession,(gene,description,_) in fasta.items():
            if description:annotations.descriptions.setdefault(accession,description)
        emit('保存原始输入快照', 'app/maxquant_import.py → source')
        snapshot = folder/"source"; snapshot.mkdir(); snapshot_paths = {}
        for key, path in paths.items():
            cancelled(cancel_event)
            target = snapshot/(path.name if key in targets or key in ("peptide_evidence", "peptide_index") else key+"".join(path.suffixes))
            shutil.copyfile(path,target); snapshot_paths[key]=str(target)
        if fasta:
            with (snapshot/"search-fasta-headers.tsv").open("x",encoding="utf-8-sig",newline="") as stream:
                writer=csv.writer(stream,delimiter="\t");writer.writerow(("accession","explicit_gene","description","full_header"));writer.writerows((acc,*value) for acc,value in fasta.items())
        def peptide_annotation(accession):
            gene, status = _gene({}, accession, annotations)
            if status == "accession_placeholder" and accession in fasta and fasta[accession][0]:
                gene = fasta[accession][0]
            return gene, annotations.descriptions.get(accession, "")
        peptide_details = PeptideDetails(snapshot_paths.get("peptide_evidence"),
            snapshot_paths.get("peptide_index"),
            {sample.experiment: name for sample, name in zip(samples, canonical)},
            values, peptide_annotation, cancel_event)
        warnings.extend(peptide_details.warnings)
        audit_path = folder/"整理明细.csv"
        audit_fields = ("table","source_row","maxquant_id","status","reasons","output_excel_row","representative_accession","gene","gene_source","all_proteins","positions","localization_probability","NCBI GeneID","gene_id_status","gene_id_candidates","gene_id_source")
        with audit_path.open("x", encoding="utf-8-sig", newline="") as audit_stream:
            audit = csv.DictWriter(audit_stream, fieldnames=audit_fields); audit.writeheader()
            for key in targets:
                protein = key == "protein"; table = info["tables"][key]
                columns = table["columns"]
                required = ("Protein IDs","Majority protein IDs","Unique peptides") if protein else ("Proteins","Amino acid")
                if set(required)-set(columns):
                    raise PipelineError(table["path"]+" 缺少必要列："+"、".join(sorted(set(required)-set(columns))))
                if not protein and not ({"Protein","Position"} <= set(columns) or {"Leading proteins","Positions within proteins"} <= set(columns)):
                    raise PipelineError("位点表缺少代表蛋白和相应位置列。")
                if not protein and float(values["localization_min"]) > 0 and not any(k in columns for k in ("Localization prob","Localization probability")):
                    raise PipelineError("位点表缺少定位概率列；请提供该列或将阈值设为0。")
                output = []; seen = set()
                with paths[key].open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream, delimiter="\t")
                    for row_number, row in enumerate(reader, 2):
                        cancelled(cancel_event)
                        if None in row or any(v is None for v in row.values()):
                            raise PipelineError(f"{paths[key].name} 第{row_number}行列数与表头不同。")
                        if not any(row.values()):
                            continue
                        counts[key+"_input"] += 1
                        reasons = _flags(row, values, protein)
                        proteins = _split(row.get("Protein IDs" if protein else "Proteins"))
                        representative = _split(row.get("Majority protein IDs" if protein else "Protein"))
                        if not representative and not protein:
                            representative = _split(row.get("Leading proteins"))
                        accession = representative[0] if representative else (proteins[0] if protein and proteins else "")
                        probability_text = str(row.get("Localization prob", row.get("Localization probability", "")))
                        if not reasons and not protein:
                            if row.get("Amino acid") != "K":
                                reasons.append("not_lysine_acetylation")
                            if float(values["localization_min"]) > 0:
                                if not probability_text:
                                    reasons.append("missing_localization_probability")
                                else:
                                    probability = _number(probability_text, "Localization prob", row_number)
                                    if probability > 1:
                                        raise PipelineError(f"第{row_number}行定位概率超过1。")
                                    if probability < float(values["localization_min"]):
                                        reasons.append("low_localization_probability")
                        if not reasons and (not accession or accession not in proteins):
                            reasons.append("missing_or_inconsistent_representative")
                        gene, gene_status = _gene(row, accession, annotations) if accession else ("", "unmapped")
                        gene_id, gene_id_status, gene_id_candidates = annotations.lookup_geneid(accession)
                        if gene_status == "accession_placeholder" and accession in fasta and fasta[accession][0]:
                            gene=fasta[accession][0];gene_status="search_fasta_explicit_gene"
                        if not reasons and fasta and accession not in fasta and not (is_decoy(row) or row.get("Potential contaminant",row.get("Contaminant"))=="+" or accession.startswith(("REV__","CON__"))):
                            raise PipelineError(f"{paths[key].name} 第{row_number}行代表蛋白 {accession} 不在所选搜索 FASTA 中；请核对 FASTA。")
                        position = str(row.get("Position", "")) if not protein else ""
                        if not reasons and protein:
                            peptide = _number(row.get("Unique peptides"), "Unique peptides", row_number, integer=True)
                            if peptide < int(float(values["min_unique_peptides"])):
                                reasons.append("low_unique_peptides")
                        if not reasons and not protein:
                            if not position:
                                positions = str(row.get("Positions within proteins", "")).split(";")
                                if len(positions) == len(proteins) and accession in proteins:
                                    position = positions[proteins.index(accession)]
                            position = _number(position, "Position", row_number, integer=True)
                            if position < 1:
                                raise PipelineError(f"位点表第{row_number}行位置须为正整数。")
                        if reasons:
                            counts[key+"_excluded"] += 1
                            for reason in reasons:
                                counts[key+"_excluded_"+reason] += 1
                            excel_row = ""
                        else:
                            if protein and accession in seen:
                                raise PipelineError("多个蛋白组使用同一代表 accession："+accession+"；为避免重复定量，请先核对分组。")
                            seen.add(accession)
                            prefix = "LFQ intensity " if protein else "Intensity "
                            raw = [row[prefix+m.experiment] for m in samples]
                            counts[key+"_blank_intensities_as_zero"] += sum(str(v).strip().upper() in ("","NA","N/A") for v in raw)
                            intensities = [_number(v, prefix+m.experiment, row_number, missing_zero=True) for m,v in zip(samples,raw)]
                            if not any(intensities):
                                counts[key+"_all_zero_retained"] += 1
                            counts[key+"_gene_"+gene_status] += 1
                            if len(proteins)>1:
                                counts[key+"_multi_protein_rows"] += 1
                            # MaxQuant may truncate concatenated Fasta headers. The selected
                            # search FASTA retains the complete exact-accession description.
                            description = (fasta.get(accession, ("", "", ""))[1]
                                           or _description(row, accession)
                                           or annotations.descriptions.get(accession, ""))
                            meta = [accession, description, gene, peptide] if protein else [accession, position, "K", description, gene, row.get("Modified sequence") or row.get("Acetyl (K) Probabilities", "")]
                            output.append(meta+intensities+[gene_id]); counts[key+"_output"] += 1
                            counts[key+"_geneid_"+gene_id_status] += 1
                            excel_row = len(output)+(1 if protein else 2)
                        audit.writerow(dict(zip(audit_fields,(key,row_number,row.get("id",""),"excluded" if reasons else "kept",";".join(reasons),excel_row,accession,gene,gene_status,";".join(proteins),row.get("Positions within proteins",""),probability_text,gene_id,gene_id_status,gene_id_candidates,values["reference_file"]))))
                if not output:
                    raise PipelineError(("蛋白组" if protein else "乙酰化位点")+"筛选后没有可输出记录，请检查参数和输入。")
                path = folder/("pro.xlsx" if protein else "ace.xlsx")
                headers = list(PROTEIN_META if protein else ACE_META)+[("LFQ intensity " if protein else "Intensity ")+s for s in canonical]+["NCBI GeneID"]
                _workbook(path, headers, output, "MaxQuant Acetyl (K) 位点总强度；原样整理，未进行蛋白丰度矫正" if not protein else "", peptide_details)
                files["蛋白组输入 pro.xlsx" if protein else "乙酰化输入 ace.xlsx"] = path
        counts.update({"peptide_"+key: value for key, value in peptide_details.summary["counts"].items()})
        counts["peptide_worksheets"] = len(peptide_details.summary["worksheets"])
        if peptide_details.summary["available"] and not peptide_details.summary["counts"]["output"]:
            warnings.append("所选样本没有通过自身反向库/污染物标志筛选的肽段记录；Peptide_quant 仅含表头。")
        design = folder/"sample-design.csv"
        with design.open("x", encoding="utf-8-sig", newline="") as stream:
            writer=csv.writer(stream);writer.writerow(("column","group"));writer.writerows(("LFQ intensity "+name,"SCRaV" if sample.group=="case" else "Con") for sample,name in zip(samples,canonical))
        mapping_file = folder/"sample-mapping.csv"
        with mapping_file.open("x", encoding="utf-8-sig", newline="") as stream:
            writer=csv.writer(stream);writer.writerow(("experiment","group","canonical"));writer.writerows((s.experiment,s.group,c) for s,c in zip(samples,canonical))
        for key,path in paths.items():
            if digest(path)!=hashes[key] or digest(snapshot_paths[key])!=hashes[key]:
                raise PipelineError("源文件在整理期间改变，请重新运行："+str(path))
        placeholder = sum(v for k,v in counts.items() if k.endswith(("_gene_accession_placeholder","_gene_reference_ambiguous")))
        if placeholder:
            warnings.append(f"{placeholder}条输出记录尚无明确基因名，Gene name 暂存其 accession；详见整理明细。这些编号不能当作已核验的 Official Gene Symbol。可选择本次搜索对应的 NCBI feature table/GFF 后重整，或后续按 RefSeq 进行注释。")
        settings_file=folder/"import-settings.json"
        settings_file.write_text(json.dumps({"schema_version":1,"options":values,"sample_mapping":[asdict(s) for s in samples],"canonical":canonical,"source_sha256":hashes,"source_paths":{k:str(v) for k,v in paths.items()},"source_snapshots":snapshot_paths,"search_reference":info["search_reference"],"gene_matching":"exact accession including version; no previous experimental workbooks","counts":dict(counts),"warnings":warnings,"site_sequence_field":"Modified sequence or Acetyl (K) Probabilities; kept as source text","protein_group_policy":"one row per group; first majority accession; never explode shared intensity","flag_filter_policy":"row Reverse/Decoy/Potential contaminant (+) only; either Reverse or Decoy marks a decoy row; candidate REV__/CON__ prefixes never exclude a row; other quality filters apply independently","peptide_details":peptide_details.summary},ensure_ascii=False,indent=2),encoding="utf-8")
        report=folder/"整理报告.txt"
        log="\n".join(warnings)+"\n\n肽段第二部分："+"、".join(peptide_details.summary["worksheets"])+"；Intensity为原始evidence信号，保留全部候选编号；唯一性按Peptide ID关联，空评分保持空值。\n\n"+"\n".join(f"{key}: {value}" for key,value in sorted(counts.items()))
        detail_counts = peptide_details.summary["counts"]
        log += ("\n\n修饰序列说明：Modified sequence 保留原始值，未推断或补写修饰位置。"
                "明细末尾的 Type 为原始鉴定类型，鉴定方式为通俗说明，修饰序列空缺原因为逐条提示。"
                "MATCH 表示匹配转移，源字段空白不代表未修饰；MS/MS记录为空时需回查原始结果。"
                f"\n修饰序列空白：{detail_counts.get('missing_modified_sequence', 0)}条；"
                f"其中MATCH：{detail_counts.get('missing_modified_sequence_match', 0)}条；"
                f"MS/MS：{detail_counts.get('missing_modified_sequence_msms', 0)}条；"
                f"类型未明确：{detail_counts.get('missing_modified_sequence_unknown', 0)}条。")
        log += ("\n\n主表反向库/污染物筛选：只按本行 Reverse 或 Decoy 任一为 +、Potential contaminant 为 + 的标记及对应开关删除。"
                "未标记时，候选编号含 REV__ / CON__（包括全部成员带前缀）均不触发这两项删除。"
                "Only identified by site、位点定位概率、特异肽段门槛及输入有效性检查仍独立执行。")
        report.write_text(log,encoding="utf-8")
        metrics.update(status="complete",**{k:str(v) for k,v in counts.items()})
        _tsv(folder/"run_info.tsv",metrics)
        files.update({"样本设计":design,"样本映射":mapping_file,"整理明细":audit_path,"参数与来源":settings_file,"整理报告":report,"运行记录":folder/"run_info.tsv"})
        return RunResult(folder,metrics,files,log)
    except Exception as error:
        metrics.update(status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed",error=str(error))
        _tsv(folder/"run_info.tsv",metrics)
        raise
