"""Extensible raw-result preparation: source, dataset, runner and output roles.

The orchestration and UI never choose a biological calculation for an unknown
omics type. Each dataset declares a real inspector, runner and sample rule.
"""
from __future__ import annotations

from app.output_paths import output_session
import csv,json,re,tempfile,threading
from dataclasses import asdict,dataclass,field
from pathlib import Path
from collections import Counter
from typing import Callable
from app.module_contracts import ParameterSpec
from app.proteomics import RUNS_DIR,PipelineError,RunResult
from app.output_paths import bind_task

@dataclass(frozen=True)
class SampleRule:
    minimum: tuple[tuple[str,int],...] = (("case",2),("control",2))
    exact: tuple[tuple[str,int],...] = ()
    description: str = "两组，每组至少两个样本"
    def validate(self,mapping,label):
        counts=Counter(m["group"] for m in mapping)
        if any(counts[g]<n for g,n in self.minimum) or any(counts[g]!=n for g,n in self.exact):
            raise PipelineError(label+"："+self.description+"。请核对样本分组。")

@dataclass(frozen=True)
class PreparedOutput:
    key: str
    label: str
    filename: str
    role: str
    pipeline_input: str = ""

@dataclass(frozen=True)
class PreparationSource:
    key: str
    label: str
    locate: Callable
    parameters: tuple[ParameterSpec,...] = ()
    auto_options: Callable | None = None
    suggest_group: Callable | None = None
    input_kind: str = "directory"
    groups: tuple[tuple[str,str],...] = (("case","实验组"),("control","对照组"),("exclude","不使用"))
    description: str = ""
    recover: Callable | None = None

@dataclass(frozen=True)
class PreparationRunner:
    key: str
    source_key: str
    datasets: tuple[str,...]
    run: Callable

@dataclass(frozen=True)
class PreparationDataset:
    key: str
    source_key: str
    label: str
    input_files: tuple[str,...]
    inspect: Callable
    runner_key: str
    outputs: tuple[PreparedOutput,...]
    parameters: tuple[ParameterSpec,...] = ()
    samples: SampleRule = field(default_factory=SampleRule)
    description: str = ""
    input_metric: str = "input_rows"
    output_metric: str = "output_rows"
    excluded_metric: str = "excluded_rows"
    handoff_label: str = ""
    handoff: Callable | None = None
    warnings: Callable | None = None

@dataclass(frozen=True)
class PreparationPlan:
    source_key: str
    source_dir: str
    datasets: tuple[str,...]
    sample_mapping: tuple[dict,...] = ()
    source_options: dict[str,str] = field(default_factory=dict)
    dataset_options: dict[str,dict[str,str]] = field(default_factory=dict)
    def to_dict(self):return asdict(self)
    @classmethod
    def from_dict(cls,value):
        if not isinstance(value,dict):raise PipelineError("整理配置须为对象。")
        return cls(str(value.get("source_key","")),str(value.get("source_dir","")),tuple(value.get("datasets",())),tuple(dict(m) for m in value.get("sample_mapping",())),dict(value.get("source_options",{})),{k:dict(v) for k,v in value.get("dataset_options",{}).items()})

@dataclass(frozen=True)
class PreparationContext:
    plan: PreparationPlan
    datasets: tuple[PreparationDataset,...]
    inspection: dict
    cancel_event: object = None

def _key(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z][a-z0-9_]*",value):raise ValueError("整理模块标识须为小写字母、数字和下划线。")

def _parameters(parameters):
    if len({p.key for p in parameters})!=len(parameters):raise ValueError("整理参数标识重复。")
    for parameter in parameters:
        if not isinstance(parameter,ParameterSpec):raise ValueError("整理参数须使用 ParameterSpec。")
        parameter.validate(parameter.default)

class PreparationRegistry:
    def __init__(self):self._sources={};self._runners={};self._datasets={};self._lock=threading.RLock()
    def register_source(self,spec):
        _key(spec.key);_parameters(spec.parameters)
        if not callable(spec.locate) or spec.input_kind not in ("directory","file"):raise ValueError("数据来源须声明输入类型与定位器。")
        if len(dict(spec.groups))!=len(spec.groups) or len({label for _,label in spec.groups})!=len(spec.groups) or "exclude" not in dict(spec.groups):raise ValueError("样本分组须唯一并包含 exclude。")
        with self._lock:
            if spec.key in self._sources or spec.label in {s.label for s in self._sources.values()}:raise ValueError("数据来源已注册："+spec.key)
            self._sources[spec.key]=spec
    def register_runner(self,spec):
        _key(spec.key)
        if not spec.datasets or len(set(spec.datasets))!=len(spec.datasets) or not callable(spec.run):raise ValueError("运行器须声明明确的数据类型与函数。")
        with self._lock:
            if spec.source_key not in self._sources or (spec.source_key,spec.key) in self._runners:raise ValueError("运行器来源不存在或标识重复。")
            self._runners[spec.source_key,spec.key]=spec
    def register_dataset(self,spec):
        _key(spec.key);_parameters(spec.parameters)
        with self._lock:
            runner=self._runners.get((spec.source_key,spec.runner_key))
            if runner is None or spec.key not in runner.datasets:raise ValueError("数据类型缺少明确支持它的运行器；不会套用其他组学逻辑。")
            if (spec.source_key,spec.key) in self._datasets:raise ValueError("数据类型已注册。")
            if not spec.input_files or not callable(spec.inspect) or not spec.outputs:raise ValueError("数据类型须声明输入识别器和输出。")
            if len({o.key for o in spec.outputs})!=len(spec.outputs):raise ValueError("输出标识重复。")
            for output in spec.outputs:
                path=Path(output.filename)
                if path.is_absolute() or ".." in path.parts or not output.role:raise ValueError("输出文件名须在模块结果目录内，并声明用途。")
            groups=dict(self._sources[spec.source_key].groups)
            if any(g not in groups or not isinstance(n,int) or n<0 for g,n in spec.samples.minimum+spec.samples.exact):raise ValueError("样本要求引用了无效分组或数量。")
            self._datasets[spec.source_key,spec.key]=spec
    def sources(self):return tuple(self._sources.values())
    def source(self,key):
        try:return self._sources[key]
        except KeyError as error:raise PipelineError("尚未接入的数据来源："+str(key)) from error
    def datasets(self,source_key):return tuple(s for (source,_),s in self._datasets.items() if source==source_key)
    def dataset(self,source_key,key):
        try:return self._datasets[source_key,key]
        except KeyError as error:raise PipelineError("尚未接入的数据类型："+str(key)) from error
    def runner(self,source,key):return self._runners[source,key]

_DEFAULT=None

def default_registry():
    global _DEFAULT
    if _DEFAULT is None:
        from app.preparation_builtins import register_builtins
        registry=PreparationRegistry();register_builtins(registry);_DEFAULT=registry
    return _DEFAULT

def normalized_plan(plan,registry=None):
    registry=registry or default_registry();plan=PreparationPlan.from_dict(plan) if isinstance(plan,dict) else plan
    if not isinstance(plan,PreparationPlan):raise PipelineError("无效的整理配置。")
    source=registry.source(plan.source_key)
    if not plan.datasets or len(set(plan.datasets))!=len(plan.datasets):raise PipelineError("请至少选择一种数据类型，且不能重复。")
    def values(parameters,supplied):
        if set(supplied)-{p.key for p in parameters}:raise PipelineError("整理配置包含当前模块不支持的参数。")
        try:return {p.key:p.validate(supplied.get(p.key,p.default)) for p in parameters}
        except ValueError as error:raise PipelineError(str(error)) from error
    shared=values(source.parameters,plan.source_options)
    known={s.key for s in registry.datasets(plan.source_key)}
    if set(plan.dataset_options)-known:raise PipelineError("配置包含尚未注册数据类型的参数。")
    datasets={}
    for key in dict.fromkeys(plan.datasets+tuple(plan.dataset_options)):
        spec=registry.dataset(plan.source_key,key);supplied=plan.dataset_options.get(key,{})
        if key in plan.datasets:datasets[key]=values(spec.parameters,supplied)
        else:
            if set(supplied)-{p.key for p in spec.parameters}:raise PipelineError("未选择数据类型的草稿含未知参数。")
            datasets[key]={p.key:str(supplied.get(p.key,p.default)) for p in spec.parameters}
    return PreparationPlan(plan.source_key,plan.source_dir,plan.datasets,plan.sample_mapping,shared,datasets)

def inspect_preparation(source_key,source_dir,registry=None):
    registry=registry or default_registry();source=registry.source(source_key);profiles=registry.datasets(source_key)
    if not profiles:raise PipelineError("该数据来源还没有可用整理模块。")
    root=Path(source.locate(source_dir,profiles)).expanduser().resolve()
    results={spec.key:dict(spec.inspect(root)) for spec in profiles}
    samples=tuple(dict.fromkeys(sample for info in results.values() if info.get("available") for sample in info.get("samples",())))
    mapping=[{"experiment":s,"group":source.suggest_group(s) if source.suggest_group else "exclude"} for s in samples]
    auto=dict(source.auto_options(root)) if source.auto_options else {}
    return {"source_key":source_key,"root":str(root),"datasets":results,"samples":list(samples),"sample_mapping":mapping,"suggested_options":auto}

def validate_preparation(plan,registry=None,inspection=None):
    registry=registry or default_registry();plan=normalized_plan(plan,registry)
    info=inspection or inspect_preparation(plan.source_key,plan.source_dir,registry)
    source=registry.source(plan.source_key);groups=dict(source.groups)
    mapping=tuple(dict(m) for m in (plan.sample_mapping or tuple(info["sample_mapping"])))
    if any(set(m)!={"experiment","group"} or m["group"] not in groups for m in mapping):raise PipelineError("样本映射的列或分组不符合所选数据来源。")
    names=[m["experiment"] for m in mapping]
    if len(set(names))!=len(names) or set(names)-set(info["samples"]):raise PipelineError("样本映射重复或包含不存在的样本。")
    active_names={name for key in plan.datasets for name in info["datasets"][key].get("samples",())}
    selected=tuple(m for group,_ in source.groups if group!="exclude" for m in mapping if m["group"]==group and m["experiment"] in active_names)
    if not selected and any(registry.dataset(plan.source_key,key).samples.minimum or registry.dataset(plan.source_key,key).samples.exact for key in plan.datasets):raise PipelineError("请选择要整理的样本并设置分组。")
    for key in plan.datasets:
        spec=registry.dataset(plan.source_key,key);entry=info["datasets"][key]
        if not entry.get("available"):raise PipelineError(spec.label+" 缺少输入文件："+"、".join(spec.input_files))
        missing={m["experiment"] for m in selected}-set(entry.get("samples",()))
        if missing and (entry.get("samples") or spec.samples.minimum or spec.samples.exact):raise PipelineError(spec.label+" 缺少所选样本："+"、".join(sorted(missing)))
        spec.samples.validate(selected,spec.label)
    return PreparationPlan(plan.source_key,plan.source_dir,plan.datasets,selected,plan.source_options,plan.dataset_options),info

def _json(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")

def read_preparation_summary(result):
    path=Path(result.run_dir)/"preparation-summary.json"
    if not path.is_file():
        from app.preparation_builtins import legacy_result_summary
        return legacy_result_summary(result)
    summary=json.loads(path.read_text(encoding="utf-8"));root=Path(result.run_dir).resolve()
    if "output_root_relative" in summary:
        root=(root/summary["output_root_relative"]).resolve()
        container=next((p.parent for p in path.parents if p.name=="运行记录"),None)
        if container is None or not root.is_relative_to(container):raise PipelineError("整理记录的输出根目录越界。")
    for item in summary.get("outputs",[]):
        file=(root/item["relative_path"]).resolve()
        if not file.is_relative_to(root):raise PipelineError("整理记录包含任务目录以外的文件。")
        item["path"]=str(file)
    return summary

def pipeline_outputs(result):
    return {item["pipeline_input"]:str(item["path"]) for item in read_preparation_summary(result)["outputs"] if item.get("pipeline_input")}

def handoff_preparation(app,result,dataset_key,registry=None):
    registry=registry or default_registry();summary=read_preparation_summary(result)
    spec=registry.dataset(summary["source_key"],dataset_key)
    if spec.handoff is None:raise PipelineError("该数据类型的后续分析模块尚未接入，可先打开整理表。")
    own=[o for o in summary["outputs"] if o["dataset_key"]==dataset_key]
    if not own or any(not Path(o["path"]).is_file() for o in own):raise PipelineError("整理文件缺失，请重新整理。")
    return spec.handoff(app,summary["outputs"])

@output_session
def run_preparation(plan,cancel_event=None,registry=None):
    registry=registry or default_registry();plan,inspection=validate_preparation(plan,registry)
    if cancel_event is not None and cancel_event.is_set():raise PipelineError("整理已取消。")
    from app.output_paths import record_run_dir, comparison_folder
    import os
    folder=record_run_dir("整理记录",root=RUNS_DIR)
    native=comparison_folder()
    _json(folder/"preparation-plan.json",plan.to_dict())
    groups={}
    for key in plan.datasets:
        spec=registry.dataset(plan.source_key,key)
        separate=key if plan.source_key=="maxquant" and spec.runner_key=="standard" and key in {'protein','acetyl'} else ''
        groups.setdefault((spec.runner_key,separate),[]).append(spec)
    items=[];outputs=[];logs=[];bindings={}
    with bind_task(native,None):
        for runner_key,profiles in groups.items():
            if cancel_event is not None and cancel_event.is_set():break
            try:
                subset=PreparationPlan(plan.source_key,inspection["root"],tuple(s.key for s in profiles),plan.sample_mapping,plan.source_options,{s.key:plan.dataset_options[s.key] for s in profiles})
                result=registry.runner(plan.source_key,runner_key[0]).run(PreparationContext(subset,tuple(profiles),inspection,cancel_event))
                if not isinstance(result,RunResult) or result.metrics.get("status")!="complete":raise PipelineError("整理运行器没有返回完整成功结果。")
                run=Path(result.run_dir).resolve()
                if run==native.resolve() or not run.is_relative_to(native.resolve()):raise PipelineError("整理适配器必须把结果写入本次分配的模块目录。")
                batch_outputs=[];pending_bindings=dict(bindings)
                for spec in profiles:
                    for output in spec.outputs:
                        file=(run/output.filename).resolve()
                        if not file.is_relative_to(run) or not file.is_file():raise PipelineError(spec.label+" 缺少已声明输出："+output.label)
                        pipeline_input=output.pipeline_input
                        if plan.source_key=='maxquant' and spec.key=='acetyl' and 'protein' in plan.datasets and pipeline_input=='design_file':pipeline_input=''
                        if pipeline_input and pipeline_input in pending_bindings and pending_bindings[pipeline_input]!=str(file):raise PipelineError("不同模块输出了用途相同但文件不同的结果，请分开整理。")
                        if pipeline_input:pending_bindings[pipeline_input]=str(file)
                        batch_outputs.append({"dataset_key":spec.key,"key":output.key,"label":output.label,"relative_path":file.relative_to(native).as_posix(),"role":output.role,"pipeline_input":pipeline_input})
                for output in batch_outputs:
                    if output["pipeline_input"]:bindings[output["pipeline_input"]]=str(native/output["relative_path"])
                outputs.extend(batch_outputs)
                for spec in profiles:
                    items.append({"dataset_key":spec.key,"label":spec.label,"status":"complete","input_rows":result.metrics.get(spec.input_metric,""),"output_rows":result.metrics.get(spec.output_metric,""),"excluded_rows":result.metrics.get(spec.excluded_metric,""),"run_relative":run.relative_to(native).as_posix(),"warnings":list(spec.warnings(result)) if spec.warnings else []})
                logs.append(result.log)
            except Exception as error:
                for spec in profiles:items.append({"dataset_key":spec.key,"label":spec.label,"status":"cancelled" if cancel_event is not None and cancel_event.is_set() else "failed","error":str(error)})
                logs.append(str(error)+"\n"+str(getattr(error,"log","")))
    if plan.source_key=='maxquant' and set(plan.datasets)=={'protein','acetyl'}:
        # Preserve the existing project recovery entry: its source snapshot can
        # still be opened as one MaxQuant input after the original is moved.
        import shutil
        successful={item['dataset_key']:native/item['run_relative'] for item in items if item['status']=='complete'}
        if set(successful)=={'protein','acetyl'}:
            target=successful['protein']/'source'/'Acetyl (K)Sites.txt'
            source=successful['acetyl']/'source'/'Acetyl (K)Sites.txt'
            if source.is_file() and not target.exists():shutil.copyfile(source,target)
    statuses={i["status"] for i in items}
    status="cancelled" if cancel_event is not None and cancel_event.is_set() else "complete" if statuses=={"complete"} and len(items)==len(plan.datasets) else "partial" if "complete" in statuses else "failed"
    summary={"output_root_relative":os.path.relpath(native,folder),"schema_version":1,"source_key":plan.source_key,"source_label":registry.source(plan.source_key).label,"dataset_keys":list(plan.datasets),"status":status,"items":items,"outputs":outputs}
    _json(folder/"preparation-summary.json",summary)
    report="原始结果整理\n\n"+"\n".join(i["label"]+"："+(("完成；输出 "+str(i["output_rows"])+" 行" if i.get("output_rows","")!="" else "完成") if i["status"]=="complete" else i.get("error",i["status"])) for i in items)+"\n\n按所选模块整理输入表，后续预处理独立进行。"
    report+="".join("\n提示："+warning for item in items for warning in item.get("warnings",[]))
    (folder/"整理说明.txt").write_text(report,encoding="utf-8");(folder/"运行日志.log").write_text("\n\n".join(logs),encoding="utf-8")
    metrics={"stage":"data_preparation","status":status,"source":plan.source_key,"dataset_count":str(len(plan.datasets))}
    with (folder/"run_info.tsv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,delimiter="\t");writer.writerow(("key","value"));writer.writerows(metrics.items())
    from app.module_contracts import get_module
    _json(folder/"module.json",{"schema_version":1,"contract":get_module("data_preparation").manifest(),"effective_plan":plan.to_dict()})
    files={"整理配置":folder/"preparation-plan.json","结果索引":folder/"preparation-summary.json","整理说明":folder/"整理说明.txt","详细日志":folder/"运行日志.log","运行记录":folder/"run_info.tsv"}
    files.update({registry.dataset(plan.source_key,o["dataset_key"]).label+" · "+o["label"]:native/o["relative_path"] for o in outputs})
    return RunResult(folder,metrics,files,report+"\n\n"+"\n\n".join(logs))
