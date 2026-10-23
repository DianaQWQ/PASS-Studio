"""One-run bridge for joint proteomics/acetylomics figure modules."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.acetylation import (
    _r_error,
    _start_process,
    load_acetyl_preprocess_result,
)
from app.proteomics import (
    PROJECT_DIR,
    RUNS_DIR,
    PipelineError,
    RunResult,
    _verified_result,
    _write_settings,
    find_rscript,
    load_preprocess_result,
)

JOINT_KINDS = frozenset(
    {"nine_quadrant", "gene_venn", "composition", "de_bar", "de_venn"}
)
JOINT_FILES = {
    "图形 PNG": "graph.png",
    "图形 PDF": "graph.pdf",
    "绘图数据 CSV": "plot_data.csv",
    "汇总 CSV": "summary.csv",
    "参数快照 CSV": "settings.csv",
    "运行日志": "graph.log",
}
DEFAULT_SETTINGS = {
    "up_fc": "1.5",
    "down_fc": "0.667",
    "p_threshold": "0.05",
    "label_count": "3",
}
OPTIONAL_SETTINGS = {"title", "width_in", "height_in", "dpi", "font_size"}


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _settings(values: dict[str, str]) -> dict[str, str]:
    if not isinstance(values, dict):
        raise PipelineError("跨组图形参数必须是 key,value 字典。")
    unknown = set(values) - set(DEFAULT_SETTINGS) - OPTIONAL_SETTINGS
    if unknown:
        raise PipelineError("未知的跨组图形参数：" + "、".join(sorted(unknown)))
    selected = DEFAULT_SETTINGS | {key: str(value).strip() for key, value in values.items()}
    try:
        up = float(selected["up_fc"])
        down = float(selected["down_fc"])
        p_value = float(selected["p_threshold"])
        labels = float(selected["label_count"])
    except ValueError as exc:
        raise PipelineError("FC、P 值和标签数量必须是数字。") from exc
    if not (up > 1 and 0 < down < 1 and 0 < p_value < 1):
        raise PipelineError(
            "参数范围：up_fc > 1、0 < down_fc < 1、0 < p_threshold < 1。"
        )
    if labels != int(labels) or not 0 <= labels <= 10:
        raise PipelineError("label_count 必须是 0 到 10 的整数。")
    for key in ("width_in", "height_in"):
        if key in values:
            try:
                dimension = float(values[key])
            except ValueError as exc:
                raise PipelineError(f"{key} 必须是数字。") from exc
            if not 2 <= dimension <= 30:
                raise PipelineError(f"{key} 必须在 2 到 30 英寸之间。")
    if "dpi" in values:
        try:
            dpi = float(values["dpi"])
        except ValueError as exc:
            raise PipelineError("dpi 必须是数字。") from exc
        if dpi != int(dpi) or not 72 <= dpi <= 1200:
            raise PipelineError("dpi 必须是 72 到 1200 的整数。")
    if "font_size" in values:
        try:
            font_size = float(values["font_size"])
        except ValueError as exc:
            raise PipelineError("font_size 必须是数字。") from exc
        if not 6 <= font_size <= 36:
            raise PipelineError("font_size 必须在 6 到 36 pt 之间。")
    selected.update({key: str(value).strip() for key, value in values.items()
                     if key in OPTIONAL_SETTINGS})
    return selected


def _new_run_dir(kind: str) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        name = f"graph-{kind}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        candidate = RUNS_DIR / name
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate


def _verify_inputs(protein_dir: str | Path, acetyl_dir: str | Path) -> tuple[RunResult, RunResult]:
    protein = load_preprocess_result(protein_dir)
    acetyl = load_acetyl_preprocess_result(acetyl_dir)
    for key, label in (
        ("pro_DE_md5", "差异分析表"),
        ("pro_centered_md5", "中心化结果表"),
    ):
        expected = protein.metrics.get(key, "").lower()
        if len(expected) != 32 or expected != _md5(protein.files[label]):
            raise PipelineError(
                f"蛋白组预处理结果缺少有效校验值或已变化：{protein.files[label]}"
            )
    current_centered = _md5(protein.files["中心化结果表"])
    compatible = acetyl.metrics.get("protein_md5", "").lower() == current_centered
    links = acetyl.run_dir / "source-links.csv"
    if not compatible and links.is_file():
        from app.proteomics import read_settings
        bridge = read_settings(links)
        compatible = (bridge.get("original_protein_md5") == current_centered and
                      bridge.get("compat_protein_md5") == acetyl.metrics.get("protein_md5"))
    if not compatible:
        raise PipelineError(
            "乙酰化组结果没有使用这份蛋白组中心化结果矫正；请选同一批数据。"
        )
    return protein, acetyl


def run_joint_graph(
    kind: str,
    protein_dir: str | Path,
    acetyl_dir: str | Path,
    settings: dict[str, str],
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Render one graph in a new run directory from matching preprocess results.

    kind: nine_quadrant, gene_venn, composition, de_bar, or de_venn.
    Protein duplicate genes use the largest sum of six raw LFQ intensities
    within the analysis-ready All sheet, with the first row winning ties.
    """
    if kind not in JOINT_KINDS:
        raise PipelineError("不支持的跨组图形类型：" + str(kind))
    selected = _settings(settings)
    protein, acetyl = _verify_inputs(protein_dir, acetyl_dir)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次绘图已取消。")

    executable = find_rscript()
    script = PROJECT_DIR / "scripts" / "run_graph_joint.R"
    if not script.is_file():
        raise PipelineError(f"R 绘图脚本不存在：{script}")
    run_dir = _new_run_dir(kind)
    with tempfile.TemporaryDirectory(prefix="proms-pass-graph-") as temp_name:
        settings_file = Path(temp_name) / "settings.csv"
        _write_settings(settings_file, selected)
        command = [
            str(executable), "--vanilla", str(script), kind,
            str(protein.run_dir), str(acetyl.run_dir),
            str(settings_file), str(run_dir),
        ]
        try:
            process = _start_process(command, executable)
        except OSError as exc:
            raise PipelineError(f"无法启动 Rscript：{exc}") from exc
        with process:
            while True:
                try:
                    log, _ = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if cancel_event is not None and cancel_event.is_set():
                        process.terminate()
                        try:
                            log, _ = process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            log, _ = process.communicate()
                        (run_dir / "graph.log").write_text(
                            log or "", encoding="utf-8"
                        )
                        raise PipelineError(
                            "本次绘图已取消；没有 complete 标记的输出不可使用。",
                            log or "",
                        )
            return_code = process.returncode
    log = log or ""
    (run_dir / "graph.log").write_text(log, encoding="utf-8")
    if return_code != 0:
        raise PipelineError(_r_error(log, return_code), log)
    result = _verified_result(
        run_dir, JOINT_FILES, log, expected_stage="graph_joint"
    )
    if result.metrics.get("kind") != kind:
        raise PipelineError("结果图形类型与请求不一致。", log)
    for key, label in (
        ("png_md5", "图形 PNG"),
        ("pdf_md5", "图形 PDF"),
        ("data_md5", "绘图数据 CSV"),
        ("summary_md5", "汇总 CSV"),
        ("settings_copy_md5", "参数快照 CSV"),
    ):
        expected = result.metrics.get(key, "").lower()
        if len(expected) != 32 or expected != _md5(result.files[label]):
            raise PipelineError(f"图形结果校验失败：{result.files[label]}", log)
    return result
