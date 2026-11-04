"""Declared adapters for the two implemented MaxQuant preparation datasets.

New omics types register another dataset/runner; no GUI branching is required.
The existing scientific exporter remains the authoritative implementation.
"""
from __future__ import annotations
from pathlib import Path
from dataclasses import asdict
from app.module_contracts import ParameterSpec
from app.proteomics import PipelineError
from app.preparation import (PreparationSource,PreparationDataset,PreparationRunner,
    PreparedOutput,SampleRule,PreparationPlan)
from app.maxquant_reference import search_reference
from app import maxquant_import as native

SOURCE_PARAMETERS=(
    ParameterSpec("reference_file","基因名称对照文件","",kind="file",description="与本次搜索数据库配套的 NCBI 注释（feature table / GFF），禁止使用旧 pro/ace 表。识别到已配套版本时自动填写。"),
    ParameterSpec("fasta_file","本次搜索使用的蛋白库","",kind="file",description="搜索使用的 FASTA 文件。保留基因字段、蛋白说明和编号核对依据。"),
    ParameterSpec("remove_reverse","去除反向库/Decoy记录","true",("true","false"),kind="boolean",description="本行 Reverse 或 Decoy 任一为 + 时排除；不根据候选编号中的 REV__ 前缀删除。"),
    ParameterSpec("remove_contaminants","去除污染物记录","true",("true","false"),kind="boolean",description="只按本行 Potential contaminant=+ 排除；不根据候选编号中的 CON__ 前缀删除。"),
)

def maxquant_location(source,profiles):
    selected=Path(source).expanduser().resolve()
    if selected.is_file():selected=selected.parent
    names={name for spec in profiles for name in spec.input_files}
    candidates=(selected,selected/"txt",selected/"combined/txt",selected/"results/combined/txt")
    root=next((folder for folder in candidates if any((folder/name).is_file() for name in names)),None)
    if root is None:raise PipelineError("没有找到已接入数据类型的结果表。请选择 MaxQuant 搜索工程或其中的 txt 文件夹。")
    return root

def maxquant_tsv_inspector(filename,prefix):
    """Reusable MaxQuant table header reader for explicitly registered adapters."""
    def inspect(root):
        file=Path(root)/filename
        if not file.is_file():return {"available":False,"files":[],"samples":[],"columns":[]}
        import re
        columns=native._header(file)
        samples=sorted((c[len(prefix):] for c in columns if c.startswith(prefix) and not re.search(r"___\d+$",c)),key=native._natural)
        return {"available":True,"files":[str(file)],"samples":samples,"columns":columns}
    return inspect

def maxquant_suggest_group(sample):
    # Keep the previously verified suggestions; an unrecognized name is unused.
    import re
    text=sample.casefold()
    if re.match(r"^(con|ctrl|control)(?:[_\- .]|\d|$)",text):return "control"
    if re.match(r"^(scrav|case|treat|treated)(?:[_\- .]|\d|$)",text):return "case"
    return "exclude"

def run_standard_maxquant(context):
    chosen=set(context.plan.datasets)
    modes={frozenset(("protein",)):"protein",frozenset(("acetyl",)):"acetyl",frozenset(("protein","acetyl")):"both"}
    if frozenset(chosen) not in modes:raise PipelineError("此运行器未实现所选数据类型。")
    options=dict(context.plan.source_options)
    for key in context.plan.datasets:options.update(context.plan.dataset_options[key])
    options["mode"]=modes[frozenset(chosen)]
    return native.run_maxquant_import(context.plan.source_dir,list(context.plan.sample_mapping),options,context.cancel_event)

def _load_existing_inputs(app,outputs):
    roles={item["role"]:item["path"] for item in outputs}
    pro=roles.get("protein_input");ace=roles.get("acetyl_input");design=roles.get("sample_design")
    if pro:
        previous=app.input_var.get();app.input_var.set(pro);app.import_plans.pop("protein",None)
        if design:app.design_var.set(design)
        app.analysis_vars["case_group"].set("SCRaV");app.analysis_vars["control_group"].set("Con")
        if previous!=pro:app.protein_centered_var.set("")
    if ace:app.acetyl_input_var.set(ace);app.import_plans.pop("acetyl",None)

def protein_handoff(app,outputs):
    _load_existing_inputs(app,outputs);app._show_page("preprocess")
    app.workspace_notice_var.set("已载入整理好的蛋白定量表和样本设计。")

def acetyl_handoff(app,outputs):
    _load_existing_inputs(app,outputs);app._show_page("acetyl")
    app.workspace_notice_var.set("已载入乙酰化位点表；请使用对应蛋白中心化结果继续处理。")

def gene_name_warnings(prefix):
    def warnings(result):
        count=sum(int(result.metrics.get(prefix+"_gene_"+kind,"0")) for kind in ("accession_placeholder","reference_ambiguous"))
        return (f"{count}条记录未确认基因名称，已保留原编号；详见详细记录。",) if count else ()
    return warnings

def register_builtins(registry):
    registry.register_source(PreparationSource("maxquant","MaxQuant",maxquant_location,SOURCE_PARAMETERS,search_reference,maxquant_suggest_group,description="读取已完成搜索的结果表。",recover=recover_maxquant_plan))
    registry.register_runner(PreparationRunner("standard","maxquant",("protein","acetyl"),run_standard_maxquant))
    design=PreparedOutput("design","样本设计","sample-design.csv","sample_design","design_file")
    registry.register_dataset(PreparationDataset("protein","maxquant","蛋白质组",("proteinGroups.txt",),maxquant_tsv_inspector("proteinGroups.txt","LFQ intensity "),"standard",(
        PreparedOutput("table","蛋白定量表","pro.xlsx","protein_input","protein_file"),design),(
        ParameterSpec("remove_site_only","去除仅靠修饰位点鉴定的蛋白","true",("true","false"),kind="boolean",description="蛋白组 Only identified by site 标记。"),
        ParameterSpec("min_unique_peptides","最少特异肽段数","0",kind="integer",minimum=0,description="默认0，不附加肽段数门槛。")),
        description="提取每个蛋白组的LFQ强度，整理为蛋白组预处理输入。",input_metric="protein_input",output_metric="protein_output",excluded_metric="protein_excluded",handoff_label="进入蛋白组预处理",handoff=protein_handoff,warnings=gene_name_warnings("protein")))
    registry.register_dataset(PreparationDataset("acetyl","maxquant","乙酰化组",("Acetyl (K)Sites.txt",),maxquant_tsv_inspector("Acetyl (K)Sites.txt","Intensity "),"standard",(
        PreparedOutput("table","乙酰化位点表","ace.xlsx","acetyl_input","ace_file"),design),(
        ParameterSpec("localization_min","位点定位可信度下限","0.75",kind="number",minimum=0,maximum=1,description="范围0–1；默认0.75，填0保留全部定位概率。"),),
        samples=SampleRule(exact=(("case",3),("control",3)),description="当前后续乙酰化模块要求两组各三个重复"),description="整理赖氨酸乙酰化位点的样本总强度，蛋白丰度矫正在后续预处理中完成。",input_metric="acetyl_input",output_metric="acetyl_output",excluded_metric="acetyl_excluded",handoff_label="进入乙酰化组预处理",handoff=acetyl_handoff,warnings=gene_name_warnings("acetyl")))

def legacy_plan(source_dir="",options=None,mapping=()):
    values=native.settings(options)
    datasets=("protein","acetyl") if values["mode"]=="both" else (values["mode"],)
    shared={p.key:values[p.key] for p in SOURCE_PARAMETERS}
    own={key:({"min_unique_peptides":values["min_unique_peptides"],"remove_site_only":values["remove_site_only"]} if key=="protein" else {"localization_min":values["localization_min"]}) for key in ("protein","acetyl")}
    return PreparationPlan("maxquant",source_dir,datasets,tuple(mapping),shared,own)

def legacy_result_summary(result):
    folder=Path(result.run_dir);items=[];outputs=[];keys=[]
    for key,label,name,role,pipeline in (("protein","蛋白质组","pro.xlsx","protein_input","protein_file"),("acetyl","乙酰化组","ace.xlsx","acetyl_input","ace_file")):
        if not (folder/name).is_file():continue
        keys.append(key);items.append({"dataset_key":key,"label":label,"status":"complete","input_rows":result.metrics.get(key+"_input",""),"output_rows":result.metrics.get(key+"_output",""),"excluded_rows":result.metrics.get(key+"_excluded","")})
        outputs.append({"dataset_key":key,"key":"table","label":"整理表","relative_path":name,"path":str(folder/name),"role":role,"pipeline_input":pipeline})
        if (folder/"sample-design.csv").is_file():outputs.append({"dataset_key":key,"key":"design","label":"样本设计","relative_path":"sample-design.csv","path":str(folder/"sample-design.csv"),"role":"sample_design","pipeline_input":"design_file"})
    if not keys:raise PipelineError("没有可识别的整理结果索引；旧结果保持原位。")
    return {"schema_version":0,"source_key":"maxquant","source_label":"MaxQuant","dataset_keys":keys,"status":result.metrics.get("status","complete"),"items":items,"outputs":outputs}


def recover_maxquant_plan(plan,result):
    import json
    source_dir=plan.source_dir;options=dict(plan.source_options)
    root=Path(result.run_dir)
    candidates=list(root.rglob("import-settings.json"))
    if not candidates:
        from app.preparation import read_preparation_summary
        summary=read_preparation_summary(result)
        parents=dict.fromkeys(Path(output['path']).parent for output in summary['outputs'])
        candidates=[parent/'import-settings.json' for parent in parents if (parent/'import-settings.json').is_file()]
    for file in candidates:
        config=json.loads(file.read_text(encoding="utf-8"));snapshot=file.parent/"source"
        if not Path(source_dir).exists() and (snapshot/"proteinGroups.txt").is_file():source_dir=str(snapshot)
        if not Path(source_dir).exists() and (snapshot/"Acetyl (K)Sites.txt").is_file():source_dir=str(snapshot)
        for key,native_key in (("fasta_file","search_fasta"),("reference_file","annotation_reference")):
            candidate=snapshot/Path(config.get("source_snapshots",{}).get(native_key,"")).name
            if not Path(options.get(key,"")).is_file() and candidate.is_file():options[key]=str(candidate)
        break
    return PreparationPlan(plan.source_key,source_dir,plan.datasets,plan.sample_mapping,options,plan.dataset_options)
