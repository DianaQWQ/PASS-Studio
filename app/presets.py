"""Reusable analysis presets and sequential batch orchestration.

Each module still owns an independent run directory.  A batch directory only
records the chosen preset, the inputs, and links to those module results.
"""

from __future__ import annotations

import csv
import json
import shutil
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4

from app.acetylation import run_acetyl_preprocess, run_acetyl_volcano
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

PRESETS_DIR = APP_DIR / "presets"
DEFAULT_DESIGN = "bundled:sample-design.csv"
PRESET_SCHEMA_VERSION = 3


@dataclass(frozen=True)
class WorkflowPreset:
    name: str
    stages: tuple[str, ...]
    design_file: str
    analysis: dict[str, str]
    plot: dict[str, str]
    acetyl_plot: dict[str, str] = field(default_factory=dict)
    graph_settings: dict[str, dict[str, str]] = field(default_factory=dict)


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


def _run_preprocess_stage(context: _StageContext) -> RunResult:
    if context.design_file is None:
        raise PipelineError("预设缺少样本设计 CSV。")
    return run_preprocess(
        context.inputs["protein_file"],
        str(context.design_file),
        context.preset.analysis,
        cancel_event=context.cancel_event,
    )


def _run_volcano_stage(context: _StageContext) -> RunResult:
    return run_volcano(
        context.inputs["preprocess_dir"],
        {**context.preset.plot,
         **context.preset.graph_settings.get("volcano", {})},
        cancel_event=context.cancel_event,
    )


def _run_acetyl_stage(context: _StageContext) -> RunResult:
    return run_acetyl_preprocess(
        context.inputs["ace_file"], context.inputs["protein_centered_file"],
        cancel_event=context.cancel_event,
    )


def _run_acetyl_volcano_stage(context: _StageContext) -> RunResult:
    return run_acetyl_volcano(
        context.inputs["acetyl_dir"],
        {**context.preset.acetyl_plot,
         **context.preset.graph_settings.get("acetyl_volcano", {})},
        cancel_event=context.cancel_event,
    )


# Registration order controls execution order.  A future module only needs a
# StageSpec and executor; the batch loop below is independent of module code.
STAGES: dict[str, StageSpec] = {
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
    )
    return run_graph(key, source,
                     context.preset.graph_settings.get(key, {}),
                     cancel_event=context.cancel_event)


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
    }[source_kind]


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

INPUT_LABELS = {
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
}


def _validate_stage_inputs(context: _StageContext, spec: StageSpec) -> None:
    for name in spec.required_inputs:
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
    preset: WorkflowPreset, *, legacy_v1: bool = False,
) -> WorkflowPreset:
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
    graph_specs = {spec.key: spec for spec in graph_catalog()}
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
    return WorkflowPreset(
        name=name,
        stages=stages,
        design_file=_portable_design(preset.design_file.strip()),
        analysis={str(k): str(v) for k, v in preset.analysis.items()},
        plot={str(k): str(v) for k, v in preset.plot.items()},
        acetyl_plot={str(k): str(v) for k, v in acetyl_plot.items()},
        graph_settings=graph_settings,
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
          "protein_rsd", "acetyl_pca", "acetyl_pearson", "acetyl_rsd")),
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


def load_presets() -> list[WorkflowPreset]:
    if not PRESETS_DIR.is_dir():
        return []
    presets: list[WorkflowPreset] = []
    names = {preset.name.casefold() for preset in built_in_presets()}
    for path in sorted(PRESETS_DIR.glob("*.json")):
        try:
            with path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
            version = raw.get("schema_version")
            if version not in (1, 2, PRESET_SCHEMA_VERSION):
                raise ValueError("不支持的预设版本")
            preset = _validate_preset(WorkflowPreset(
                name=raw["name"],
                stages=tuple(raw["stages"]),
                design_file=raw["design_file"],
                analysis=raw["analysis"],
                plot=raw["plot"],
                acetyl_plot=raw.get("acetyl_plot", {}),
                graph_settings=raw.get("graph_settings", {}),
            ), legacy_v1=version == 1)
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
    payload = {"schema_version": PRESET_SCHEMA_VERSION, **asdict(normalized)}
    with path.open("x", encoding="utf-8", newline="") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return path


def _new_batch_dir() -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        path = RUNS_DIR / f"batch-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        try:
            path.mkdir()
        except FileExistsError:
            continue
        return path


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
    *(f"{stage}_run_dir" for stage in STAGES),
)


def _summary_row(item: BatchItem, result: BatchItemResult) -> dict[str, str]:
    row = {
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
    }
    for stage in STAGES:
        stage_result = result.stage_results.get(stage)
        row[f"{stage}_run_dir"] = str(stage_result.run_dir) if stage_result else ""
    return row


def run_batch(
    preset: WorkflowPreset,
    items: Iterable[BatchItem],
    cancel_event: threading.Event | None = None,
    progress: Callable[[BatchProgress], None] | None = None,
) -> BatchResult:
    """Run selected modules for each row, retaining every failure in a summary.

    A failed stage blocks only stages that consume its output.  Independent
    stages and later input rows still run.  Cancellation stops the whole batch.
    """
    preset = _validate_preset(preset)
    rows = tuple(items)
    if not rows:
        raise PipelineError("批量运行至少需要一行输入。")
    if not all(isinstance(row, BatchItem) for row in rows):
        raise PipelineError("批量输入行格式错误。")
    design = _design_path(preset.design_file) if "preprocess" in preset.stages else None
    run_dir = _new_batch_dir()
    created_at = datetime.now().isoformat(timespec="seconds")
    if design is not None:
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
            completed: dict[str, RunResult] = {}
            status = "complete"
            failures: list[tuple[str, str]] = []
            blocked_inputs: set[str] = set()
            if cancel_event is not None and cancel_event.is_set():
                status = "skipped"
                failures.append(("", "批量运行已取消，此行未开始。"))
            else:
                inputs = {
                    key: str(getattr(item, key)).strip()
                    for key in ("protein_file", "ace_file", "protein_centered_file",
                                "preprocess_dir", "acetyl_dir", "site_dir",
                                "external_file", "external_file_2",
                                "enzyme_coverage_file", "enzyme_points_file")
                }
                context = _StageContext(
                    item, preset, design, inputs, completed, cancel_event
                )
                for stage in preset.stages:
                    if cancel_event is not None and cancel_event.is_set():
                        status = "cancelled"
                        failures.append((stage, "批量运行已取消。"))
                        break
                    spec = STAGES[stage]
                    unavailable = blocked_inputs.intersection(spec.required_inputs)
                    if unavailable:
                        reason = (
                            f"依赖的上游结果未生成（{', '.join(sorted(unavailable))}），"
                            f"跳过{spec.label}。"
                        )
                        log_lines.append(f"[{index}/{len(rows)}] {label}：{reason}")
                        if progress is not None:
                            progress(BatchProgress(index, len(rows), label, stage,
                                                   "skipped", reason))
                        blocked_inputs.update(spec.produced_inputs)
                        continue
                    if progress is not None:
                        progress(BatchProgress(index, len(rows), label, stage,
                                               "started", f"正在运行{spec.label}"))
                    try:
                        _validate_stage_inputs(context, spec)
                        stage_result = spec.executor(context)
                        produced = {
                            key: accessor(stage_result)
                            for key, accessor in spec.produced_inputs.items()
                        }
                    except Exception as exc:
                        message = str(exc)
                        failures.append((stage, message))
                        status = (
                            "cancelled" if cancel_event is not None
                            and cancel_event.is_set() else "failed"
                        )
                        blocked_inputs.update(spec.produced_inputs)
                        if isinstance(exc, PipelineError) and exc.log:
                            log_lines.append(exc.log)
                        if progress is not None:
                            progress(BatchProgress(index, len(rows), label, stage,
                                                   status, message))
                        if status == "cancelled":
                            break
                        continue
                    completed[stage] = stage_result
                    inputs.update(produced)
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
            failed_stage = ",".join(stage for stage, _ in failures if stage)
            error = " | ".join(
                f"{STAGES[stage].label}: {message}" if stage else message
                for stage, message in failures
            )
            result = BatchItemResult(index, label, status, completed, failed_stage, error)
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
            else "partial" if successes else "failed"
        )
    counts = {status: sum(row.status == status for row in results)
              for status in ("complete", "failed", "cancelled", "skipped")}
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
    return BatchResult(run_dir, batch_status, tuple(results), summary_file, log)
