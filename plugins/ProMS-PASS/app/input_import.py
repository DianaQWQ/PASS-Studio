"""Read-only workbook mapping, validation and reproducible canonical input snapshots."""
from __future__ import annotations
from app.output_paths import output_session
import csv, hashlib, json, math, numbers, tempfile, threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from openpyxl import Workbook
from app.xlsx_reader import load_workbook
from app.proteomics import PipelineError

PROTEIN_META=("Protein accession","Protein description","Gene name","Unique peptides")
ACETYL_META=("Protein accession","Position","Amino acid","Protein description","Gene name","Modified sequence")
CANONICAL=("SCRaV_1","SCRaV_2","SCRaV_3","Con_1","Con_2","Con_3")

def digest(path: str | Path, algorithm="sha256") -> str:
    with Path(path).open("rb") as handle: return hashlib.file_digest(handle,algorithm).hexdigest()

def cancelled(event):
    if event is not None and event.is_set(): raise PipelineError("本次输入检查已取消。")

@dataclass(frozen=True)
class SampleColumn:
    column: str
    sample: str
    group: str

@dataclass(frozen=True)
class ImportPlan:
    dataset: str
    source: str
    sheet: str
    header_row: int
    metadata: dict[str,str]
    samples: tuple[SampleColumn,...]
    case_group: str
    control_group: str

    def to_dict(self): return asdict(self)

    @classmethod
    def from_dict(cls,data):
        return cls(data["dataset"],data["source"],data["sheet"],int(data["header_row"]),
                   dict(data["metadata"]),tuple(SampleColumn(**item) for item in data["samples"]),
                   data["case_group"],data["control_group"])

def workbook_preview(source: str, sheet: str = "", header_row: int = 1, limit: int = 12) -> dict:
    path=Path(source).expanduser()
    if not path.is_file() or path.suffix.lower()!=".xlsx": raise PipelineError("请选择存在的 .xlsx 工作簿")
    if not 1 <= int(header_row) <= 1000: raise PipelineError("表头行须在 1–1000")
    book=load_workbook(path,read_only=True,data_only=True)
    try:
        names=book.sheetnames
        actual=sheet if sheet in names else names[0]
        rows=book[actual].iter_rows(min_row=int(header_row),values_only=True)
        header=next(rows,())
        while header and header[-1] is None: header=header[:-1]
        columns=[str(value).strip() if value is not None else "" for value in header]
        if not columns or any(not key for key in columns) or len(set(columns))!=len(columns):
            raise PipelineError("所选表头必须非空且列名唯一；请调整工作表/表头行")
        preview=[]
        for row in rows:
            preview.append(list(row[:len(columns)]))
            if len(preview)>=limit: break
        return {"source":str(path.resolve()),"sheets":names,"sheet":actual,"header_row":int(header_row),
                "columns":columns,"rows":preview}
    finally: book.close()

def validate_plan(plan: ImportPlan) -> None:
    if plan.dataset not in ("protein","acetyl"): raise PipelineError("未注册的导入数据类型")
    if not plan.case_group.strip() or not plan.control_group.strip() or plan.case_group==plan.control_group:
        raise PipelineError("实验组与对照组须非空且不同")
    if not plan.samples or any(not x.column.strip() or not x.sample.strip() for x in plan.samples):
        raise PipelineError("样本列和样本名称不能为空")
    if len({x.column for x in plan.samples})!=len(plan.samples) or len({x.sample for x in plan.samples})!=len(plan.samples):
        raise PipelineError("样本列和样本名称不能重复")
    if any(x.group not in (plan.case_group,plan.control_group) for x in plan.samples):
        raise PipelineError("样本须属于本次实验组或对照组")
    counts=[sum(x.group==g for x in plan.samples) for g in (plan.case_group,plan.control_group)]
    if min(counts)<2: raise PipelineError("每组至少两个样本")
    if plan.dataset=="acetyl" and counts!=[3,3]:
        raise PipelineError("当前乙酰化矫正模块支持两组各三重复；不会自动截断或补齐样本")
    required=("Protein accession","Gene name") if plan.dataset=="acetyl" else ("Protein accession",)
    if any(not plan.metadata.get(key) for key in required): raise PipelineError("请映射必需字段："+"、".join(required))
    selected=[value for value in plan.metadata.values() if value]+[x.column for x in plan.samples]
    if len(selected)!=len(set(selected)): raise PipelineError("同一原始列不能同时映射到多个字段或样本")

def number(value, label: str, row: int, allow_missing: bool):
    if value is None or (isinstance(value,str) and value.strip().upper() in ("","NA","N/A")):
        if allow_missing: return None
        raise PipelineError(f"{label} 第 {row} 行缺少强度")
    if isinstance(value,bool) or not isinstance(value,(str,numbers.Real)):
        raise PipelineError(f"{label} 第 {row} 行不是数字")
    try: result=float(value)
    except ValueError as exc: raise PipelineError(f"{label} 第 {row} 行不是数字") from exc
    if not math.isfinite(result) or result<0: raise PipelineError(f"{label} 第 {row} 行须为有限非负数")
    return result

def mapped_rows(plan: ImportPlan, cancel_event=None):
    validate_plan(plan)
    preview=workbook_preview(plan.source,plan.sheet,plan.header_row,limit=1)
    indices={value:index for index,value in enumerate(preview["columns"])}
    needed=set(filter(None,plan.metadata.values()))|{x.column for x in plan.samples}
    if needed-set(indices): raise PipelineError("原表缺少映射列："+"、".join(sorted(needed-set(indices))))
    book=load_workbook(plan.source,read_only=True,data_only=True)
    formulas=load_workbook(plan.source,read_only=True,data_only=False)
    samples=tuple(x for group in (plan.case_group,plan.control_group) for x in plan.samples if x.group==group)
    try:
        values=book[plan.sheet].iter_rows(min_row=plan.header_row+1,max_col=len(preview["columns"]),values_only=True)
        raw=formulas[plan.sheet].iter_rows(min_row=plan.header_row+1,max_col=len(preview["columns"]),values_only=True)
        seen=set(); totals=[0.0]*len(samples); seen_rows=0
        for excel_row,(row,raw_row) in enumerate(zip(values,raw),start=plan.header_row+1):
            cancelled(cancel_event)
            if not any(value is not None for value in raw_row): continue
            meta={key:(row[indices[column]] if column else (0 if key=="Unique peptides" else ""))
                  for key,column in plan.metadata.items()}
            accession=str(meta.get("Protein accession") or "").strip()
            # Explicit total rows in original ACE sheets are handled only when
            # the identifier/gene are blank and every sample is a SUM formula.
            if plan.dataset=="acetyl" and not accession and all(value is None or str(value).strip()=="" for value in meta.values()):
                import re
                from openpyxl.utils import get_column_letter
                exact_formulas=[]
                numeric_totals=[]
                for sample in samples:
                    index=indices[sample.column]; letter=get_column_letter(index+1)
                    text=raw_row[index]
                    pattern=rf"^=?SUM\(\$?{letter}\$?{plan.header_row+1}:\$?{letter}\$?{excel_row-1}\)$"
                    exact_formulas.append(isinstance(text,str) and bool(re.fullmatch(pattern,text.strip(),re.IGNORECASE)))
                    try:numeric_totals.append(number(row[index],sample.column,excel_row,False))
                    except PipelineError:numeric_totals.append(math.nan)
                numeric_match=all(math.isfinite(value) and math.isclose(value,total,rel_tol=1e-8,abs_tol=1e-8)
                                  for value,total in zip(numeric_totals,totals))
                if seen_rows and (all(exact_formulas) or numeric_match):
                    if any(any(value is not None for value in later) for later in raw):
                        raise PipelineError("汇总行只能位于数据末尾")
                    return
            if not accession: raise PipelineError(f"第 {excel_row} 行缺少蛋白编号")
            if plan.dataset=="protein" and accession in seen: raise PipelineError(f"第 {excel_row} 行蛋白编号重复：{accession}")
            seen.add(accession)
            if plan.dataset=="acetyl" and not str(meta.get("Gene name") or "").strip():
                raise PipelineError(f"第 {excel_row} 行缺少 Gene name；不能把无名位点合并")
            intensities=[]
            for sample in samples:
                index=indices[sample.column]
                if isinstance(raw_row[index],str) and raw_row[index].startswith("=") and row[index] is None:
                    raise PipelineError(f"{sample.column} 第 {excel_row} 行公式缺少缓存值，请先用表格软件计算并保存")
                intensities.append(number(row[index],sample.column,excel_row,plan.dataset=="protein"))
            if "Unique peptides" in meta: meta["Unique peptides"]=number(meta["Unique peptides"],"Unique peptides",excel_row,True)
            for index,value in enumerate(intensities): totals[index] += value or 0
            seen_rows += 1
            yield excel_row,meta,intensities
    finally: book.close(); formulas.close()

def inspect_plan(plan: ImportPlan, min_nonzero: int = 2, cancel_event=None) -> dict:
    validate_plan(plan)
    samples=tuple(x for g in (plan.case_group,plan.control_group) for x in plan.samples if x.group==g)
    if min_nonzero<2 or min_nonzero>min(sum(x.group==g for x in samples) for g in (plan.case_group,plan.control_group)):
        raise PipelineError("有效重复阈值须至少为2，且不能超过任一组样本数")
    count=0; kept=0; missing=[0]*len(samples); zeros=[0]*len(samples); positive=[0]*len(samples); blank_gene=0
    genes=set()
    for row,meta,values in mapped_rows(plan,cancel_event):
        count+=1; gene=str(meta.get("Gene name") or "").strip()
        if not gene: blank_gene+=1
        else: genes.add(gene)
        for i,value in enumerate(values):
            if value is None: missing[i]+=1
            elif value==0: zeros[i]+=1
            else: positive[i]+=1
        kept+=all(sum(values[i] is not None and values[i]>0 for i,x in enumerate(samples) if x.group==group)>=min_nonzero
                  for group in (plan.case_group,plan.control_group))
    if not count: raise PipelineError("所选工作表没有数据行")
    warnings=[]
    if blank_gene: warnings.append(f"{blank_gene} 行无基因名；蛋白统计可继续，基因分析可能排除")
    if any(missing): warnings.append("有缺失强度；蛋白组按现有规则视为0，不进行插补")
    if len(samples)!=6 or any(sum(x.group==g for x in samples)!=3 for g in (plan.case_group,plan.control_group)):
        warnings.append("当前PCA/Pearson/RSD及差异热图需两组各三重复；本设计仅开放实际兼容模块")
    if plan.dataset=="acetyl":
        warnings.append("乙酰化矫正后的有效基因数/蛋白匹配率将在处理后报告，不能由原始位点有效数代替")
    return {"schema_version":1,"dataset":plan.dataset,"rows":count,"unique_genes":len(genes),
            "blank_gene_rows":blank_gene,"raw_rows_meeting_nonzero_rule":kept,"min_nonzero":min_nonzero,
            "samples":[{**asdict(x),"missing":missing[i],"zeros":zeros[i],"positive":positive[i],
                        "missing_percent":round(100*missing[i]/count,3)} for i,x in enumerate(samples)],
            "warnings":warnings}

@output_session
def materialize_plan(plan: ImportPlan, root: Path, min_nonzero=2, cancel_event=None) -> dict:
    """Create a persistent new snapshot; never edit the original workbook."""
    before=digest(plan.source)
    preview=workbook_preview(plan.source,plan.sheet,plan.header_row)
    extra=["NCBI GeneID"] if "NCBI GeneID" in preview["columns"] else []
    if extra:plan=replace(plan,metadata={**plan.metadata,"NCBI GeneID":"NCBI GeneID"})
    quality=inspect_plan(plan,min_nonzero,cancel_event)
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    from app.output_paths import new_run_dir
    folder=new_run_dir('input-import',dataset=plan.dataset,root=root)
    metadata=PROTEIN_META if plan.dataset=="protein" else ACETYL_META
    samples=tuple(x for g in (plan.case_group,plan.control_group) for x in plan.samples if x.group==g)
    output=folder/"input.xlsx"
    wb=Workbook(write_only=True); sheet=wb.create_sheet("Input")
    if plan.dataset=="acetyl": sheet.append(["导入向导生成：原表只读，原始列名/分组见 mapping.json"])
    names=["LFQ intensity "+x.sample for x in samples] if plan.dataset=="protein" else ["Intensity "+x for x in CANONICAL]
    sheet.append(list(metadata)+names+extra)
    for _,meta,values in mapped_rows(plan,cancel_event):
        sheet.append([meta.get(key,0 if key=="Unique peptides" else "") for key in metadata]+values+[str(meta.get(key) or "") for key in extra])
    wb.save(output)
    design=folder/"sample-design.csv"
    with design.open("x",encoding="utf-8-sig",newline="") as handle:
        writer=csv.writer(handle); writer.writerow(("column","group"))
        writer.writerows(zip(names,[x.group for x in samples]))
    display=folder/"sample-display.csv"
    with display.open("x",encoding="utf-8-sig",newline="") as handle:
        writer=csv.writer(handle); writer.writerow(("canonical","sample","group"))
        writer.writerows(zip(CANONICAL if plan.dataset=="acetyl" else [x.sample for x in samples],
                            [x.sample for x in samples],[x.group for x in samples]))
    if digest(plan.source)!=before: raise PipelineError("输入在导入期间发生变化，请重新导入")
    record={"schema_version":1,"plan":plan.to_dict(),"source_sha256":before,"normalized_sha256":digest(output),
            "design_sha256":digest(design),"quality":quality,"input":str(output),"design":str(design),"folder":str(folder)}
    (folder/"mapping.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf-8")
    return record

def prepared_record(path: str | Path) -> dict | None:
    file=Path(path).parent/"mapping.json"
    if not file.is_file(): return None
    record=json.loads(file.read_text(encoding="utf-8"))
    if digest(path)!=record.get("normalized_sha256"): raise PipelineError("导入快照已改变，请重新生成输入")
    return record

@output_session
def prepare_correction_protein(path: str, mapping: dict, root: Path) -> tuple[str,dict]:
    """Bridge custom protein sample names to the unchanged six-sample ACE kernel."""
    plan=ImportPlan.from_dict(mapping["plan"])
    samples=tuple(x for group in (plan.case_group,plan.control_group) for x in plan.samples if x.group==group)
    wb=load_workbook(path,read_only=True,data_only=True)
    try:
        if "Normalized_FC_Pval" not in wb: raise PipelineError("蛋白中心化表缺少 Normalized_FC_Pval")
        rows=wb["Normalized_FC_Pval"].iter_rows(values_only=True); header=list(next(rows))
        fc=f"FC ({plan.case_group}/{plan.control_group})"
        required=list(PROTEIN_META)+["LFQ intensity "+s.sample for s in samples]+["Normalized "+s.sample for s in samples]+[fc,"P-value"]
        extra=["NCBI GeneID"] if "NCBI GeneID" in header else []
        if any(key not in header for key in required): raise PipelineError("乙酰化与蛋白中心化表的样本名称/分组方向不一致；请在导入向导使用相同样本名和实验/对照")
        from app.output_paths import new_run_dir
        folder=new_run_dir('protein-correction',root=root)
        target=folder/"pro_centered.xlsx"
        out=Workbook(write_only=True); sh=out.create_sheet("Normalized_FC_Pval")
        sh.append(list(PROTEIN_META)+["LFQ intensity "+x for x in CANONICAL]+["Normalized "+x for x in CANONICAL]+["FC (SCRaV/Con)","P-value"]+extra)
        indices=[header.index(x) for x in required+extra]
        before=digest(path)
        for row in rows: sh.append([row[index] if index<len(row) else None for index in indices])
        out.save(target)
        if digest(path)!=before: raise PipelineError("蛋白结果在输入适配期间发生变化")
        provenance={"original_protein":str(Path(path).resolve()),"original_protein_md5":digest(path,"md5"),
                    "compat_protein_md5":digest(target,"md5"),"compat_protein":str(target),
                    "case_group":plan.case_group,"control_group":plan.control_group}
        (folder/"mapping.json").write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding="utf-8")
        return str(target),provenance
    finally: wb.close()

def attach_input_provenance(result, source: str, bridge: dict | None = None):
    """Add sidecars to this newly generated run, without rewriting its statistical files."""
    from app.proteomics import RunResult
    record=prepared_record(source)
    if record is None: return result
    import shutil
    folder=Path(source).parent
    dest=result.run_dir/"sample-display.csv"
    if not dest.exists(): shutil.copyfile(folder/"sample-display.csv",dest)
    provenance=result.run_dir/"input-provenance.json"
    payload={"mapping":record,"bridge":bridge or {}}
    if not provenance.exists(): provenance.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    if bridge:
        link=result.run_dir/"source-links.csv"
        with link.open("x",encoding="utf-8-sig",newline="") as handle:
            writer=csv.writer(handle); writer.writerow(("key","value")); writer.writerows(bridge.items())
    return RunResult(result.run_dir,result.metrics,{**result.files,"输入与样本映射":provenance,"样本显示表":dest},result.log)
