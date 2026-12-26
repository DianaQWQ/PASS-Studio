"""Dataset adapters and reusable chart types, independent of desktop widgets.

Legacy graphs remain callable through ``app.graphs``. New data types must
explicitly declare their capabilities and supply their own runner when they do
not use a legacy GraphSource field; they never inherit an acetylation runner.
"""

from __future__ import annotations

from app.output_paths import output_session

import csv
import json
import re
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType

from app.graphs import GraphParameter, GraphSource, GraphSpec, catalog, run_graph
from app.matrix_input import SAMPLE_QC_KINDS
from app.proteomics import RUNS_DIR, PipelineError, RunResult


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    label: str
    source_field: str
    supported_charts: tuple[str, ...]
    description: str = ""


@dataclass(frozen=True)
class ChartSpec:
    key: str
    label: str
    description: str
    parameters: tuple[GraphParameter, ...] = ()


DatasetRunner = Callable[..., RunResult]


@dataclass(frozen=True)
class DatasetAdapter:
    """Explicit legacy mappings and/or a runner for one dataset.

``runner(chart_key, source_dir, settings, cancel_event=event)`` receives all
declared default parameters merged with the caller's settings. ``capabilities``
maps chart keys to ChartSpec objects or parameter tuples. A new chart type must
provide a ChartSpec; existing chart types may use a parameter tuple.
    """

    spec: DatasetSpec
    graph_keys: Mapping[str, str] = field(default_factory=dict)
    runner: DatasetRunner | None = None
    capabilities: Mapping[str, ChartSpec | tuple[GraphParameter, ...]] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class GraphBatchItem:
    chart_key: str
    status: str
    result: RunResult | None = None
    error: str = ""


@dataclass(frozen=True)
class GraphBatchResult:
    run_dir: Path
    status: str
    items: tuple[GraphBatchItem, ...]
    summary_file: Path
    log: str


_ADAPTERS: dict[str, DatasetAdapter] = {}
_CHART_REGISTRY: dict[str, ChartSpec] = {}
_REGISTRY_LOCK = threading.RLock()
_COMMON_CHART_KEYS = ("volcano", "pca", "pearson", "rsd", *SAMPLE_QC_KINDS, "heatmap_six", "heatmap_mean")
_SINGLE_DATASET_LEGACY_KEYS = frozenset(
    "volcano" if dataset == "protein" and chart == "volcano"
    else f"{dataset}_{chart}"
    for dataset in ("protein", "acetyl") for chart in _COMMON_CHART_KEYS
)


def _validate_key(key: str, description: str) -> None:
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key):
        raise PipelineError(f"{description}必须以小写字母开头，仅含字母、数字和下划线。")


def register_chart_type(chart: ChartSpec) -> None:
    """Register a reusable chart without assigning it to every dataset."""
    _validate_key(chart.key, "图形标识")
    _validate_parameters(chart.parameters)
    with _REGISTRY_LOCK:
        if chart.key in _CHART_REGISTRY:
            raise PipelineError(f"图形类型已注册：{chart.key}")
        _CHART_REGISTRY[chart.key] = replace(chart, parameters=tuple(chart.parameters))


def _validate_parameters(parameters: Sequence[GraphParameter]) -> None:
    if any(not isinstance(parameter, GraphParameter) for parameter in parameters):
        raise PipelineError("图形参数必须使用 GraphParameter。")
    keys = [parameter.key for parameter in parameters]
    if len(keys) != len(set(keys)):
        raise PipelineError("图形参数标识重复。")


def register_dataset_adapter(
    adapter: DatasetAdapter | DatasetSpec,
    graph_keys: Mapping[str, str] | None = None,
    *,
    runner: DatasetRunner | None = None,
    capabilities: Mapping[str, ChartSpec | tuple[GraphParameter, ...]] | None = None,
) -> None:
    """Register an adapter once, rejecting incomplete or misleading mappings.

For an independent ubiquitination implementation, pass its DatasetSpec, an
explicit runner, and its own capability parameter definitions. It may expose
only a subset of the reusable chart types.
    """
    if isinstance(adapter, DatasetSpec):
        adapter = DatasetAdapter(adapter, graph_keys or {}, runner, capabilities or {})
    elif graph_keys is not None or runner is not None or capabilities is not None:
        raise PipelineError("传入 DatasetAdapter 时，请在适配器对象中声明运行器和能力。")
    if not isinstance(adapter, DatasetAdapter):
        raise PipelineError("数据适配器必须使用 DatasetSpec 或 DatasetAdapter。")
    spec = adapter.spec
    _validate_key(spec.key, "数据集标识")
    _validate_key(spec.source_field, "数据源字段")
    chart_keys = tuple(spec.supported_charts)
    if not chart_keys or len(set(chart_keys)) != len(chart_keys):
        raise PipelineError("数据集必须声明至少一种图形，且图形标识不能重复。")
    for key in chart_keys:
        _validate_key(key, "图形标识")
    if set(adapter.graph_keys) - set(chart_keys) or set(adapter.capabilities) - set(chart_keys):
        raise PipelineError("适配器能力或旧模块映射超出 supported_charts。")
    if adapter.runner is not None and not callable(adapter.runner):
        raise PipelineError("数据集运行器必须可调用。")
    legacy = {item.key: item for item in catalog()}
    normalized: dict[str, ChartSpec] = {}
    additions: dict[str, ChartSpec] = {}
    with _REGISTRY_LOCK:
        if spec.key in _ADAPTERS:
            raise PipelineError(f"数据集已注册：{spec.key}")
        for key in chart_keys:
            legacy_key = adapter.graph_keys.get(key)
            if legacy_key is not None:
                old = legacy.get(legacy_key)
                if old is None:
                    raise PipelineError(f"未知旧图形模块：{legacy_key}")
                if spec.source_field not in GraphSource.__dataclass_fields__:
                    raise PipelineError(f"旧图形模块不支持数据源字段：{spec.source_field}")
                # A third dataset must use a real adapter, never an alias that
                # labels protein/acetyl processing as another omics type.
                if old.source_kind != spec.key or spec.source_field != f"{old.source_kind}_dir":
                    raise PipelineError(f"数据集 {spec.key} 不能使用 {old.source_kind} 的旧运行器。")
            if legacy_key is None and adapter.runner is None:
                raise PipelineError(f"数据集 {spec.key} 的图形 {key} 缺少运行器。")
            capability = adapter.capabilities.get(key)
            if isinstance(capability, ChartSpec):
                if capability.key != key:
                    raise PipelineError(f"图形能力标识不一致：{key}")
                metadata = _CHART_REGISTRY.get(key, capability)
                if key not in _CHART_REGISTRY:
                    additions[key] = replace(capability, parameters=())
                parameters = tuple(capability.parameters)
            else:
                metadata = _CHART_REGISTRY.get(key)
                if metadata is None:
                    raise PipelineError(f"未知图形类型：{key}；请提供 ChartSpec。")
                if capability is not None:
                    parameters = tuple(capability)
                elif legacy_key is not None:
                    parameters = legacy[legacy_key].parameters
                else:
                    raise PipelineError(f"独立运行器必须明确声明图形能力：{key}")
            _validate_parameters(parameters)
            normalized[key] = replace(metadata, parameters=parameters)
        _CHART_REGISTRY.update(additions)
        _ADAPTERS[spec.key] = DatasetAdapter(
            replace(spec, supported_charts=chart_keys),
            MappingProxyType(dict(adapter.graph_keys)), adapter.runner,
            MappingProxyType(normalized),
        )


def dataset_catalog() -> tuple[DatasetSpec, ...]:
    with _REGISTRY_LOCK:
        return tuple(adapter.spec for adapter in _ADAPTERS.values())


def _dataset(dataset_key: str) -> DatasetAdapter:
    with _REGISTRY_LOCK:
        adapter = _ADAPTERS.get(dataset_key)
    if adapter is None:
        raise PipelineError(f"未知数据集：{dataset_key}")
    return adapter


def _capability(dataset_key: str, chart_key: str) -> tuple[DatasetAdapter, ChartSpec]:
    adapter = _dataset(dataset_key)
    chart = adapter.capabilities.get(chart_key)
    if chart is None:
        raise PipelineError(f"数据集 {adapter.spec.label} 不支持图形：{chart_key}")
    return adapter, chart


def chart_catalog(dataset_key: str) -> tuple[ChartSpec, ...]:
    adapter = _dataset(dataset_key)
    return tuple(adapter.capabilities[key] for key in adapter.spec.supported_charts)


def chart_parameters(dataset_key: str, chart_key: str) -> tuple[GraphParameter, ...]:
    return _capability(dataset_key, chart_key)[1].parameters


def resolve_graph_key(dataset_key: str, chart_key: str) -> str:
    adapter, _ = _capability(dataset_key, chart_key)
    legacy_key = adapter.graph_keys.get(chart_key)
    if legacy_key is None:
        raise PipelineError(f"数据集 {dataset_key} 的图形 {chart_key} 使用独立运行器，没有旧模块标识。")
    return legacy_key


def dataset_from_legacy_graph(key: str) -> tuple[str, str] | None:
    with _REGISTRY_LOCK:
        for adapter in _ADAPTERS.values():
            for chart_key, legacy_key in adapter.graph_keys.items():
                if key == legacy_key:
                    return adapter.spec.key, chart_key
    return None


def special_chart_catalog() -> tuple[GraphSpec, ...]:
    return tuple(spec for spec in catalog() if spec.key not in _SINGLE_DATASET_LEGACY_KEYS)


def _settings(dataset_key: str, chart_key: str,
              settings: Mapping[str, str] | None) -> dict[str, str]:
    values = {parameter.key: parameter.default
              for parameter in chart_parameters(dataset_key, chart_key)}
    if settings is not None:
        if not isinstance(settings, Mapping) or any(not isinstance(key, str) for key in settings):
            raise PipelineError("绘图参数必须是以参数标识为键的字典。")
        unexpected = set(settings) - set(values)
        if unexpected:
            raise PipelineError("未知绘图参数：" + "、".join(sorted(unexpected)))
        values.update({key: str(value) for key, value in settings.items()})
    try:
        return {parameter.key: parameter.validate(values[parameter.key])
                for parameter in chart_parameters(dataset_key, chart_key)}
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc


def run_dataset_graph(dataset_key: str, chart_key: str, source_dir: str | Path,
                      settings: Mapping[str, str] | None = None,
                      cancel_event: threading.Event | None = None) -> RunResult:
    adapter, _ = _capability(dataset_key, chart_key)
    values = _settings(dataset_key, chart_key, settings)
    _validate_source_directory(source_dir)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次绘图已取消。")
    if adapter.runner is not None:
        return adapter.runner(chart_key, source_dir, values, cancel_event=cancel_event)
    source = GraphSource(**{adapter.spec.source_field: str(source_dir)})
    return run_graph(resolve_graph_key(dataset_key, chart_key), source, values, cancel_event)


def _validate_source_directory(source_dir: str | Path) -> None:
    if not isinstance(source_dir, (str, Path)) or not str(source_dir).strip():
        raise PipelineError("请选择本次绘图使用的数据目录。")


def _result_record(item: GraphBatchItem) -> dict:
    return {
        "chart_key": item.chart_key, "status": item.status, "error": item.error,
        "result": None if item.result is None else {
            "run_dir": str(item.result.run_dir), "metrics": item.result.metrics,
            "files": {label: str(path) for label, path in item.result.files.items()},
        },
    }


@output_session
def run_dataset_graphs(
    dataset_key: str,
    chart_keys: Sequence[str],
    source_dir: str | Path,
    chart_settings: Mapping[str, Mapping[str, str]] | None = None,
    cancel_event: threading.Event | None = None,
    progress: Callable[[int, int, GraphBatchItem], None] | None = None,
    chart_sources: Mapping[str, str] | None = None,
) -> GraphBatchResult:
    """Run charts independently; errors continue, cancellation stops the queue.

All batch records live in a newly allocated runs/plot-batch-* directory. Each
renderer keeps its existing independent result directory. Progress is called
after each attempted chart as ``progress(done, total, item)``.
    """
    _dataset(dataset_key)
    keys = tuple(chart_keys)
    if not keys or len(set(keys)) != len(keys):
        raise PipelineError("请至少选择一种图形，且不能重复选择。")
    for key in keys:
        _capability(dataset_key, key)
    sources = {key: (chart_sources or {}).get(key, source_dir) for key in keys}
    for value in sources.values():
        _validate_source_directory(value)
    sources={key:str(value) for key,value in sources.items()}
    if chart_settings is not None:
        if not isinstance(chart_settings, Mapping) or any(
            not isinstance(key, str) for key in chart_settings
        ):
            raise PipelineError("批次绘图参数必须以图形标识为键，值为参数字典。")
        for key, settings in chart_settings.items():
            if not isinstance(settings, Mapping) or any(
                not isinstance(parameter_key, str) for parameter_key in settings
            ):
                raise PipelineError(f"图形 {key} 的绘图参数必须是以参数标识为键的字典。")
    requested_settings = dict(chart_settings or {})
    if set(requested_settings) - set(keys):
        raise PipelineError("批次包含未选择图形的参数。")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    from app.output_paths import record_run_dir
    run_dir = record_run_dir('批量绘图记录', root=RUNS_DIR)
    parameter_record = {}
    for key in keys:
        try:
            parameter_record[key] = {"source_dir": sources[key], "settings": _settings(dataset_key, key, requested_settings.get(key))}
        except Exception as exc:
            parameter_record[key] = {"settings": dict(requested_settings.get(key) or {}), "error": str(exc)}
    context = {
        "schema_version": 1, "dataset_key": dataset_key,
        "source_dir": str(Path(sources[keys[0]]).expanduser().resolve()),
        "chart_keys": list(keys), "charts": parameter_record,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (run_dir / "plot_parameters.json").write_text(
        json.dumps(context, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    items: list[GraphBatchItem] = []
    logs: list[str] = []
    for chart_key in keys:
        if cancel_event is not None and cancel_event.is_set():
            item = GraphBatchItem(chart_key, "cancelled", error="本次绘图已取消。")
        else:
            try:
                result = run_dataset_graph(dataset_key, chart_key, sources[chart_key],
                                           requested_settings.get(chart_key), cancel_event)
                state = 'empty' if result.metrics.get('outcome')=='empty' else result.metrics.get('status', 'complete')
                item = GraphBatchItem(chart_key, state if state in {'empty','partial','failed','cancelled'} else 'complete', result)
            except Exception as exc:
                status = "cancelled" if cancel_event is not None and cancel_event.is_set() else "failed"
                item = GraphBatchItem(chart_key, status, error=str(exc))
                if getattr(exc, "log", ""):
                    logs.append(f"[{chart_key}]\n{exc.log}")
        items.append(item)
        logs.append(f"[{chart_key}] {item.status}" + (f": {item.error}" if item.error else ""))
        if item.result is not None and item.result.log:
            logs.append(item.result.log)
        if progress is not None:
            try:
                progress(len(items), len(keys), item)
            except Exception as exc:
                logs.append(f"进度回调失败：{exc}")
        if item.status == "cancelled":
            break
    statuses = {item.status for item in items}
    status = ("cancelled" if "cancelled" in statuses or
              (cancel_event is not None and cancel_event.is_set()) else
              "partial" if 'partial' in statuses or ('failed' in statuses and statuses & {'complete','empty'}) else
              "failed" if "failed" in statuses else "complete")
    log = "\n".join(logs)
    summary_file = run_dir / "batch_summary.json"
    summary_file.write_text(json.dumps({
        **context, "status": status, "items": [_result_record(item) for item in items],
        "unstarted_chart_keys": list(keys[len(items):]),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    with (run_dir / "batch_index.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("dataset_key", "chart_key", "status", "run_dir", "error"))
        writer.writerows((dataset_key, item.chart_key, item.status,
                          str(item.result.run_dir) if item.result else "", item.error)
                         for item in items)
    with (run_dir / "run_info.tsv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows((("stage", "plot_batch"), ("status", status),
                          ("dataset_key", dataset_key), ("requested_count", str(len(keys))),
                          ("attempted_count", str(len(items)))))
    (run_dir / "batch.log").write_text(log, encoding="utf-8")
    return GraphBatchResult(run_dir, status, tuple(items), summary_file, log)


def _register_defaults() -> None:
    legacy = {spec.key: spec for spec in catalog()}
    for key in _COMMON_CHART_KEYS:
        old = legacy["volcano" if key == "volcano" else f"protein_{key}"]
        description = ("读取前处理结果目录或自定义FC/P数据表，独立绘制火山图。"
                       if key == "volcano" else old.description)
        register_chart_type(ChartSpec(key, old.label.split(" · ", 1)[-1], description))
    for dataset_key, label in (("protein", "蛋白组"), ("acetyl", "乙酰化组")):
        graph_keys = {
            key: "volcano" if dataset_key == "protein" and key == "volcano"
            else f"{dataset_key}_{key}" for key in _COMMON_CHART_KEYS
        }
        register_dataset_adapter(DatasetSpec(
            dataset_key, label, f"{dataset_key}_dir", _COMMON_CHART_KEYS,
            f"{label}本软件分析结果或独立自定义矩阵；沿用两组各3重复，可独立选择通用图形。",
        ), graph_keys)


_register_defaults()
