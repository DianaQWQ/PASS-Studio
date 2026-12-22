"""Two external identification workbooks to a dynamic Venn diagram."""

from __future__ import annotations

from app.output_paths import output_session

import tempfile
import threading
from pathlib import Path

from app.proteomics import (
    RunResult, _require_file, _run_cli, _write_settings,
)

DEFAULTS = {
    "sheet_a": "Protein_quant",
    "sheet_b": "Site_quant Normalized",
    "header_row_a": "1",
    "header_row_b": "2",
    "column_a": "Protein accession",
    "column_b": "Protein accession",
    "label_a": "Proteomics",
    "label_b": "Acetylomics",
    "title": "Identified protein overlap",
    "width_in": "6", "height_in": "4.5",
    "dpi": "300",
}

FILES = {
    "Venn PNG": "external_venn.png",
    "Venn PDF": "external_venn.pdf",
    "集合明细 CSV": "venn_membership.csv",
    "计数汇总 CSV": "venn_counts.csv",
}


@output_session
def run_external_venn(input_a: str | Path, input_b: str | Path,
                      settings: dict[str, str] | None = None,
                      cancel_event: threading.Event | None = None) -> RunResult:
    a = _require_file(input_a, ".xlsx", "第一份鉴定表")
    b = _require_file(input_b, ".xlsx", "第二份鉴定表")
    values = {**DEFAULTS, **(settings or {})}
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        setting_path = Path(temp_name) / "venn_settings.csv"
        _write_settings(setting_path, values)
        return _run_cli(
            "run_graph_external_venn.R",
            ["--input-a", str(a), "--input-b", str(b),
             "--settings", str(setting_path)],
            FILES, None, cancel_event, expected_stage="external_venn",
        )
