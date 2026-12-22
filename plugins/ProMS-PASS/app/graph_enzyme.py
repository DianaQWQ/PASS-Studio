"""Enzyme family coverage and annotated scatter figures."""

from __future__ import annotations

from app.output_paths import output_session

import tempfile
import threading
from pathlib import Path

from app.proteomics import RunResult, _require_file, _run_cli, _write_settings

FILES = {
    "酶图 PNG": "enzyme_graph.png",
    "酶图 PDF": "enzyme_graph.pdf",
    "绘图数据 CSV": "plot_data.csv",
}


@output_session
def run_enzyme_graph(kind: str, input_file: str | Path,
                     settings: dict[str, str],
                     cancel_event: threading.Event | None = None) -> RunResult:
    if kind not in {"coverage", "scatter_protein", "scatter_acetyl"}:
        raise ValueError(f"Unknown enzyme graph: {kind}")
    source = _require_file(input_file, ".csv" if kind == "coverage" else ".xlsx",
                           "酶图输入")
    defaults = {
        "title": {
            "coverage": "Acetylation enzyme family coverage",
            "scatter_protein": "Protein expression changes in acetylation enzymes",
            "scatter_acetyl": "Acetylation changes in acetylation enzymes",
        }[kind],
        "up_fc": "1.5", "down_fc": "0.667", "p_threshold": "0.05",
        "width_in": "9", "height_in": "6", "dpi": "300",
    }
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        setting_path = Path(temp_name) / "enzyme_settings.csv"
        _write_settings(setting_path, {**defaults, **settings})
        return _run_cli(
            "run_graph_enzyme.R",
            ["--kind", kind, "--input", str(source),
             "--settings", str(setting_path)],
            FILES, None, cancel_event, expected_stage="enzyme_graph",
        )
