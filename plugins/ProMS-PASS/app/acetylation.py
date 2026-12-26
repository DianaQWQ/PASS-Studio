"""Run the acetylation correction pipeline from the desktop application."""

from __future__ import annotations

from app.output_paths import output_session

from app.runtime_progress import emit, communicate_live

import ctypes
import csv
import hashlib
import os
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile

from app.proteomics import (
    BUNDLED_R_HOME,
    FROZEN,
    PROJECT_DIR,
    RUNS_DIR,
    PipelineError,
    RunResult,
    _require_file,
    _read_manifest,
    _verified_result,
    _run_cli,
    _write_settings,
    find_rscript,
)

ACETYL_FILES = {
    "乙酰化结果 Excel": "ace_pro_merged.xlsx",
    "乙酰化结果 CSV": "acetyl_results.csv",
}

ACETYL_PLOT_FILES = {
    "乙酰化火山图 PNG": "acetyl_volcano.png",
    "乙酰化火山图 PDF": "acetyl_volcano.pdf",
    "乙酰化火山图数据": "acetyl_volcano_data.csv",
}


def _new_run_dir():
    from app.output_paths import new_run_dir
    return new_run_dir('acetyl', dataset='', root=RUNS_DIR, defer_timing=True)


def _r_environment(executable: Path) -> dict[str, str]:
    from app.paper_style import r_environment
    child_env = r_environment(os.environ)
    for key in ("LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MONETARY", "LC_TIME"):
        if child_env.get(key) == "C.UTF-8":
            child_env.pop(key)
    if executable.resolve().is_relative_to(BUNDLED_R_HOME.resolve()):
        child_env["R_HOME"] = str(BUNDLED_R_HOME)
        child_env["R_LIBS_USER"] = str(PROJECT_DIR / ".Rlib")
    return child_env


def _start_process(command: list[str], executable: Path) -> subprocess.Popen[str]:
    options = dict(
        cwd=PROJECT_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_r_environment(executable),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if os.name == "nt" and FROZEN:
        # PyInstaller's DLL directory must not leak into the external R process.
        kernel32 = ctypes.windll.kernel32
        kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(command, **options)
        finally:
            kernel32.SetDllDirectoryW(str(PROJECT_DIR))
    return subprocess.Popen(command, **options)


def _r_error(log: str, return_code: int) -> str:
    useful = [line.strip() for line in log.splitlines() if line.strip()]
    error_positions = [
        index for index, line in enumerate(useful) if line.startswith("Error")
    ]
    if not error_positions:
        return useful[-1] if useful else f"R 进程退出码 {return_code}"
    position = error_positions[-1]
    following = useful[position + 1] if position + 1 < len(useful) else ""
    return (
        following
        if following and not following.startswith(("Calls:", "Execution halted"))
        else useful[position]
    )


def _finalize_preprocess_workbook(
    run_dir: Path, cancel_event: threading.Event | None, log: str,
) -> None:
    from app.acetyl_overview import format_acetyl_overview

    def check_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。", log)

    check_cancelled()
    pending = run_dir / "run_info.pending.tsv"
    workbook = run_dir / ACETYL_FILES["乙酰化结果 Excel"]
    try:
        info = _read_manifest(pending)
        if info.get("status") != "complete" or info.get("stage") != "acetyl":
            raise ValueError("R 计算未完成")
        with workbook.open("rb") as handle:
            if hashlib.file_digest(handle, "md5").hexdigest() != info.get("workbook_md5"):
                raise ValueError("乙酰化计算工作簿校验失败")
        with tempfile.TemporaryDirectory(prefix=".overview-", dir=run_dir) as work:
            staged_workbook = Path(work) / workbook.name
            format_acetyl_overview(workbook, staged_workbook)
            with staged_workbook.open("rb") as handle:
                info["workbook_md5"] = hashlib.file_digest(handle, "md5").hexdigest()
            staged_manifest = Path(work) / "run_info.tsv"
            with staged_manifest.open("x", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(("key", "value"))
                writer.writerows(info.items())
            check_cancelled()
            staged_workbook.replace(workbook)
            staged_manifest.replace(pending)
            pending.replace(run_dir / "run_info.tsv")
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        raise PipelineError(f"无法生成乙酰化统计总览：{exc}", log) from exc


@output_session
def run_acetyl_preprocess(
    ace_file: str,
    protein_file: str,
    rscript: Path | None = None,
    cancel_event: threading.Event | None = None,
    reuse_context: dict | None = None,
) -> RunResult:
    """Correct acetylation values against protein abundance in a new run."""
    ace_path = _require_file(ace_file, ".xlsx", "乙酰化组输入")
    protein_path = _require_file(protein_file, ".xlsx", "蛋白组中心化结果")
    if ace_path == protein_path:
        raise PipelineError("乙酰化组输入与蛋白组中心化结果必须是两个不同文件。")
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次分析已取消。")

    from app.input_import import prepared_record, prepare_correction_protein
    mapping = prepared_record(ace_path)
    bridge = None
    if mapping is not None:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        protein_path, bridge = prepare_correction_protein(str(protein_path), mapping, RUNS_DIR)
        protein_path = Path(protein_path)
    from app.preflight import check_acetyl, attach_quality
    report = check_acetyl(ace_path, protein_path, cancel_event)
    report.require()
    executable = Path(rscript or find_rscript()).expanduser()
    if not executable.is_file():
        raise PipelineError(f"Rscript 不存在：{executable}")
    script = PROJECT_DIR / "scripts" / "run_acetyl_preprocess.R"
    if not script.is_file():
        raise PipelineError(f"R 脚本不存在：{script}")

    run_dir = _new_run_dir()
    command = [
        str(executable), "--vanilla", str(script),
        str(ace_path), str(protein_path), str(run_dir), "--defer-manifest",
    ]
    from app.david_timing import span, close_phase
    with span("R子进程", "Rscript 执行", location="scripts/run_acetyl_preprocess.R") as timing:
        try:
            try:
                process = _start_process(command, executable)
            except OSError as exc:
                raise PipelineError(f"无法启动 Rscript：{exc}") from exc
            emit("R 进程运行中 · PID " + str(getattr(process, "pid", "")), "scripts/" + (script_name if "script_name" in locals() else script.name))
            with process:
                while True:
                    try:
                        log, _ = communicate_live(process, timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        if cancel_event is not None and cancel_event.is_set():
                            process.terminate()
                            try:
                                log, _ = communicate_live(process, timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                log, _ = communicate_live(process)
                            raise PipelineError(
                                "本次分析已取消；没有 complete 标记的输出不可使用。",
                                log or "",
                            )
                return_code = process.returncode
        finally:
            close_phase("failed" if locals().get("return_code", 0) else None)
        if return_code != 0: timing["status"] = "failed"

    log = log or ""
    if return_code != 0:
        raise PipelineError(_r_error(log, return_code), log)
    emit("正在排版乙酰化统计总览", "app/acetyl_overview.py")
    _finalize_preprocess_workbook(run_dir, cancel_event, log)
    result = _verified_result(
        run_dir, ACETYL_FILES, log, expected_stage="acetyl"
    )
    from app.input_import import attach_input_provenance
    from app.analysis_data import publish
    result=attach_quality(attach_input_provenance(result, str(ace_path), bridge), report, "acetyl")
    if reuse_context is not None:
        from app.protein_reuse import attach_reuse_context
        result=attach_reuse_context(result,reuse_context)
    return publish(result, "acetyl")


def load_acetyl_preprocess_result(path: str | Path) -> RunResult:
    """Load a completed acetyl preprocessing result without changing it."""
    result = _verified_result(
        path, ACETYL_FILES, require_runs=False, expected_stage="acetyl"
    )
    if result.metrics.get("module") != "acetylation":
        raise PipelineError("该目录不是已完成的乙酰化组预处理结果。")
    for label, key in (("乙酰化结果 Excel", "workbook_md5"),
                       ("乙酰化结果 CSV", "csv_md5")):
        expected = result.metrics.get(key, "").lower()
        if len(expected) != 32 or any(char not in "0123456789abcdef" for char in expected):
            raise PipelineError(f"乙酰化结果缺少有效的 {key} 校验值。")
        checksum = hashlib.md5()
        with result.files[label].open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                checksum.update(chunk)
        if checksum.hexdigest() != expected:
            raise PipelineError(f"乙酰化预处理结果已发生变化：{result.files[label]}")
    from app.analysis_data import validate
    return validate(result, "acetyl")


@output_session
def run_acetyl_volcano(
    acetyl_dir: str | Path,
    plot: dict[str, str],
    rscript: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Render the corrected acetyl result in a separate, reusable plot run."""
    from app.graph_custom_volcano import CUSTOM_KEYS, run_custom_volcano
    if Path(acetyl_dir).is_file():
        return run_custom_volcano(acetyl_dir, "acetyl", plot, cancel_event)
    plot = {key: value for key, value in plot.items() if key not in CUSTOM_KEYS}
    preprocess = load_acetyl_preprocess_result(acetyl_dir)
    if not plot:
        raise PipelineError("绘图参数为空。")
    # The module runner creates a unique runs/acetyl-volcano-* directory.
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        plot_file = Path(temp_name) / "plot.csv"
        _write_settings(plot_file, plot)
        return _run_cli(
            "run_acetyl_volcano.R",
            ["--acetyl-dir", str(preprocess.run_dir), "--plot", str(plot_file)],
            ACETYL_PLOT_FILES, rscript, cancel_event,
            expected_stage="acetyl_volcano",
        )
