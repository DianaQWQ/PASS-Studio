"""Independent site-count preprocessing and its volcano plot."""

from __future__ import annotations

from app.output_paths import output_session

import hashlib
import tempfile
import threading
from pathlib import Path

from app.proteomics import (
    PipelineError, RunResult, _require_file, _run_cli, _verified_result,
    _write_settings,
)

SITE_COUNT_FILES = {"位点数量统计 CSV": "site_counts.csv"}
SITE_VOLCANO_FILES = {
    "位点数火山图 PNG": "site_volcano.png",
    "位点数火山图 PDF": "site_volcano.pdf",
    "位点数绘图数据": "site_volcano_data.csv",
}

SITE_PLOT_DEFAULTS = {
    "title": "Protein Site Count Volcano Map",
    "fc_threshold": "1.5",
    "p_threshold": "0.05",
    "label_top_each": "5",
    "width_in": "8",
    "height_in": "6",
    "dpi": "300",
}


@output_session
def run_site_count(input_file: str | Path,
                   cancel_event: threading.Event | None = None) -> RunResult:
    source = _require_file(input_file, ".xlsx", "乙酰化位点输入")
    return _run_cli(
        "run_graph_site.R", ["--mode", "count", "--input", str(source)],
        SITE_COUNT_FILES, None, cancel_event, expected_stage="site_count",
    )


def load_site_count_result(path: str | Path) -> RunResult:
    result = _verified_result(path, SITE_COUNT_FILES, require_runs=False,
                              expected_stage="site_count")
    if result.metrics.get("module") != "graph_site":
        raise PipelineError("该目录不是乙酰化位点数量统计结果。")
    expected = result.metrics.get("site_counts_md5", "").lower()
    if len(expected) != 32 or any(ch not in "0123456789abcdef" for ch in expected):
        raise PipelineError("位点数量统计缺少有效的校验值。")
    digest = hashlib.md5()
    with result.files["位点数量统计 CSV"].open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise PipelineError("位点数量统计数据已发生变化。")
    return result


@output_session
def run_site_volcano(site_dir: str | Path, settings: dict[str, str],
                     cancel_event: threading.Event | None = None) -> RunResult:
    source = load_site_count_result(site_dir)
    values = {**SITE_PLOT_DEFAULTS, **settings}
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        setting_path = Path(temp_name) / "site_plot.csv"
        _write_settings(setting_path, values)
        return _run_cli(
            "run_graph_site.R",
            ["--mode", "volcano", "--source-dir", str(source.run_dir),
             "--settings", str(setting_path)],
            SITE_VOLCANO_FILES, None, cancel_event,
            expected_stage="site_volcano",
        )
