"""Local preflight and readable quality reports. No analysis or network side effects."""
from __future__ import annotations
import csv, html, json, math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from app.proteomics import PipelineError, RunResult, read_settings
from app.input_import import ImportPlan, SampleColumn, workbook_preview, inspect_plan, prepared_record, digest

@dataclass
class CheckReport:
    module: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    compatible: dict[str,str] = field(default_factory=dict)
    @property
    def ok(self): return not self.errors
    def to_dict(self): return {"schema_version":1,**asdict(self),"status":"ready" if self.ok else "blocked"}
    def text(self):
        lines=[self.module, "检查通过，可以运行。" if self.ok else "检查未通过，请修正以下问题。"]
        lines+=["错误："+x for x in self.errors]+["提示："+x for x in self.warnings]
        for key,value in self.metrics.items():
            if key=="samples":
                lines.append("样本与质量：")
                lines += [f"  {s['sample']} | {s['group']} | 正值 {s['positive']}，零 {s['zeros']}，缺失 {s['missing']} ({s['missing_percent']}%)"
                          for s in value]
            elif not isinstance(value,(dict,list)): lines.append(f"{key}：{value}")
        if self.compatible:
            lines.append("本设计的模块兼容性：")
            lines += [f"  {key}：{value}" for key,value in self.compatible.items()]
        return "\n".join(lines)
    def require(self):
        if not self.ok: raise PipelineError("\n".join(self.errors))

def _capabilities(report,counts):
    three=sorted(counts)==[3,3]
    for key in ("PCA","Pearson","RSD","六样本差异热图","组均值差异热图","乙酰化矫正"):
        report.compatible[key]="两组各三重复，设计可用" if three else "不兼容：目前要求两组各三重复"
    report.compatible["蛋白组预处理/火山图"]="根据有效重复阈值运行"
    report.compatible["样本强度箱线图/样本检出数柱状图"]="按完成预处理的实际样本设计运行"

def check_protein(source,design,analysis,cancel_event=None) -> CheckReport:
    report=CheckReport("蛋白组运行前检查")
    try:
        from app.module_contracts import get_module
        values=get_module("preprocess").validate_settings(analysis)
        if values["case_group"]==values["control_group"]: raise PipelineError("实验组和对照组不能相同")
        with Path(design).open("r",encoding="utf-8-sig",newline="") as handle:
            reader=csv.DictReader(handle)
            if reader.fieldnames!=["column","group"]: raise PipelineError("设计表须为 column,group 两列")
            samples=tuple(SampleColumn(row["column"],row["column"].removeprefix("LFQ intensity "),row["group"]) for row in reader)
        preview=workbook_preview(str(source))
        metadata={key:key for key in ("Protein accession","Protein description","Gene name","Unique peptides")}
        expected=list(metadata)+[x.column for x in samples]
        if preview["columns"] not in (expected,expected+["NCBI GeneID"]):
            raise PipelineError("输入列或顺序与设计不一致；请使用“导入与样本设计”向导映射原表")
        plan=ImportPlan("protein",str(source),preview["sheet"],1,metadata,samples,values["case_group"],values["control_group"])
        quality=inspect_plan(plan,int(values["min_nonzero_per_group"]),cancel_event)
        report.metrics=quality; report.warnings.extend(quality["warnings"])
        report.metrics.update({"输入SHA-256":digest(source),"设计SHA-256":digest(design),"analysis_parameters":values})
        report.warnings.append("差异分类使用原始P值；FC边界含等号，P边界为严格小于")
        _capabilities(report,[sum(x.group==group for x in samples) for group in (plan.case_group,plan.control_group)])
        record=prepared_record(source)
        if record:
            report.metrics["原始输入"]=record["plan"]["source"]
            report.metrics["原始样本映射"]=record["plan"]["samples"]
    except Exception as exc: report.errors.append(str(exc))
    return report

def check_acetyl(source,protein,cancel_event=None) -> CheckReport:
    report=CheckReport("乙酰化组运行前检查")
    try:
        from app.input_import import ACETYL_META,CANONICAL
        preview=workbook_preview(str(source),header_row=2)
        expected=list(ACETYL_META)+["Intensity "+s for s in CANONICAL]
        if preview["columns"] not in (expected,expected+["NCBI GeneID"]):
            raise PipelineError("位点表需先用导入向导映射，或符合现有六样本格式")
        plan=ImportPlan("acetyl",str(source),preview["sheet"],2,{key:key for key in ACETYL_META},
            tuple(SampleColumn("Intensity "+s,s,"SCRaV" if i<3 else "Con") for i,s in enumerate(CANONICAL)),"SCRaV","Con")
        quality=inspect_plan(plan,2,cancel_event)
        report.metrics=quality; report.warnings.extend(quality["warnings"])
        if "NCBI GeneID" in preview["columns"]:
            from app.xlsx_reader import load_workbook
            from collections import OrderedDict
            import re
            grouped=OrderedDict(); book=load_workbook(source,read_only=True,data_only=True)
            try:
                header=preview["columns"]; gi=header.index("Gene name"); ai=header.index("Protein accession"); ii=header.index("NCBI GeneID")
                for number,row in enumerate(book[preview["sheet"]].iter_rows(min_row=3,values_only=True),3):
                    if cancel_event is not None and cancel_event.is_set():raise PipelineError("本次输入检查已取消。")
                    gene=str(row[gi] or "").strip()
                    if not gene:continue  # The original input checker handles total rows and invalid names.
                    item=grouped.setdefault(gene,{"source":str(source),"gene":gene,"source_rows":[],"accessions":[],"candidates":[]})
                    item["source_rows"].append(number);item["accessions"].append(str(row[ai] or ""))
                    value=str(row[ii] or "").strip() if ii<len(row) else ""
                    if value not in item["candidates"]:item["candidates"].append(value)
                for item in grouped.values():
                    values=item["candidates"]
                    item["NCBI GeneID"]=values[0] if len(values)==1 and re.fullmatch(r"[1-9]\d*",values[0]) else ""
                    item["status"]="confirmed" if item["NCBI GeneID"] else "conflict" if len([v for v in values if v])>1 else "missing_or_unresolved"
                report.metrics["geneid_annotation_audit"]=list(grouped.values())
            finally:book.close()
        report.metrics["analysis_parameters"]={"up_fc":"1.5","down_fc":"0.667","p_threshold":"0.05","min_nonzero_per_group":"2","test":"equal_variance_t_test_log2_corrected"}
        from app.xlsx_reader import load_workbook
        wb=load_workbook(protein,read_only=True,data_only=True)
        try:
            if "Normalized_FC_Pval" not in wb: raise PipelineError("蛋白中心化表缺少 Normalized_FC_Pval")
            header=list(next(wb["Normalized_FC_Pval"].iter_rows(values_only=True)))
            from app.input_import import PROTEIN_META
            required=list(PROTEIN_META)+["LFQ intensity "+s for s in CANONICAL]+["Normalized "+s for s in CANONICAL]+["FC (SCRaV/Con)","P-value"]
            if [x for x in header if x!="NCBI GeneID"]!=required or len(header)!=len(set(header)): raise PipelineError("蛋白中心化表列与本次乙酰化输入不匹配，请检查导入样本名称和分组方向")
            genes={str(row[header.index("Gene name")] or "").strip() for row in wb["Normalized_FC_Pval"].iter_rows(min_row=2,values_only=True)}
        finally: wb.close()
        source_genes=set()
        from app.input_import import mapped_rows
        for _,meta,_ in mapped_rows(plan,cancel_event): source_genes.add(str(meta["Gene name"]).strip())
        matches=len(source_genes&genes)
        report.metrics.update({"原始基因数":len(source_genes),"可匹配蛋白基因数":matches,
                               "预估基因匹配率":f"{100*matches/max(1,len(source_genes)):.2f}%",
                               "输入SHA-256":digest(source),"蛋白表SHA-256":digest(protein)})
        if not matches: report.errors.append("乙酰化基因与蛋白表没有匹配，请核对物种和基因名")
        _capabilities(report,[3,3])
    except Exception as exc: report.errors.append(str(exc))
    return report

def check_dataset_graphs(dataset,charts,source,settings=None,cancel_event=None,chart_sources=None) -> CheckReport:
    report=CheckReport("绘图运行前检查")
    if chart_sources is not None:
        for key in charts:
            checked=check_dataset_graphs(dataset,(key,),chart_sources.get(key,source),{key:(settings or {}).get(key,{})},cancel_event)
            report.errors.extend(f'{key}：{text}' for text in checked.errors)
            report.warnings.extend(f'{key}：{text}' for text in checked.warnings)
            report.metrics.update({key+' / '+str(k):v for k,v in checked.metrics.items()})
        return report
    try:
        from app import data_workflow
        from app.matrix_input import CUSTOM, KINDS, QC_SITE, RSD_COMPANY, RSD_COMPLETE, SAMPLE_QC_KINDS, options, preview
        if not charts: raise PipelineError("请至少选择一种图形")
        if Path(source).is_file():
            if dataset in ('protein','acetyl') and set(charts)<=set(KINDS) and all((settings or {}).get(k,{}).get('matrix_source')==CUSTOM for k in charts):
                for kind in charts:
                    values=(settings or {})[kind]
                    checked=preview(source,options(values.get('matrix_import')),kind,
                                    rsd_rule=values.get('rsd_rule',RSD_COMPLETE))
                    report.metrics[kind]=f"自定义文件；{checked['source_sheet']}；{checked['source_rows']}行；{checked['input_scale']}；{checked['processing_rule']}；阈值{checked['thresholds']}"
                return report
            if dataset not in ("protein", "acetyl") or set(charts) != {"volcano"}:
                raise PipelineError("自定义FC/P表用于火山图；其他样本图请使用完整前处理结果。")
            from app.graph_custom_volcano import read_custom_volcano, custom_thresholds
            values=(settings or {}).get("volcano", {})
            parsed=read_custom_volcano(source,dataset,values,cancel_event)
            custom_thresholds(values)
            report.metrics.update({"输入类型":"自定义FC/P表","工作表":parsed["sheet"],"FC列":parsed["columns"]["fc"],"P值列":parsed["columns"]["p"],"FC类型":parsed["fc_scale"],"可绘制条目":len(parsed["data"]),"排除行":len(parsed["audit"])-len(parsed["data"])})
            return report
        if not Path(source).is_dir(): raise PipelineError("请选择完整预处理结果目录，或自定义火山图数据文件")
        available={chart.key for chart in data_workflow.chart_catalog(dataset)}
        if set(charts)-available: raise PipelineError("所选数据不支持部分图形")
        for key in charts:
            for p in data_workflow.chart_parameters(dataset,key):
                p.validate((settings or {}).get(key,{}).get(p.key,p.default))
        # Independent adapters may define additional input checks themselves.
        if dataset not in ("protein","acetyl"):
            report.warnings.append("独立适配器的数据校验由该运行器完成"); return report
        from app.proteomics import load_preprocess_result
        from app.acetylation import load_acetyl_preprocess_result
        result=load_preprocess_result(source) if dataset=="protein" else load_acetyl_preprocess_result(source)
        source=result.run_dir
        if dataset=="protein":
            design=Path(source)/"sample-design.csv"; config=read_settings(Path(source)/"analysis.csv")
            with design.open("r",encoding="utf-8-sig",newline="") as handle: rows=list(csv.DictReader(handle))
            counts=[sum(row["group"]==g for row in rows) for g in (config["case_group"],config["control_group"])]
            files={"pro_centered.xlsx":"pro_centered_md5","pro_DE.xlsx":"pro_DE_md5","analysis.csv":"analysis_copy_md5",
                   "sample-design.csv":"design_md5"}
            for name,hashkey in files.items():
                if digest(Path(source)/name,"md5")!=result.metrics.get(hashkey): raise PipelineError("来源校验失败："+name)
            if sorted(counts)!=[3,3] and set(charts)-{"volcano",*SAMPLE_QC_KINDS}:
                report.errors.append("所选矩阵图目前要求两组各三重复；本设计可选火山图、样本强度箱线图和样本检出数柱状图")
            _capabilities(report,counts)
        elif any((key == "rsd" and (settings or {}).get(key,{}).get("rsd_rule") == RSD_COMPANY)
                 or (key in SAMPLE_QC_KINDS and (settings or {}).get(key,{}).get("qc_level",QC_SITE) == QC_SITE)
                 for key in charts):
            from app.rsd_compute import find_ace_site_input
            report.metrics["乙酰化位点表"] = str(find_ace_site_input(result))
        report.metrics.update({"数据类型":dataset,"图形":"、".join(charts),"保留特征":result.metrics.get("kept_rows","未知")})
    except Exception as exc: report.errors.append(str(exc))
    return report

def write_report(folder: Path,report: CheckReport,prefix="preflight") -> tuple[Path,Path]:
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    data=folder/(prefix+".json"); page=folder/(prefix+".html")
    for p in (data,page):
        if p.exists(): raise PipelineError("报告已存在，拒绝覆盖："+str(p))
    data.write_text(json.dumps(report.to_dict(),ensure_ascii=False,indent=2),encoding="utf-8")
    page.write_text("<!doctype html><meta charset='utf-8'><title>数据检查与质量摘要</title>"
        "<style>body{font:16px sans-serif;max-width:1000px;margin:36px auto;line-height:1.65}pre{white-space:pre-wrap}</style>"
        "<h1>数据检查与质量摘要</h1><pre>"+html.escape(report.text())+"</pre>",encoding="utf-8")
    return data,page

def attach_quality(result: RunResult,report: CheckReport,module_key: str) -> RunResult:
    from app.module_contracts import get_module
    data,page=write_report(result.run_dir,report,"preflight")
    summary=CheckReport("处理后质量摘要",warnings=list(report.warnings),metrics={
        "原始条目":result.metrics.get("input_rows","未知"),
        "合并基因":result.metrics.get("gene_rows","不适用"),
        "匹配蛋白基因":result.metrics.get("matched_rows","不适用"),
        "保留":result.metrics.get("kept_rows","未知"),
        "删除":result.metrics.get("removed_rows","未知"),
        "上调":result.metrics.get("up_rows","未知"),
        "下调":result.metrics.get("down_rows","未知"),
        "统计规则":result.metrics.get("statistical_method","原始P值；双侧等方差t检验"),
    })
    for key, label in (
        ("case_specific_rows", "实验组特异检出"),
        ("control_specific_rows", "对照组特异检出"),
        ("uncorrected_rows", "未校正补充比较"),
        ("uncorrected_up_rows", "未校正补充上调"),
        ("uncorrected_down_rows", "未校正补充下调"),
        ("final_up_rows", "最终上调合计"),
        ("final_down_rows", "最终下调合计"),
    ):
        if result.metrics.get(key) not in (None, ""):
            summary.metrics[label] = result.metrics[key]
    if result.metrics.get("gene_rows") and result.metrics.get("matched_rows"):
        summary.metrics["蛋白匹配率"]=f"{100*int(result.metrics['matched_rows'])/max(1,int(result.metrics['gene_rows'])):.2f}%"
    qdata,qpage=write_report(result.run_dir,summary,"quality")
    contract=get_module(module_key)
    contract_file=result.run_dir/"module.json"
    with contract_file.open("x",encoding="utf-8") as handle:
        json.dump({"schema_version":1,"contract":contract.manifest(),"effective_parameters":report.metrics.get("analysis_parameters",{}),"input_checks":report.to_dict()},handle,ensure_ascii=False,indent=2)
    return RunResult(result.run_dir,result.metrics,{**result.files,"运行前检查":page,"质量摘要":qpage,
        "质量数据":qdata,"模块与参数规范":contract_file},result.log)
