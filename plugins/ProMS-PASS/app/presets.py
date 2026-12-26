"""Reusable analysis presets and sequential batch orchestration.

Each module still owns an independent run directory.  A batch directory only
records the chosen preset, the inputs, and links to those module results.
"""

from __future__ import annotations

from app.output_paths import output_session

import csv
import json
import re
import shutil
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4

from app.acetylation import run_acetyl_preprocess, run_acetyl_volcano
from app.maxquant_import import run_maxquant_import, settings as maxquant_settings
from app.preparation import PreparationPlan,default_registry,normalized_plan,run_preparation,pipeline_outputs
from app.preparation_builtins import legacy_plan
from app.david_analysis import run_david_analysis
from app.graphs import GraphSource, catalog as graph_catalog, run_graph
from app.proteomics import (
    APP_DIR,
    CONFIG_DIR,
    RUNS_DIR,
    PipelineError,
    RunResult,
    read_settings,
    run_preprocess,
    run_volcano,
)
from app.preprocess_summary import render_preprocess_summary

PRESETS_DIR = APP_DIR / "presets"
DEFAULT_DESIGN = "bundled:sample-design.csv"
PRESET_SCHEMA_VERSION = 7
DAVID_DEFAULTS = {
    "analysis_mode":"preprocessed", "custom_rules":"{}",
    "dataset": "protein", "direction": "up", "species": "",
    "ease_threshold": "1.0", "min_count": "2",
    "id_type": "REFSEQ_PROTEIN",
    "connection_mode": "system",
    "background_mode": "david", "background_file": "", "foreground_file": "", "loc_policy": "keep",
    "background_import": "",
}


@dataclass(frozen=True)
class WorkflowPreset:
    name: str
    stages: tuple[str, ...]
    design_file: str
    analysis: dict[str, str]
    plot: dict[str, str]
    acetyl_plot: dict[str, str] = field(default_factory=dict)
    graph_settings: dict[str, dict[str, str]] = field(default_factory=dict)
    david_settings: dict[str, str] = field(default_factory=dict)
    maxquant_settings: dict[str, str] = field(default_factory=dict)
    preparation_settings: dict = field(default_factory=dict)
    migration_note: str = ""
    workflow_mode: str = "custom"
    source_layout: str = "legacy"
    preparation_by_dataset: dict = field(default_factory=dict)
    design_rows: tuple[dict, ...] = ()


@dataclass(frozen=True)
class BatchItem:
    label: str
    protein_file: str = ""
    ace_file: str = ""
    protein_centered_file: str = ""
    preprocess_dir: str = ""
    acetyl_dir: str = ""
    site_dir: str = ""
    external_file: str = ""
    external_file_2: str = ""
    enzyme_coverage_file: str = ""
    enzyme_points_file: str = ""
    enrichment_path: str = ""
    maxquant_dir: str = ""
    preparation_source: str = ""
    protein_maxquant_dir: str = ""
    acetyl_maxquant_dir: str = ""
    protein_result_dir: str = ""
    sample_map_file: str = ""
    preparation_overrides: str = ""
    gene_set_name: str = ""
    foreground_file: str = ""
    background_file: str = ""
    gene_set_inputs: str = ""
    protein_matrix_file: str = ""
    acetyl_matrix_file: str = ""
    matrix_inputs: str = ""
    matrix_files: str = ""
    graph_inputs: str = ""


@dataclass(frozen=True)
class BatchProgress:
    item_index: int  # 1-based
    item_total: int
    label: str
    stage: str
    state: str  # started, completed, failed, cancelled, skipped
    message: str


@dataclass(frozen=True)
class BatchItemResult:
    index: int
    label: str
    status: str  # complete, failed, cancelled, skipped
    stage_results: dict[str, RunResult] = field(default_factory=dict)
    failed_stage: str = ""
    error: str = ""
    steps: tuple[dict, ...] = ()


@dataclass(frozen=True)
class BatchResult:
    run_dir: Path
    status: str  # complete, partial, failed, cancelled
    items: tuple[BatchItemResult, ...]
    summary_file: Path
    log: str


@dataclass(frozen=True)
class StageSpec:
    key: str
    label: str
    required_inputs: tuple[str, ...]
    produced_inputs: dict[str, Callable[[RunResult], str]]
    executor: Callable[["_StageContext"], RunResult]


@dataclass
class _StageContext:
    item: BatchItem
    preset: WorkflowPreset
    design_file: Path | None
    inputs: dict[str, str]
    completed: dict[str, RunResult]
    cancel_event: threading.Event | None
    david_email: str = ""
    resume_from: str | None = None


def preparation_plan(preset,source=""):
    plan=PreparationPlan.from_dict(preset.preparation_settings) if preset.preparation_settings else legacy_plan(source,preset.maxquant_settings)
    return normalized_plan(PreparationPlan(plan.source_key,source,plan.datasets,plan.sample_mapping,plan.source_options,plan.dataset_options))


def _run_maxquant_stage(context: _StageContext) -> RunResult:
    if context.preset.source_layout == "separate":
        return _run_separate_preparation(context)
    source=context.inputs.get("preparation_source") or context.inputs.get("maxquant_dir", "")
    result=run_preparation(preparation_plan(context.preset,source),cancel_event=context.cancel_event)
    if result.metrics.get("status")!="complete":
        raise PipelineError("原始结果整理未全部完成，请查看整理记录："+str(result.run_dir),result.log)
    return result


def _run_separate_preparation(context):
    from app.output_paths import record_run_dir, comparison_folder
    import os
    folder = record_run_dir("分源整理记录",root=RUNS_DIR)
    output_root = comparison_folder()
    outputs, files, logs = [], {}, []
    base = preparation_plan(context.preset)
    for dataset in base.datasets:
        source = context.inputs.get(dataset+"_maxquant_dir") or context.inputs.get("preparation_source") or context.inputs.get("maxquant_dir", "")
        overrides=json.loads(context.item.preparation_overrides) if context.item.preparation_overrides else {}
        own = overrides.get(dataset) or context.preset.preparation_by_dataset.get(dataset)
        plan = PreparationPlan.from_dict(own) if own else base
        plan = replace(plan, source_dir=source, datasets=(dataset,))
        result = run_preparation(plan, cancel_event=context.cancel_event)
        if result.metrics.get("status") != "complete":
            raise PipelineError(dataset+" MaxQuant 整理未完成："+str(result.run_dir), result.log)
        for key, path in pipeline_outputs(result).items():
            # The protein design must not be replaced by the acetyl source.
            if key == "design_file" and dataset == "acetyl" and "protein" in base.datasets: continue
            outputs.append({"pipeline_input":key,"relative_path":str(Path(path).relative_to(output_root)),"dataset_key":dataset})
            files[dataset+" · "+key] = Path(path)
        logs.append(result.log)
    (folder/"preparation-summary.json").write_text(json.dumps({"output_root_relative":os.path.relpath(output_root,folder),"source_key":base.source_key,"outputs":outputs},ensure_ascii=False,indent=2),encoding="utf-8")
    _write_tsv(folder/"run_info.tsv", {"stage":"raw-preparation","status":"complete"})
    return RunResult(folder,{"stage":"raw-preparation","status":"complete"},files,"\n".join(logs))


def _run_preprocess_stage(context: _StageContext) -> RunResult:
    design = context.inputs.get("design_file") or context.design_file
    if not design:
        raise PipelineError("预设缺少样本设计 CSV。")
    return run_preprocess(
        context.inputs["protein_file"],
        str(design),
        context.preset.analysis,
        cancel_event=context.cancel_event,
    )


def _run_volcano_stage(context: _StageContext) -> RunResult:
    from app.paper_style import styled_call
    settings = {**context.preset.plot, **context.preset.graph_settings.get("volcano", {})}
    return styled_call(run_volcano, settings, context.inputs["preprocess_dir"], cancel_event=context.cancel_event)


def _run_acetyl_stage(context: _StageContext) -> RunResult:
    protein = context.inputs.get("protein_centered_file", "")
    options={}
    if context.inputs.get("protein_result_dir"):
        from app.protein_reuse import resolve_protein_result
        protein = str(resolve_protein_result(context.inputs["protein_result_dir"])[0].files["中心化结果表"])
    if context.preset.source_layout == "separate":
        from app.protein_reuse import align_for_acetyl, reuse_context
        original=protein
        protein, report = align_for_acetyl(context.inputs["ace_file"], protein, context.inputs.get("sample_map_file", ""))
        options["reuse_context"]=reuse_context(original,report)
    return run_acetyl_preprocess(
        context.inputs["ace_file"], protein,
        cancel_event=context.cancel_event,
        **options,
    )


def _run_acetyl_volcano_stage(context: _StageContext) -> RunResult:
    from app.paper_style import styled_call
    settings = {**context.preset.acetyl_plot, **context.preset.graph_settings.get("acetyl_volcano", {})}
    return styled_call(run_acetyl_volcano, settings, context.inputs["acetyl_dir"], cancel_event=context.cancel_event)


def _run_david_stage(context: _StageContext) -> RunResult:
    settings = {**DAVID_DEFAULTS, **context.preset.david_settings}
    source_key = "preprocess_dir" if settings["dataset"] == "protein" else "acetyl_dir"
    try:
        ease_threshold = float(settings["ease_threshold"])
        min_count = int(settings["min_count"])
    except ValueError as exc:
        raise PipelineError("DAVID EASE 阈值和最小基因数须填写数字。") from exc
    background_import = {}
    if settings["analysis_mode"] == "preprocessed" and settings["background_mode"] == "file" and settings["background_import"]:
        background_import["background_import"] = json.loads(settings["background_import"])
    result = run_david_analysis(
        context.inputs.get(source_key,""), "custom" if settings["analysis_mode"]=="custom" else settings["dataset"], "custom" if settings["analysis_mode"]=="custom" else settings["direction"],
        settings["species"], context.david_email,
        **({'analysis_mode':'custom','custom_inputs':__import__('app.david_custom',fromlist=['batch_inputs']).batch_inputs(settings,context.inputs)} if settings['analysis_mode']=='custom' else {}),
        ease_threshold=ease_threshold, min_count=min_count,
        cancel_event=context.cancel_event,
        **({"connection_mode": settings["connection_mode"]} if settings["connection_mode"] != "system" else {}),
        **({"resume_from": context.resume_from} if context.resume_from else {}),
        **({key: settings[key] for key in ("background_mode", "background_file", "foreground_file", "loc_policy") if settings[key] != DAVID_DEFAULTS[key]}),
        **background_import,
        **({"id_type": settings["id_type"]} if settings["id_type"] != "OFFICIAL_GENE_SYMBOL" else {}),
    )
    return result


# Registration order controls execution order.  A future module only needs a
# StageSpec and executor; the batch loop below is independent of module code.
STAGES: dict[str, StageSpec] = {
    "maxquant_import": StageSpec("maxquant_import", "原始结果整理", ("preparation_source",),
        {"protein_file":lambda result:str(result.run_dir/"pro.xlsx"),
         "ace_file":lambda result:str(result.run_dir/"ace.xlsx"),
         "design_file":lambda result:str(result.run_dir/"sample-design.csv")}, _run_maxquant_stage),
    "preprocess": StageSpec(
        "preprocess", "蛋白组预处理", ("protein_file",),
        {
            "preprocess_dir": lambda result: str(result.run_dir),
            "protein_centered_file": lambda result: str(
                result.files["中心化结果表"]
            ),
        },
        _run_preprocess_stage,
    ),
    "acetyl": StageSpec(
        "acetyl", "乙酰化组预处理", ("ace_file", "protein_centered_file"),
        {"acetyl_dir": lambda result: str(result.run_dir)},
        _run_acetyl_stage,
    ),
    "david_enrichment": StageSpec(
        "david_enrichment", "DAVID 在线 GO/KEGG 分析", (),
        {
            "go_enrichment_path": lambda result: str(result.files["GO Chart"]),
            "kegg_enrichment_path": lambda result: str(result.files["KEGG Chart"]),
        },
        _run_david_stage,
    ),
    "volcano": StageSpec(
        "volcano", "蛋白组火山图", ("preprocess_dir",), {},
        _run_volcano_stage,
    ),
    "acetyl_volcano": StageSpec(
        "acetyl_volcano", "乙酰化组火山图", ("acetyl_dir",), {},
        _run_acetyl_volcano_stage,
    ),
}


def _run_catalog_graph(context: _StageContext, key: str) -> RunResult:
    david_result = context.completed.get("david_enrichment")
    enrichment_path = context.inputs.get("enrichment_path", "")
    settings = context.preset.graph_settings.get(key, {}).copy()
    from app.matrix_input import is_matrix, CUSTOM
    if is_matrix(key) and settings.get('matrix_source')==CUSTOM:
        dataset=key.split('_',1)[0]
        try:
            own=json.loads(context.inputs.get('matrix_inputs','') or '{}')
            if not isinstance(own,dict):raise ValueError('每行导入设置需要按图形保存的键值表')
            rules=own.get(key,own.get(dataset))
            if rules is not None:settings['matrix_import']=json.dumps(rules,ensure_ascii=False)
        except (ValueError,TypeError) as exc:raise PipelineError('本行矩阵导入设置无效：'+str(exc)) from exc
        from app.matrix_input import batch_file
        return run_graph(key,GraphSource(**{dataset+'_dir':batch_file(context.inputs,key)}),settings,context.cancel_event)
    if key in {"go_bubble", "kegg_bubble"} and "david_enrichment" in context.preset.stages:
        if david_result is not None and david_result.metrics.get("direction") == "both":
            from app.david_pair import run_paired_graph
            return run_paired_graph(key, david_result, settings, context.cancel_event, resume_from=context.resume_from)
        path_key = "go_enrichment_path" if key == "go_bubble" else "kegg_enrichment_path"
        enrichment_path = context.inputs.get(path_key, "")
        if david_result is not None:
            settings.update({
                "species": david_result.metrics["species"],
                "dataset": "自定义基因集" if david_result.metrics["dataset"]=="custom" else "蛋白组" if david_result.metrics["dataset"] == "protein" else "乙酰化组",
                "direction": david_result.metrics.get("set_name") or ("All" if david_result.metrics.get("foreground_file") else david_result.metrics["direction"].title()),
                "background": david_result.metrics.get("background_label", "自定义背景" if david_result.metrics.get("background") == "custom" else "DAVID 默认背景"),
                "id_type": david_result.metrics.get("id_type", "OFFICIAL_GENE_SYMBOL"),
            })
    source = GraphSource(
        protein_dir=context.inputs.get("preprocess_dir", ""),
        acetyl_dir=context.inputs.get("acetyl_dir", ""),
        site_dir=context.inputs.get("site_dir", ""),
        external_file=(
            context.inputs.get("ace_file", "") if key == "site_count" else
            context.inputs.get("enzyme_coverage_file", "") if key == "enzyme_coverage" else
            context.inputs.get("enzyme_points_file", "") if key.startswith("enzyme_scatter_") else
            context.inputs.get("external_file", "")
        ),
        external_file_2=context.inputs.get("external_file_2", ""),
        enrichment_path=enrichment_path,
    )
    return run_graph(key, source, settings,
                     cancel_event=context.cancel_event)


def stage_produced_inputs(spec, preset):
    if spec.key != "maxquant_import":return spec.produced_inputs
    plan=preparation_plan(preset);registry=default_registry()
    keys={output.pipeline_input for key in plan.datasets for output in registry.dataset(plan.source_key,key).outputs if output.pipeline_input}
    return {key:(lambda result,name=key:pipeline_outputs(result)[name]) for key in keys}


def stage_required_inputs(spec: StageSpec, preset: WorkflowPreset) -> tuple[str, ...]:
    """Resolve source-dependent inputs without changing the saved batch CSV."""
    from app.matrix_input import is_matrix, CUSTOM
    if is_matrix(spec.key) and preset.graph_settings.get(spec.key,{}).get('matrix_source')==CUSTOM:
        return (spec.key.split('_',1)[0]+'_matrix_file',)
    if preset.source_layout == "separate":
        if spec.key == "maxquant_import":
            return tuple(key+"_maxquant_dir" for key in preparation_plan(preset).datasets)
        if spec.key == "acetyl" and "preprocess" not in preset.stages:
            return ("ace_file", "protein_result_dir")
    if spec.key == "david_enrichment":
        settings={**DAVID_DEFAULTS, **preset.david_settings}
        if settings['analysis_mode']=='custom':
            return ('gene_set_name','foreground_file')+(('background_file',) if settings['background_mode']=='file' else ())
        dataset = settings["dataset"]
        return ("preprocess_dir",) if dataset == "protein" else ("acetyl_dir",)
    if spec.key in {"go_bubble", "kegg_bubble"} and "david_enrichment" in preset.stages:
        return ("go_enrichment_path",) if spec.key == "go_bubble" else ("kegg_enrichment_path",)
    return spec.required_inputs


def _graph_required_inputs(key: str, source_kind: str) -> tuple[str, ...]:
    if key == "site_count":
        return ("ace_file",)
    if key == "enzyme_coverage":
        return ("enzyme_coverage_file",)
    if key.startswith("enzyme_scatter_"):
        return ("enzyme_points_file",)
    return {
        "protein": ("preprocess_dir",),
        "acetyl": ("acetyl_dir",),
        "protein+acetyl": ("preprocess_dir", "acetyl_dir"),
        "site": ("site_dir",),
        "external": ("external_file",),
        "external_pair": ("external_file", "external_file_2"),
        "enrichment": ("enrichment_path",),
    }[source_kind]


def _automatic_sample_qc(preset, inputs, dataset, source_dir):
    """Use an explicit chart in place of the automatic one for the same data."""
    from app.custom_inputs import effective
    from app.matrix_input import CUSTOM, QC_SITE, SAMPLE_QC_KINDS

    field = "preprocess_dir" if dataset == "protein" else "acetyl_dir"
    pending = []
    for kind in SAMPLE_QC_KINDS:
        chart = f"{dataset}_{kind}"
        if chart in preset.stages:
            configured, bound = effective(preset, inputs, chart)
            settings = configured.graph_settings.get(chart, {})
            if (
                settings.get("matrix_source") != CUSTOM
                and (dataset == "protein" or settings.get("qc_level", QC_SITE) == QC_SITE)
                and Path(bound.get(field, "")).resolve() == source_dir.resolve()
            ):
                continue
        pending.append(kind)
    return tuple(pending)


for _graph in graph_catalog():
    if _graph.key in STAGES:
        if _graph.key in {"volcano", "acetyl_volcano"}:
            continue  # Existing stages retain their saved-preset compatibility.
        raise RuntimeError(f"Duplicate preset stage: {_graph.key}")
    STAGES[_graph.key] = StageSpec(
        _graph.key, _graph.label,
        _graph_required_inputs(_graph.key, _graph.source_kind),
        {"site_dir": lambda result: str(result.run_dir)}
        if _graph.key == "site_count" else {},
        lambda context, key=_graph.key: _run_catalog_graph(context, key),
    )

def _run_generic_graph(context, key):
    from app.generic_plots import run
    return run(key,context.inputs,context.preset.graph_settings.get(key,{}),context.cancel_event)


from app.generic_plots import catalog as generic_plot_catalog
for _graph in generic_plot_catalog():
    STAGES[_graph.key] = StageSpec(_graph.key,_graph.label,
        _graph_required_inputs(_graph.key,_graph.source_kind),{},
        lambda context,key=_graph.key:_run_generic_graph(context,key))


INPUT_LABELS = {
    "maxquant_dir": "旧版MaxQuant结果目录",
    "preparation_source": "原始结果位置",
    "protein_file": "蛋白组输入 Excel",
    "preprocess_dir": "已完成的蛋白组前处理结果目录",
    "ace_file": "乙酰化位点 Excel",
    "protein_centered_file": "蛋白组中心化 Excel",
    "acetyl_dir": "已完成的乙酰化组预处理结果目录",
    "site_dir": "已完成的乙酰化位点数统计目录",
    "external_file": "第一份外部输入文件",
    "external_file_2": "第二份外部输入文件",
    "enzyme_coverage_file": "乙酰化酶家族计数 CSV",
    "enzyme_points_file": "乙酰化酶散点信息 Excel",
    "enrichment_path": "DAVID 导出表或 GO 表格目录",
    "go_enrichment_path": "本次 DAVID GO Chart",
    "kegg_enrichment_path": "本次 DAVID KEGG Chart",
}
from app.workflow_config import FIELD_LABELS as _FLOW_FIELDS
INPUT_LABELS.update(_FLOW_FIELDS)


def _validate_stage_inputs(context: _StageContext, spec: StageSpec) -> None:
    if spec.key=='david_enrichment' and context.preset.david_settings.get('analysis_mode')=='custom':
        from app.david_custom import batch_inputs,removed_input_message
        warning=removed_input_message(batch_inputs(context.preset.david_settings,context.inputs))
        if warning:raise PipelineError(warning)
        from app.workflow_config import compile_workflow
        missing=compile_workflow(replace(context.preset,stages=(spec.key,))).missing(context.inputs)
        if missing:raise PipelineError('该行缺少：'+'、'.join(INPUT_LABELS.get(k,k) for k in missing))
        return
    if spec.key=="maxquant_import":context.inputs["preparation_source"]=context.inputs.get("preparation_source") or context.inputs.get("maxquant_dir", "")
    for name in stage_required_inputs(spec, context.preset):
        if name.endswith('_matrix_file'):
            from app.matrix_input import batch_file
            if batch_file(context.inputs,spec.key):continue
        if name == "protein_result_dir" and context.inputs.get("protein_centered_file"): continue
        if name.endswith("_maxquant_dir") and len(preparation_plan(context.preset).datasets)==1 and (context.inputs.get("preparation_source") or context.inputs.get("maxquant_dir")): continue
        if not context.inputs.get(name, "").strip():
            raise PipelineError(f"该行缺少{INPUT_LABELS.get(name, name)}。")


def _portable_design(value: str) -> str:
    """Represent the bundled sample design independently of install location."""
    if value == DEFAULT_DESIGN:
        return value
    if value:
        try:
            if Path(value).expanduser().resolve() == (
                CONFIG_DIR / "sample-design.csv"
            ).resolve():
                return DEFAULT_DESIGN
        except OSError:
            pass
    return value


def _design_path(value: str) -> Path:
    if not value:
        raise PipelineError("预设缺少样本设计 CSV。")
    if value.startswith("bundled:"):
        name = value.partition(":")[2]
        root = CONFIG_DIR.resolve()
        candidate = (root / name).resolve()
        if candidate == root or not candidate.is_relative_to(root):
            raise PipelineError("预设中的内置样本设计路径无效。")
    else:
        candidate = Path(value).expanduser().resolve()
    if not candidate.is_file() or candidate.suffix.lower() != ".csv":
        raise PipelineError(f"样本设计 CSV 不存在：{candidate}")
    return candidate


def _validate_preset(
    preset: WorkflowPreset, *, legacy_v1: bool = False, allow_removed_id: bool = False,
) -> WorkflowPreset:
    if preset.workflow_mode not in {"protein","acetyl","joint","custom"} or preset.source_layout not in {"legacy","separate"}:
        raise PipelineError("流程类型或输入布局无效。")
    if "maxquant_import" in preset.stages:preparation_plan(preset)
    name = preset.name.strip()
    if not name or len(name) > 80 or any(ord(char) < 32 for char in name):
        raise PipelineError("预设名称须为 1 到 80 个可见字符。")
    stages = tuple(preset.stages)
    if not stages:
        raise PipelineError("请至少选择一个模块。")
    unknown = [stage for stage in stages if stage not in STAGES]
    if unknown:
        raise PipelineError("未知模块：" + "、".join(unknown))
    if len(set(stages)) != len(stages):
        raise PipelineError("预设中不能重复选择同一模块。")
    ordered = tuple(key for key in STAGES if key in stages)
    if legacy_v1:
        legacy_order = tuple(
            key for key in ("preprocess", "volcano", "acetyl") if key in stages
        )
        if stages != legacy_order:
            raise PipelineError("旧版预设中的模块顺序无效。")
        stages = ordered
    elif stages != ordered:
        raise PipelineError("模块必须按页面中的依赖顺序排列。")
    if "preprocess" in stages and not preset.analysis:
        raise PipelineError("蛋白组预处理需要分析参数。")
    if "volcano" in stages and not preset.plot:
        raise PipelineError("蛋白组火山图需要绘图参数。")
    acetyl_plot = preset.acetyl_plot or preset.plot
    if "acetyl_volcano" in stages and not acetyl_plot:
        raise PipelineError("乙酰化组火山图需要绘图参数。")
    if not isinstance(preset.david_settings, dict):
        raise PipelineError("DAVID 参数格式错误。")
    unknown_david = set(preset.david_settings) - set(DAVID_DEFAULTS)
    if unknown_david:
        raise PipelineError("DAVID 参数包含未知字段：" + "、".join(sorted(unknown_david)))
    david_settings = {**DAVID_DEFAULTS, **{
        str(key): str(value).strip() for key, value in preset.david_settings.items()
    }}
    if "david_enrichment" in stages:
        from app.david_analysis import validate_connection_mode
        validate_connection_mode(david_settings["connection_mode"])
        if david_settings["background_mode"] not in {"david", "source", "file"} or david_settings["loc_policy"] not in {"keep", "exclude"}:
            raise PipelineError("DAVID 背景或 LOC 策略无效。")
        if david_settings['analysis_mode'] not in {'preprocessed','custom'}:raise PipelineError('DAVID 分析模式无效。')
        if david_settings['analysis_mode']=='custom':
            import json as _json
            from app.david_custom import reusable_rules
            try:rules=_json.loads(david_settings['custom_rules'])
            except (ValueError,TypeError) as exc:raise PipelineError('自定义导入规则格式错误。') from exc
            if not isinstance(rules,dict):raise PipelineError('自定义导入规则须为对象。')
            david_settings['custom_rules']=_json.dumps(reusable_rules(rules,preserve_removed=True),ensure_ascii=False,sort_keys=True)
            david_settings['foreground_file']='';david_settings['background_file']='';david_settings['loc_policy']='keep'
            david_settings['background_import'] = ''
        if david_settings['analysis_mode']!='custom' and david_settings["background_mode"] == "file" and not david_settings["background_file"]:
            raise PipelineError("请选择自定义背景文件。")
        if not david_settings["background_import"]:
            david_settings.pop("background_import")
        elif david_settings["background_mode"] == "file":
            try:
                selection = json.loads(david_settings["background_import"])
            except ValueError as exc:
                raise PipelineError("DAVID 背景工作表与编号列设置无效。") from exc
            if not isinstance(selection, dict) or selection.keys() - {"sheet", "header_row", "has_header", "column", "column_header"}:
                raise PipelineError("DAVID 背景工作表与编号列设置无效。")
            david_settings["background_import"] = json.dumps(selection, ensure_ascii=False, sort_keys=True)
        if david_settings["id_type"] not in {"OFFICIAL_GENE_SYMBOL", "ENTREZ_GENE_ID", "REFSEQ_PROTEIN"}:
            raise PipelineError("DAVID 编号类型无效。")
        if david_settings["id_type"]=="OFFICIAL_GENE_SYMBOL" and not allow_removed_id:
            from app.david_inputs import REMOVED_SYMBOL_NOTICE
            raise PipelineError(REMOVED_SYMBOL_NOTICE)
        if david_settings["dataset"] not in {"protein", "acetyl"}:
            raise PipelineError("DAVID 数据类型须为蛋白组或乙酰化组。")
        if david_settings["direction"] not in {"up", "down", "both"}:
            raise PipelineError("DAVID 差异方向须为上下调一起、上调或下调。")
        if not david_settings["species"]:
            raise PipelineError("请选择本次 DAVID 分析物种。")
        try:
            ease_threshold = float(david_settings["ease_threshold"])
            min_count = int(david_settings["min_count"])
        except ValueError as exc:
            raise PipelineError("DAVID EASE 阈值和最小基因数须填写数字。") from exc
        if not 0 < ease_threshold <= 1 or not 1 <= min_count <= 100000:
            raise PipelineError("DAVID EASE 阈值须在 (0,1]，最小基因数须在 1–100000。")
    graph_specs = {spec.key: spec for spec in (*graph_catalog(),*generic_plot_catalog())}
    graph_settings: dict[str, dict[str, str]] = {}
    for graph_key, values in preset.graph_settings.items():
        if graph_key not in graph_specs or not isinstance(values, dict):
            raise PipelineError(f"图形参数对应的模块无效：{graph_key}")
        allowed = {parameter.key for parameter in graph_specs[graph_key].parameters}
        unknown_settings = set(values) - allowed
        if unknown_settings:
            raise PipelineError(
                f"{graph_specs[graph_key].label}存在未知参数：" +
                "、".join(sorted(unknown_settings)))
        graph_settings[graph_key] = {str(k): str(v) for k, v in values.items()}
        from app.matrix_input import is_matrix, options
        if is_matrix(graph_key) and 'matrix_import' in graph_settings[graph_key]:
            graph_settings[graph_key]['matrix_import']=json.dumps(options(graph_settings[graph_key]['matrix_import']),ensure_ascii=False,sort_keys=True)
    for graph_key in ("go_bubble","kegg_bubble"):
        if graph_key not in stages:continue
        values=graph_settings.setdefault(graph_key,{})
        values.setdefault("benjamini_threshold","1")
        try:threshold=float(values["benjamini_threshold"])
        except (ValueError,TypeError) as exc:raise PipelineError("GO/KEGG 本地绘图 Benjamini 最大值须是数字。") from exc
        if not 0<threshold<=1:raise PipelineError("GO/KEGG 本地绘图 Benjamini 最大值须在 (0,1]。")
    return WorkflowPreset(
        name=name,
        stages=stages,
        maxquant_settings=maxquant_settings(preset.maxquant_settings) if "maxquant_import" in stages and not preset.preparation_settings else {},
        preparation_settings=preparation_plan(preset).to_dict() if "maxquant_import" in stages else {},
        design_file=_portable_design(preset.design_file.strip()),
        analysis={str(k): str(v) for k, v in preset.analysis.items()},
        plot={str(k): str(v) for k, v in preset.plot.items()},
        acetyl_plot={str(k): str(v) for k, v in acetyl_plot.items()},
        graph_settings=graph_settings,
        david_settings=david_settings if "david_enrichment" in stages else {},
        migration_note=preset.migration_note,
        workflow_mode=preset.workflow_mode, source_layout=preset.source_layout,
        preparation_by_dataset={key: replace(normalized_plan(PreparationPlan.from_dict(value)), source_dir="", datasets=(key,)).to_dict() for key,value in preset.preparation_by_dataset.items() if key in {"protein","acetyl"}},
        design_rows=tuple({"column":str(r["column"]),"group":str(r["group"])} for r in preset.design_rows),
    )


def built_in_presets() -> tuple[WorkflowPreset, ...]:
    analysis = read_settings(CONFIG_DIR / "analysis-defaults.csv")
    plot = read_settings(CONFIG_DIR / "plot-starter.csv")
    acetyl_plot = {**plot, "title": "乙酰化组火山图"}
    definitions = (
        ("蛋白组预处理 + 火山图", ("preprocess", "volcano")),
        ("乙酰化组预处理", ("acetyl",)),
        ("蛋白组 + 乙酰化组预处理", ("preprocess", "acetyl")),
        ("两组预处理 + 分别绘制火山图",
         ("preprocess", "acetyl", "volcano", "acetyl_volcano")),
        ("两组预处理 + PCA 与质量控制",
         ("preprocess", "acetyl", "protein_pca", "protein_pearson",
          "protein_rsd", "protein_intensity_boxplot", "protein_sample_detection",
          "acetyl_pca", "acetyl_pearson", "acetyl_rsd", "acetyl_intensity_boxplot", "acetyl_sample_detection")),
        ("两组预处理 + 联合图",
         ("preprocess", "acetyl", "nine_quadrant", "gene_venn",
          "composition", "de_bar", "de_venn")),
        ("已有蛋白组结果绘制火山图", ("volcano",)),
        ("已有乙酰化组结果绘制火山图", ("acetyl_volcano",)),
    )
    return tuple(
        WorkflowPreset(
            name, stages, DEFAULT_DESIGN, analysis.copy(), plot.copy(),
            acetyl_plot.copy(),
        )
        for name, stages in definitions
    )


def decode_preset(raw):
    version = raw.get("schema_version")
    if version not in (1, 2, 3, 4, 5, 6, PRESET_SCHEMA_VERSION):
        raise ValueError("不支持的预设版本")
    migration_note = ""
    if "gene_annotation" in raw.get("stages", ()):
        raw = dict(raw)
        raw["stages"] = [stage for stage in raw["stages"] if stage != "gene_annotation"]
        david = dict(raw.get("david_settings", {}))
        previous = raw.get("annotation_settings", {})
        if "david_enrichment" in raw["stages"]:
            if not david.get("species"): david["species"] = previous.get("species", "")
            if not david.get("id_type") or david["id_type"] == "ENTREZ_GENE_ID":
                david["id_type"] = "REFSEQ_PROTEIN"
            raw["david_settings"] = david
        migration_note = "旧预设的LOC注释阶段已移除，请核对当前组合、数据来源和编号类型后再运行。"
    removed_id = raw.get("david_settings",{}).get("id_type")=="OFFICIAL_GENE_SYMBOL"
    if removed_id:
        from app.david_inputs import REMOVED_SYMBOL_NOTICE
        migration_note = (migration_note+" "+REMOVED_SYMBOL_NOTICE).strip()
    candidate = WorkflowPreset(
        name=raw["name"],
        stages=tuple(raw["stages"]),
        design_file=raw["design_file"],
        analysis=raw["analysis"],
        plot=raw["plot"],
        acetyl_plot=raw.get("acetyl_plot", {}),
        graph_settings=raw.get("graph_settings", {}),
        david_settings=raw.get("david_settings", {}),
        migration_note=migration_note,
        maxquant_settings=raw.get("maxquant_settings", {}),
        preparation_settings=raw.get("preparation_settings", {}),
        workflow_mode=raw.get("workflow_mode", "custom"),
        source_layout=raw.get("source_layout", "legacy"),
        preparation_by_dataset=raw.get("preparation_by_dataset", {}),
        design_rows=tuple(raw.get("design_rows", ())),
    )
    preset = (candidate if migration_note and not candidate.stages else
              _validate_preset(candidate, legacy_v1=version == 1, allow_removed_id=removed_id))
    return preset


def load_presets() -> list[WorkflowPreset]:
    if not PRESETS_DIR.is_dir():
        return []
    presets: list[WorkflowPreset] = []
    names = {preset.name.casefold() for preset in built_in_presets()}
    for path in sorted(PRESETS_DIR.glob("*.json")):
        if path.name.startswith("."): continue
        try:
            with path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
            preset = decode_preset(raw)
        except (
            OSError, ValueError, TypeError, AttributeError, KeyError, PipelineError
        ) as exc:
            raise PipelineError(f"读取预设失败：{path.name}：{exc}") from exc
        folded = preset.name.casefold()
        if folded in names:
            raise PipelineError(f"预设名称重复：{preset.name}")
        names.add(folded)
        presets.append(preset)
    return presets


def save_preset(preset: WorkflowPreset) -> Path:
    normalized = _validate_preset(preset)
    folded = normalized.name.casefold()
    if folded in {entry.name.casefold() for entry in built_in_presets()}:
        raise PipelineError("该名称属于内置预设，请另取名称。")
    if folded in {entry.name.casefold() for entry in load_presets()}:
        raise PipelineError("已有同名预设；请另取名称，原预设不会被覆盖。")
    PRESETS_DIR.mkdir(parents=True, exist_ok=True)
    # A random suffix prevents collisions without placing user text in a path.
    path = PRESETS_DIR / f"preset-{uuid4().hex}.json"
    from app.preset_management import _payload
    payload = _payload(normalized)
    with path.open("x", encoding="utf-8", newline="") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return path


def _new_batch_dir():
    from app.output_paths import record_run_dir
    return record_run_dir('批处理记录', root=RUNS_DIR)


def _write_tsv(path: Path, values: dict[str, str]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(values.items())


SUMMARY_FIELDS = (
    "index", "label", "status", "failed_stage", "error",
    "protein_file", "ace_file", "protein_centered_file", "preprocess_dir",
    "acetyl_dir", "site_dir", "external_file", "external_file_2",
    "enzyme_coverage_file", "enzyme_points_file",
    "enrichment_path", "maxquant_dir", "preparation_source",
    *(f"{stage}_run_dir" for stage in STAGES),
    "preprocess_summary_run_dir", "acetyl_summary_run_dir",
    "gene_set_name","foreground_file","background_file","gene_set_inputs",
    "protein_matrix_file","acetyl_matrix_file","matrix_inputs","matrix_files","graph_inputs",
    "protein_maxquant_dir", "acetyl_maxquant_dir", "protein_result_dir", "sample_map_file",
)


def _safe_message(value: object, david_email: str) -> str:
    message = str(value)
    if david_email:
        message = re.sub(re.escape(david_email), "[邮箱已隐藏]", message, flags=re.I)
    return re.sub(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b", "[邮箱已隐藏]", message)


def _summary_row(item: BatchItem, result: BatchItemResult) -> dict[str, str]:
    row = {
        **{key:getattr(item,key) for key in ("gene_set_name","foreground_file","background_file","gene_set_inputs","protein_matrix_file","acetyl_matrix_file","matrix_inputs","matrix_files","graph_inputs")},
        "index": str(result.index),
        "label": result.label,
        "status": result.status,
        "failed_stage": result.failed_stage,
        "error": result.error,
        "protein_file": item.protein_file,
        "ace_file": item.ace_file,
        "protein_centered_file": item.protein_centered_file,
        "preprocess_dir": item.preprocess_dir,
        "acetyl_dir": item.acetyl_dir,
        "site_dir": item.site_dir,
        "external_file": item.external_file,
        "external_file_2": item.external_file_2,
        "enzyme_coverage_file": item.enzyme_coverage_file,
        "enzyme_points_file": item.enzyme_points_file,
        "enrichment_path": item.enrichment_path,
        "maxquant_dir": item.maxquant_dir,
        "preparation_source": item.preparation_source or item.maxquant_dir,
        "protein_maxquant_dir":item.protein_maxquant_dir, "acetyl_maxquant_dir":item.acetyl_maxquant_dir,
        "protein_result_dir":item.protein_result_dir, "sample_map_file":item.sample_map_file,
    }
    for stage in (*STAGES, "preprocess_summary", "acetyl_summary"):
        stage_result = result.stage_results.get(stage)
        row[f"{stage}_run_dir"] = str(stage_result.run_dir) if stage_result else ""
    return row


from app.david_timing import timed_run, timing_target

@output_session
def run_batch(
    preset: WorkflowPreset,
    items: Iterable[BatchItem],
    cancel_event: threading.Event | None = None,
    progress: Callable[[BatchProgress], None] | None = None,
    david_email: str = "",
    resume_from: str | Path | None = None,
    replot_from: str | Path | None = None,
) -> BatchResult:
    """Run selected modules for each row, retaining every failure in a summary.

    A failed stage blocks only stages that consume its output.  Independent
    stages and later input rows still run.  Cancellation stops the whole batch.
    """
    preset = _validate_preset(preset)
    from app.workflow_config import active_row
    rows = tuple(BatchItem(**active_row(preset,item)) if isinstance(item,BatchItem) else item for item in items)
    if not rows:
        raise PipelineError("批量运行至少需要一行输入。")
    if not all(isinstance(row, BatchItem) for row in rows):
        raise PipelineError("批量输入行格式错误。")
    needs_design="preprocess" in preset.stages and ("maxquant_import" not in preset.stages or "protein" not in preparation_plan(preset).datasets)
    design = _design_path(preset.design_file) if needs_design and not preset.design_rows else None
    run_dir = _new_batch_dir()
    from app.resume_store import Checkpoint, batch_input_snapshot
    config = {"preset": asdict(preset), "items": [asdict(item) for item in rows]}
    snapshot = {} if replot_from else batch_input_snapshot(preset,rows,config,design,run_dir)
    checkpoint = Checkpoint(run_dir, "batch", config, snapshot, resume_from)
    if replot_from:
        _seed_replot(checkpoint, replot_from, preset, rows)
    created_at = datetime.now().isoformat(timespec="seconds")
    if needs_design and preset.design_rows:
        design=run_dir/"sample-design.csv"
        with design.open("x",encoding="utf-8-sig",newline="") as handle:
            writer=csv.DictWriter(handle,fieldnames=("column","group"));writer.writeheader();writer.writerows(preset.design_rows)
    elif design is not None:
        # A snapshot makes the batch repeatable if an external CSV later changes.
        design_snapshot = run_dir / "sample-design.csv"
        shutil.copyfile(design, design_snapshot)
        design = design_snapshot
    with (run_dir / "preset.json").open("x", encoding="utf-8") as handle:
        json.dump(
            {
                "schema_version": PRESET_SCHEMA_VERSION,
                **asdict(preset),
                "resolved_design_file": str(design) if design else "",
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
        handle.write("\n")

    results: list[BatchItemResult] = []
    log_lines: list[str] = [f"预设：{preset.name}", f"批次目录：{run_dir}"]
    summary_file = run_dir / "batch_results.csv"
    with summary_file.open("x", encoding="utf-8-sig", newline="") as summary:
        writer = csv.DictWriter(summary, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for index, item in enumerate(rows, start=1):
            label = item.label.strip() or f"第 {index} 行"
            from app.output_paths import comparison_scope
            with comparison_scope(label):
                completed: dict[str, RunResult] = {}
                status = "complete"
                failures: list[tuple[str, str]] = []
                blocked_inputs: set[str] = set()
                steps = []
                if cancel_event is not None and cancel_event.is_set():
                    status = "skipped"
                    failures.append(("", "批量运行已取消，此行未开始。"))
                else:
                    inputs = {key:str(value).strip() for key,value in asdict(item).items() if key!="label"}
                    context = _StageContext(
                        item, preset, design, inputs, completed, cancel_event,
                        david_email.strip(),
                    )
                    for stage in preset.stages:
                        if cancel_event is not None and cancel_event.is_set():
                            status = "cancelled"
                            failures.append((stage, "批量运行已取消。"))
                            break
                        spec = STAGES[stage]
                        # Resolve this graph's own bindings without mutating another
                        # graph or the shared upstream outputs.
                        from app.custom_inputs import effective, bindings
                        own_preset, own_inputs = effective(preset, inputs, stage)
                        context = _StageContext(item, own_preset, design, own_inputs, completed, cancel_event, david_email.strip())
                        if replot_from and stage=="maxquant_import":
                            reason="沿用原任务已完成的整理记录；本次仅补图，不读取原始 MaxQuant 文件。"
                            steps.append({"stage":stage,"status":"complete","reason":reason})
                            if progress is not None:progress(BatchProgress(index,len(rows),label,stage,"completed",reason))
                            continue
                        unavailable = blocked_inputs.intersection(
                            stage_required_inputs(spec, own_preset)
                        )
                        unavailable.difference_update(k for k,v in bindings(inputs).get(stage,{}).get('inputs',{}).items() if v)
                        if replot_from and f"{index}:{stage}" in checkpoint.data["steps"]:unavailable=set()
                        if unavailable:
                            reason = (
                                f"依赖的上游结果未生成（{', '.join(sorted(unavailable))}），"
                                f"跳过{spec.label}。"
                            )
                            log_lines.append(f"[{index}/{len(rows)}] {label}：{reason}")
                            if progress is not None:
                                progress(BatchProgress(index, len(rows), label, stage,
                                                       "skipped", reason))
                            blocked_inputs.update(stage_produced_inputs(spec,preset))
                            steps.append({"stage":stage,"status":"blocked","reason":reason})
                            from app.runtime_progress import emit
                            emit(f"第 {index} 行 {label} · {spec.label}：上游阻止", "app/presets.py")
                            continue
                        if progress is not None:
                            progress(BatchProgress(index, len(rows), label, stage,
                                                   "started", f"正在运行{spec.label}"))
                        try:
                            from app.runtime_progress import emit
                            emit(f"第 {index} 行 {label} · {spec.label}", "app/presets.py → "+stage)
                            if not replot_from:_validate_stage_inputs(context, spec)
                            step_key = f"{index}:{stage}"
                            context.resume_from = checkpoint.data.get("partial", {}).get(step_key)
                            stage_result = checkpoint.get(step_key)
                            if stage_result is None:
                                _validate_stage_inputs(context, spec)
                                if replot_from and stage in {"maxquant_import","preprocess","acetyl","david_enrichment","site_count"}:
                                    raise PipelineError("补图所需的已成功上游结果缺失；本次补图不会重新整理、计算或提交 DAVID。")
                                stage_result = spec.executor(context)
                                if stage_result.metrics.get("status","complete")=="complete": checkpoint.put(step_key, stage_result)
                                elif (stage_result.run_dir/"resume.json").is_file():checkpoint.partial(step_key,stage_result)
                            else:
                                log_lines.append(f"已校验并复用：{label} · {spec.label}")
                            produced = {
                                key: accessor(stage_result)
                                for key, accessor in stage_produced_inputs(spec,preset).items()
                            }
                        except Exception as exc:
                            partial = getattr(exc, "partial_result", None)
                            if partial is not None and (partial.run_dir / "resume.json").is_file():
                                checkpoint.partial(f"{index}:{stage}", partial)
                            message = _safe_message(exc, david_email)
                            failures.append((stage, message))
                            steps.append({"stage":stage,"status":"cancelled" if cancel_event is not None and cancel_event.is_set() else "failed","reason":message})
                            emit(f"第 {index} 行 {label} · {spec.label}：{message}", "app/presets.py → "+stage)
                            status = (
                                "cancelled" if cancel_event is not None
                                and cancel_event.is_set() else "failed"
                            )
                            blocked_inputs.update(stage_produced_inputs(spec,preset))
                            if isinstance(exc, PipelineError) and exc.log:
                                log_lines.append(_safe_message(exc.log, david_email))
                            if progress is not None:
                                progress(BatchProgress(index, len(rows), label, stage,
                                                       status, message))
                            if status == "cancelled":
                                break
                            continue
                        completed[stage] = stage_result
                        inputs.update(produced)
                        outcome = "empty" if stage_result.metrics.get("outcome")=="empty" else stage_result.metrics.get("status","complete")
                        steps.append({"stage":stage,"status":outcome,"reason":stage_result.metrics.get("reason",stage_result.metrics.get("summary","")),"run_dir":str(stage_result.run_dir)})
                        direction_file=stage_result.files.get("上下调状态与筛选条件")
                        if direction_file: steps.extend({**row,"stage":stage} for row in json.loads(Path(direction_file).read_text(encoding="utf-8")))
                        if stage=='david_enrichment' and stage_result.metrics.get('direction')=='both':
                            for direction in ('up','down'):
                                metrics=stage_result.metrics
                                steps.append(dict(stage=stage,direction=direction,status=metrics.get(direction+'_status','blocked'),reason=metrics.get(direction+'_error',''),ease_threshold=metrics.get('ease_threshold',''),min_count=metrics.get('min_count','')))
                        if outcome in ("partial","failed"):
                            failures.append((stage,stage_result.metrics.get("summary","模块部分完成")))
                            status="failed"
                        if stage in {"preprocess", "acetyl"} and not (
                            cancel_event is not None and cancel_event.is_set()
                        ):
                            # Keep the statistical checkpoint independent: a failed
                            # chart must neither lose it nor block its consumers.
                            summary_key = stage + "_summary"
                            try:
                                summary_result = checkpoint.get(f"{index}:{summary_key}")
                                if summary_result is None:
                                    dataset = "protein" if stage == "preprocess" else "acetyl"
                                    summary_result = render_preprocess_summary(
                                        stage_result, dataset,
                                        sample_qc=_automatic_sample_qc(preset, inputs, dataset, stage_result.run_dir),
                                        cancel_event=cancel_event,
                                    )
                                    checkpoint.put(f"{index}:{summary_key}", summary_result)
                                completed[summary_key] = summary_result
                                log_lines.append(f"[{index}/{len(rows)}] {label} · 预处理汇总图：{summary_result.run_dir}")
                            except Exception as exc:
                                message = "统计结果已保留；预处理汇总或样本质控图未完成：" + _safe_message(exc, david_email)
                                failures.append((summary_key, message))
                                steps.append({"stage":summary_key,"status":"failed","reason":message})
                                status = "failed"
                                log_lines.append(message)
                        log_lines.append(
                            f"[{index}/{len(rows)}] {label} · {spec.label}：{stage_result.run_dir}"
                        )
                        if progress is not None:
                            progress(BatchProgress(index, len(rows), label, stage,
                                                   "completed", str(stage_result.run_dir)))
                        if cancel_event is not None and cancel_event.is_set():
                            status = "cancelled"
                            failures.append((stage, "批量运行已取消，后续模块未执行。"))
                            break
                recorded={s["stage"] for s in steps}
                for pending in preset.stages:
                    if pending not in recorded:steps.append({"stage":pending,"status":"cancelled" if status in ("cancelled","skipped") else "blocked","reason":"尚未执行"})
                from app.david_timing import decision
                for step in steps:
                    if step['status'] in ('skipped','blocked','cancelled'):
                        decision(f"第 {index} 行 {step['stage']}", 'skipped' if step['status']=='cancelled' else step['status'])
                failed_stage = ",".join(stage for stage, _ in failures if stage)
                error = " | ".join(
                    f"{STAGES[stage].label if stage in STAGES else stage}: {message}" if stage else message
                    for stage, message in failures
                )
                if status=="failed" and completed: status="partial"
                result = BatchItemResult(index, label, status, completed, failed_stage, error, tuple(steps))
                results.append(result)
                writer.writerow(_summary_row(item, result))
                summary.flush()
                if error:
                    log_lines.append(f"[{index}/{len(rows)}] {label}：{error}")

    if any(row.status in ("cancelled", "skipped") for row in results):
        batch_status = "cancelled"
    else:
        successes = sum(row.status == "complete" for row in results)
        batch_status = (
            "complete" if successes == len(results)
            else "partial" if successes or any(row.status=="partial" for row in results) else "failed"
        )
    counts = {status: sum(row.status == status for row in results)
              for status in ("complete", "partial", "failed", "cancelled", "skipped")}
    manifest = {
        "status": batch_status,
        "stage": "batch",
        "preset_name": preset.name,
        "created_at": created_at,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "total_rows": str(len(results)),
        **{f"{key}_rows": str(value) for key, value in counts.items()},
        "summary_file": str(summary_file),
    }
    _write_tsv(run_dir / "run_info.tsv", manifest)
    log = "\n".join(log_lines) + "\n"
    with (run_dir / "batch.log").open("x", encoding="utf-8") as handle:
        handle.write(log)
    details = {"status":batch_status,"preset":asdict(preset),"rows":[{"index":r.index,"label":r.label,"status":r.status,"error":r.error,"steps":r.steps} for r in results]}
    (run_dir/"batch-details.json").write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding="utf-8")
    from app.batch_feedback import write_details_html
    write_details_html(details,run_dir/"运行详情.html")
    from app.runtime_progress import final_state
    final_state(batch_status,"；".join(f"第 {r.index} 行 {r.label}：{r.error}" for r in results if r.error))
    return BatchResult(run_dir, batch_status, tuple(results), summary_file, log)


def _seed_replot(checkpoint, source, preset, rows):
    from app.resume_store import read_checkpoint, restore_result
    old=read_checkpoint(source,"batch")
    old_preset=WorkflowPreset(**{**old["config"]["preset"],"stages":tuple(old["config"]["preset"]["stages"])})
    def calculation(p):
        values=asdict(_validate_preset(p))
        for key in ("name","plot","acetyl_plot","graph_settings","migration_note"):values.pop(key,None)
        # Compare effective sample rules, including recipes saved before schema 6.
        if "preprocess" in p.stages and ("maxquant_import" not in p.stages or "protein" not in preparation_plan(p).datasets):
            if not values.get("design_rows"):
                try:
                    with _design_path(p.design_file).open(encoding="utf-8-sig",newline="") as f:values["design_rows"]=list(csv.DictReader(f))
                except PipelineError:pass
        else:values.pop("design_rows",None)
        return json.loads(json.dumps(values))
    if calculation(old_preset)!=calculation(preset): raise PipelineError("只允许修改绘图参数后补图；分析模块、整理规则或统计参数已改变，请另开分析。")
    from app.workflow_config import active_row
    from app.custom_inputs import row_calculation, bindings
    if any(row_calculation(asdict(row))!=row_calculation(asdict(BatchItem(**active_row(preset,BatchItem(**active))))) for row,active in zip(rows,old["config"]["items"])) or len(rows)!=len(old["config"]["items"]):
        raise PipelineError("补图批次行与原任务不同；请先载入原任务配置。")
    for key,record in old["steps"].items():
        stage=key.partition(":")[2]
        if stage=="maxquant_import":continue
        graph_changed=(preset.graph_settings.get(stage,{})!=old_preset.graph_settings.get(stage,{}) or
                       bindings(asdict(rows[int(key.partition(':')[0])-1])).get(stage,{}).get('settings',{}) != bindings(old['config']['items'][int(key.partition(':')[0])-1]).get(stage,{}).get('settings',{}) or
                       (stage=="volcano" and preset.plot!=old_preset.plot) or
                       (stage=="acetyl_volcano" and preset.acetyl_plot!=old_preset.acetyl_plot))
        if stage in STAGES and graph_changed:continue
        restore_result(record)
        checkpoint.data["steps"][key]=record
    checkpoint.data["replot_from"]=str(source);checkpoint.save()
