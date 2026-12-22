"""Run the shared GO/KEGG R renderer inside a new enrichment result directory."""
from __future__ import annotations

import csv
import hashlib
import math
import subprocess
import threading
from pathlib import Path

from app.acetylation import _r_error, _start_process
from app.proteomics import PROJECT_DIR, PipelineError, find_rscript


def plot_settings(kind: str, settings: dict[str, str]) -> dict[str, str]:
    values = {
        "title": settings.get("title", "GO Enrichment" if kind == "go" else "KEGG Enrichment"),
        "width_in": settings.get("width_in", "10.4" if kind == "go" else "8"),
        "height_in": settings.get("height_in", "8" if kind == "go" else "5"),
        "dpi": settings.get("dpi", "300"),
        "font_size": settings.get("font_size", "12"),
    }
    for key, low, high in (("width_in", 3, 30), ("height_in", 2, 30),
                           ("dpi", 72, 1200), ("font_size", 4, 36)):
        try:
            number = float(values[key])
        except (TypeError, ValueError) as exc:
            raise PipelineError(f"GO/KEGG 参数 {key} 必须是数字。") from exc
        if not math.isfinite(number) or not low <= number <= high or (
            key == "dpi" and not number.is_integer()
        ):
            raise PipelineError(f"GO/KEGG 参数 {key} 超出允许范围。")
    return {key: str(value) for key, value in values.items()}


def _cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("GO/KEGG R 绘图已取消。")


def render_enrichment_r(
    kind: str, data_file: Path, output_prefix: Path,
    settings: dict[str, str], cancel_event: threading.Event | None = None,
) -> tuple[dict[str, str], str]:
    """Render selected rows with R only, retaining logs and verifying outputs."""
    if kind not in {"go", "kegg"}:
        raise PipelineError("富集图类型必须为 GO 或 KEGG。")
    values = plot_settings(kind, settings)
    _cancelled(cancel_event)
    executable = find_rscript()
    script = PROJECT_DIR / "scripts" / "run_graph_enrichment.R"
    core = PROJECT_DIR / "R" / "graph_enrichment.R"
    for path in (data_file, script, core):
        if not path.is_file():
            raise PipelineError(f"R 富集绘图缺少文件：{path}")
    outputs = [output_prefix.with_suffix("." + suffix) for suffix in ("png", "pdf", "svg")]
    if any(path.exists() for path in outputs):
        raise PipelineError("R 富集图输出已存在，请创建新的结果目录。")
    settings_file = output_prefix.parent / "r-plot-settings.csv"
    with settings_file.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows(values.items())
    tracked = [data_file, settings_file, script, core]
    hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in tracked}
    command = [str(executable), "--vanilla", str(script), "--kind", kind,
               "--data", str(data_file), "--settings", str(settings_file),
               "--output-prefix", str(output_prefix)]
    from app.david_timing import span
    with span("R子进程", "GO/KEGG R绘制", location="scripts/run_graph_enrichment.R") as timing:
        try:
            process = _start_process(command, executable)
        except OSError as exc:
            raise PipelineError(f"无法启动 GO/KEGG R 绘图：{exc}") from exc
        with process:
            while True:
                try:
                    log, _ = process.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    if cancel_event is not None and cancel_event.is_set():
                        process.terminate()
                        try:
                            log, _ = process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            log, _ = process.communicate()
                        raise PipelineError("GO/KEGG R 绘图已取消。", log or "")
        if process.returncode != 0: timing["status"] = "failed"
    log = log or ""
    if process.returncode != 0:
        raise PipelineError("GO/KEGG R 绘图失败：" + _r_error(log, process.returncode), log)
    _cancelled(cancel_event)
    for path, expected in hashes.items():
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise PipelineError(f"R 绘图期间输入或脚本发生变化：{path}", log)
    if any(not path.is_file() or not path.stat().st_size for path in outputs):
        raise PipelineError("R 绘图结束，但 PNG/PDF/SVG 输出不完整。", log)
    details = {
        "plot_engine": "R/ggplot2", "font_size": values["font_size"],
        "renderer_code_sha256": hashes[core], "renderer_cli_sha256": hashes[script],
        "plot_data_sha256": hashes[data_file], "plot_settings_sha256": hashes[settings_file],
    }
    for label, key in (("R version: ", "r_version"), ("ggplot2 version: ", "ggplot2_version")):
        details[key] = next((line[len(label):].strip() for line in log.splitlines()
                             if line.startswith(label)), "")
    return details, log
