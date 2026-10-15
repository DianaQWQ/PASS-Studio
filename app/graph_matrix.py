"""Independent PCA, Pearson, RSD, and heatmap plots from verified preprocess runs."""

from __future__ import annotations

import threading
from pathlib import Path

from app.acetylation import load_acetyl_preprocess_result
from app.proteomics import (
    PipelineError,
    RunResult,
    _run_cli,
    _write_settings,
    load_preprocess_result,
)

from tempfile import TemporaryDirectory

GRAPH_KINDS = ("pca", "pearson", "rsd", "heatmap_six", "heatmap_mean")
GRAPH_DATASETS = ("protein", "acetyl")
GRAPH_MATRIX_FILES = {
    "图像 PNG": "graph.png",
    "图像 PDF": "graph.pdf",
    "绘图数据 CSV": "plot_data.csv",
}


def run_matrix_graph(
    kind: str,
    source_dir: str | Path,
    dataset: str,
    settings: dict[str, str] | None = None,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Create one figure in a fresh run directory without modifying source files.

    ``kind`` is pca, pearson, rsd, heatmap_six or heatmap_mean.
    ``dataset`` is protein or acetyl. Optional settings are ``title``,
    ``top_n``, ``dpi``, ``width_in``, ``height_in`` and ``ellipse_level``.
    The R runner validates source checksums, snapshots settings and records
    source and output hashes in run_info.tsv.
    """
    if kind not in GRAPH_KINDS:
        raise PipelineError(f"不支持的矩阵图类型：{kind}")
    if dataset not in GRAPH_DATASETS:
        raise PipelineError(f"不支持的数据类型：{dataset}")
    if not source_dir:
        raise PipelineError("请选择已完成的数据预处理结果目录。")
    source = (
        load_preprocess_result(source_dir)
        if dataset == "protein"
        else load_acetyl_preprocess_result(source_dir)
    )
    settings = settings or {}
    if not isinstance(settings, dict):
        raise PipelineError("绘图设置必须是键值表。")
    allowed = {"title", "top_n", "dpi", "width_in", "height_in", "ellipse_level"}
    unknown = set(settings) - allowed
    if unknown:
        raise PipelineError("未知矩阵图设置：" + "、".join(sorted(unknown)))
    with TemporaryDirectory(prefix="proms-pass-matrix-") as temp_name:
        settings_file = Path(temp_name) / "settings.csv"
        _write_settings(settings_file, {key: str(value) for key, value in settings.items()})
        return _run_cli(
            "run_graph_matrix.R",
            ["--kind", kind, "--dataset", dataset,
             "--source-dir", str(source.run_dir),
             "--settings", str(settings_file)],
            GRAPH_MATRIX_FILES,
            rscript=None,
            cancel_event=cancel_event,
            expected_stage="graph_matrix",
        )