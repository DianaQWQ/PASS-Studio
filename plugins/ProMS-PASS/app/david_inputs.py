"""Local DAVID input selection; no network calls and no edits to source tables."""
from __future__ import annotations
import csv
import re
from dataclasses import replace
from pathlib import Path
from app.xlsx_reader import load_workbook
from app.proteomics import PipelineError

ID_TYPES = ("REFSEQ_PROTEIN", "ENTREZ_GENE_ID", "OFFICIAL_GENE_SYMBOL")
REMOVED_SYMBOL_NOTICE = "Official Gene Symbol／OFFICIAL_GENE_SYMBOL 提交类型已移除；请重新选择 RefSeq Protein 或 NCBI GeneID。原配置未修改。"
BACKGROUND_CHOICES = {"DAVID 默认背景": "david", "当前数据全部可比较结果": "source", "导入自定义背景文件": "file"}
FOREGROUND_CHOICES = {"上调 / 下调差异结果": "differential", "导入自定义列表（如 PNAD）": "file"}
LOC_CHOICES = {"保留 LOC": "keep", "前景和背景均去除 LOC": "exclude"}
REFSEQ = re.compile(r"(?:NP|XP|YP|WP|AP)_\d+(?:\.\d+)?", re.I)
EMPTY = {"", "NA", "N/A", "NULL", "NAN"}

def normalize_id(value: str, id_type: str) -> str:
    text = value.strip()
    if id_type == "REFSEQ_PROTEIN":
        if not REFSEQ.fullmatch(text):
            return ""
        return re.sub(r"\.\d+$", "", text.upper())
    if id_type == "ENTREZ_GENE_ID":
        return text if re.fullmatch(r"[1-9]\d*", text) else ""
    return text if text.upper() not in EMPTY and not re.search(r"[;,|/\s]", text) else ""

def _description_species(description: str) -> str:
    """Recognize a taxon suffix, never a FASTA filename or provenance label."""
    match = re.search(r"\[([^\[\]]+)\]\s*$", description)
    if match is None:
        return ""
    label = " ".join(match.group(1).split())
    from app.david_analysis import SPECIES_TAXIDS
    known = next((name for name in SPECIES_TAXIDS if name.casefold() == label.casefold()), "")
    if known:
        return known
    if re.fullmatch(r"[A-Z][a-z]+ [a-z][a-z-]+(?: (?:subsp\.|var\.) [a-z][a-z-]+)?", label):
        return label
    return ""


def _cell(row, index):
    # Dimensionless streamed rows can omit trailing blank cells.
    return row[index] if index is not None and index < len(row) else None


def selection_sheets(book, dataset, direction, primary_sheet, *, background=False, annotated=False):
    """Resolve the primary sheet plus any present group-specific / supplemental sheets."""
    specs = [(primary_sheet, None, primary_sheet)]
    if annotated:
        return specs
    names = set(book.sheetnames)
    if background:
        for extra in ("实验组特异检出", "对照组特异检出"):
            if extra in names:
                specs.append((extra, None, extra))
        if dataset == "acetyl" and "未校正补充比较" in names:
            specs.append(("未校正补充比较", None, "未校正补充比较"))
        return specs
    fold = direction.strip().lower()
    specific = "实验组特异检出" if fold == "up" else "对照组特异检出"
    if specific in names:
        specs.append((specific, None, specific))
    if dataset == "acetyl" and "未校正补充比较" in names:
        verdict = "上调" if fold == "up" else "下调"
        specs.append(("未校正补充比较", verdict, f"未校正补充比较（{verdict}）"))
    return specs


def select_table(source_dir, dataset, direction, id_type, *, background=False, loc_policy="keep", cancel_event=None):
    from app import david_analysis as d
    if id_type not in ID_TYPES or loc_policy not in {"keep", "exclude"}:
        raise PipelineError("DAVID 编号类型或 LOC 策略无效。")
    result, workbook, sheet = d._source(source_dir, dataset, direction)
    if background:
        if result.metrics.get("stage") == "gene-annotation":
            sheet = "All" if dataset == "protein" else "All_Filtered"
        else:
            from app.analysis_data import table_for
            workbook, sheet = table_for(result, dataset, "all")
    annotated = result.metrics.get("stage") == "gene-annotation"
    book = load_workbook(workbook, read_only=True, data_only=True)
    audit=[]; ids=[]; seen=set(); observed_species=set()
    selected_column = ""
    try:
        if sheet not in book.sheetnames:
            raise PipelineError(f"结果缺少 {sheet} 工作表；不能用差异表并集代替背景。")
        specs = selection_sheets(book, dataset, direction, sheet, background=background, annotated=annotated)
        sheet_label = " + ".join(label for _, _, label in specs)
        for sheet_name, verdict_filter, _ in specs:
            rows=book[sheet_name].iter_rows(values_only=True); headers=next(rows, ())
            if id_type == "REFSEQ_PROTEIN":
                column = "ACE protein accession" if dataset == "acetyl" and "ACE protein accession" in headers else "Protein accession"
            else:
                column = "NCBI GeneID" if id_type == "ENTREZ_GENE_ID" else "Gene name annotated" if annotated else "Gene name"
            if headers.count(column)!=1 or headers.count("Gene name")!=1:
                raise PipelineError(f"{workbook} 的 {sheet_name} 工作表缺少唯一的 {column} 或 Gene name 列。")
            if not selected_column:
                selected_column = column
            vi = None
            if verdict_filter is not None:
                if headers.count("原阈值判定") != 1:
                    raise PipelineError(f"{workbook} 的 {sheet_name} 工作表缺少唯一的 原阈值判定 列。")
                vi = headers.index("原阈值判定")
            ci=headers.index(column); gi=headers.index("Gene name")
            si=headers.index("Annotation status") if annotated and "Annotation status" in headers else None
            di=headers.index("Protein description") if "Protein description" in headers else None
            for position,row in enumerate(rows,2):
                d._cancelled(cancel_event)
                if vi is not None and str(_cell(row,vi) or "").strip() != verdict_filter:
                    continue
                gene=str(_cell(row,gi) or "").strip(); raw=str(_cell(row,ci) or "").strip(); value=normalize_id(raw,id_type)
                status=str(_cell(row,si) or "")
                if loc_policy=="exclude" and re.fullmatch(r"LOC\d+",gene,re.I): decision="excluded_LOC"
                elif annotated and id_type!="REFSEQ_PROTEIN" and (status=="ambiguous" or (id_type=="ENTREZ_GENE_ID" and status not in {"confirmed","still_LOC"})): decision="unverified_annotation"
                elif raw.upper() in EMPTY: decision="missing"
                elif not value: decision="invalid_refseq" if id_type=="REFSEQ_PROTEIN" else "invalid_gene_id" if id_type=="ENTREZ_GENE_ID" else "ambiguous"
                elif value.casefold() in seen: decision="duplicate"
                else:
                    decision="included";seen.add(value.casefold());ids.append(value)
                if decision in {"included", "duplicate"}:
                    species = _description_species(str(_cell(row,di) or ""))
                    if species: observed_species.add(species)
                audit.append({"source_sheet":sheet_name,"source_row":str(position),"raw_gene_name":gene,"gene_symbol":value or raw,"decision":decision})
    finally: book.close()
    if not ids: raise PipelineError(f"{sheet_label} 没有可提交的有效编号。请检查编号类型和输入列。")
    species=result.metrics.get("species", "") if annotated else ""
    if len(observed_species)>1: raise PipelineError("蛋白描述包含多个物种，不能自动混合提交。")
    if observed_species:
        inferred=next(iter(observed_species))
        if species and species.casefold()!=inferred.casefold(): raise PipelineError("注释物种与蛋白描述物种不一致。")
        species=inferred
    return d.GeneSelection(Path(result.run_dir),Path(workbook),d._digest(workbook),dataset,direction,sheet_label,tuple(ids),tuple(audit),id_type,selected_column,species)

def file_values(path):
    path=Path(path).expanduser().resolve()
    if not path.is_file(): raise PipelineError(f"列表文件不存在：{path}")
    if path.suffix.lower()==".xlsx":
        book=load_workbook(path,read_only=True,data_only=True)
        try: rows=list(book.worksheets[0].iter_rows(values_only=True))
        finally: book.close()
    elif path.suffix.lower() in {".txt",".csv",".tsv"}:
        with path.open(encoding="utf-8-sig",newline="") as handle:
            rows=list(csv.reader(handle,delimiter="\t" if path.suffix.lower()==".tsv" else ","))
    else: raise PipelineError("列表支持 TXT、CSV、TSV 或 XLSX。")
    rows=[r for r in rows if any(str(v or "").strip() for v in r)]
    if not rows: raise PipelineError("列表文件为空。")
    aliases={"refseq_protein","protein accession","ace protein accession","gene_id","ncbi geneid","entrez_gene_id","gene_symbol","gene name","gene name annotated"}
    headers=[str(v or "").strip().casefold() for v in rows[0]]
    columns=[i for i,v in enumerate(headers) if v in aliases]
    if len(columns)>1: raise PipelineError("列表存在多个编号列，请导出单列编号或基因名称。")
    if columns: ci=columns[0];rows=rows[1:]
    elif len(headers)==1: ci=0
    else: raise PipelineError("多列表格需要唯一的编号列表头。")
    return path,tuple(str(row[ci] or "").strip() for row in rows if ci<len(row) and str(row[ci] or "").strip())

def apply_file(base, file, loc_policy="keep", *, selection=None, allow_external_ids=False):
    """Read a list of IDs and resolve legacy gene names against the source when needed."""
    if selection is None:
        path, values = file_values(file)
        entries = enumerate(values, 1)
        sheet = "file:" + path.name
        gene_column = base.gene_column
    else:
        from app.david_custom import inspect_source, selected_column
        path = Path(file).expanduser().resolve()
        spec = {**selection, "path": str(path)}
        table = inspect_source(spec)
        column = selected_column(table, spec)
        entries = ((number, str(value).strip()) for number, row in table["rows"]
                   if (value := row[column]) is not None and str(value).strip())
        sheet = f"file:{path.name} / {table['sheet']}"
        gene_column = table["columns"][column]
    mapping={};excluded=set();source_gene={}
    for row in base.audit:
        gene=row["raw_gene_name"].casefold(); value=row["gene_symbol"]
        if row["decision"] in {"included","duplicate"}:
            mapping.setdefault(gene,[]).append(value);source_gene[value.casefold()]=row["raw_gene_name"]
        elif row["decision"]=="excluded_LOC": excluded.add(value.casefold())
    allowed={v.casefold():v for v in base.genes};seen=set();ids=[];audit=[];unknown=0
    for i,raw in entries:
        normalized=normalize_id(raw,base.id_type)
        loc=bool(re.fullmatch(r"LOC\d+",raw,re.I))
        if loc_policy=="exclude" and (loc or normalized.casefold() in excluded):
            audit.append({"source_sheet":sheet,"source_row":str(i),"raw_gene_name":raw,"gene_symbol":normalized or raw,"decision":"excluded_LOC"});continue
        key = normalized.casefold()
        if normalized and (allow_external_ids or key in allowed):
            candidates = [allowed.get(key, normalized)]
        else:
            candidates = mapping.get(raw.casefold(), [])
        if not candidates:
            unknown+=1;audit.append({"source_sheet":sheet,"source_row":str(i),"raw_gene_name":raw,"gene_symbol":raw,"decision":"unmapped_input"});continue
        for value in dict.fromkeys(candidates):
            decision="duplicate" if value.casefold() in seen else "included"
            if decision=="included":seen.add(value.casefold());ids.append(value)
            audit.append({"source_sheet":sheet,"source_row":str(i),"raw_gene_name":source_gene.get(value.casefold(),raw),"gene_symbol":value,"decision":decision})
    if unknown and allow_external_ids:
        raise PipelineError(f"{path.name} 有 {unknown} 个条目无法识别为所选类型的有效编号；请核对编号类型和列。")
    if unknown: raise PipelineError(f"{path.name} 有 {unknown} 个条目不能对应到当前结果的有效编号；未联网提交，请核对数据集、物种、编号及 LOC 策略。")
    if not ids: raise PipelineError("自定义列表经核对后为空。")
    return replace(base,genes=tuple(ids),audit=tuple(audit),sheet=sheet,gene_column=gene_column)

def unique_source_genes(selection):
    # File audit retains supplied symbols; table audit retains the original gene names.
    return len({r["raw_gene_name"].casefold() for r in selection.audit if r["decision"] in {"included","duplicate"} and r["raw_gene_name"]})
