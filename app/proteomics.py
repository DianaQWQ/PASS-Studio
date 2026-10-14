"""Bridge from the desktop shell to the validated R proteomics pipeline."""

from __future__ import annotations

import csv
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_DIR = (
    Path(sys._MEIPASS).resolve() if FROZEN
    else Path(__file__).resolve().parents[1]
)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else PROJECT_DIR
CONFIG_DIR = PROJECT_DIR / "config"
RUNS_DIR = APP_DIR / "runs"
BUNDLED_R_HOME = PROJECT_DIR / "runtime" / "R"

OUTPUT_FILES = {
    "差异分析表": "pro_DE.xlsx",
    "中心化结果表": "pro_centered.xlsx",
    "火山图 PNG": "protein_volcano.png",
    "火山图 PDF": "protein_volcano.pdf",
    "火山图数据": "volcano_data.csv",
}


class PipelineError(RuntimeError):
    def __init__(self, message: str, log: str = "") -> None:
        super().__init__(message)
        self.log = log


@dataclass(frozen=True)
class RunResult:
    run_dir: Path
    metrics: dict[str, str]
    files: dict[str, Path]
    log: str


def read_settings(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["key", "value"]:
            raise PipelineError(f"配置文件必须有 key,value 两列：{path}")
        settings = {}
        for row in reader:
            key = row["key"].strip()
            if not key or key in settings:
                raise PipelineError(f"配置项为空或重复：{path}")
            settings[key] = row["value"].strip()
    return settings


def find_rscript() -> Path:
    env_path = os.environ.get("PROMS_PASS_RSCRIPT")
    candidates = [BUNDLED_R_HOME / "bin" / "x64" / "Rscript.exe"]
    if env_path:
        candidates.append(Path(env_path))
    found = shutil.which("Rscript")
    if found:
        candidates.append(Path(found))
    if os.name == "nt":
        roots = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "R",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "R",
        ]
        for root in roots:
            if root.is_dir():
                candidates.extend(
                    sorted(root.glob("R-*/bin/x64/Rscript.exe"), reverse=True)
                )
                candidates.extend(
                    sorted(root.glob("R-*/bin/Rscript.exe"), reverse=True)
                )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise PipelineError(
        "找不到 Rscript。请安装 R，或设置环境变量 PROMS_PASS_RSCRIPT 指向 Rscript.exe。"
    )


def _write_settings(path: Path, values: dict[str, str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows(values.items())


def _read_manifest(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames != ["key", "value"]:
            raise PipelineError(f"运行记录格式错误：{path}")
        return {row["key"]: row["value"] for row in reader}


def run_proteomics(
    input_file: str,
    design_file: str,
    analysis: dict[str, str],
    plot: dict[str, str],
    rscript: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Run the existing CLI once and return only a verified completed run."""
    source = Path(input_file).expanduser()
    design = Path(design_file).expanduser()
    if not source.is_file() or source.suffix.lower() != ".xlsx":
        raise PipelineError("请选择存在的 .xlsx 蛋白组输入文件。")
    if not design.is_file() or design.suffix.lower() != ".csv":
        raise PipelineError("请选择存在的 .csv 样本设计文件。")
    if not analysis or not plot:
        raise PipelineError("分析参数或绘图参数为空。")
    executable = rscript or find_rscript()
    if not Path(executable).is_file():
        raise PipelineError(f"Rscript 不存在：{executable}")

    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        temp_dir = Path(temp_name)
        analysis_file = temp_dir / "analysis.csv"
        plot_file = temp_dir / "plot.csv"
        _write_settings(analysis_file, analysis)
        _write_settings(plot_file, plot)
        command = [
            str(executable),
            "--vanilla",
            str(PROJECT_DIR / "scripts" / "run_proteomics.R"),
            "--input",
            str(source.resolve()),
            "--design",
            str(design.resolve()),
            "--analysis",
            str(analysis_file),
            "--plot",
            str(plot_file),
            "--runs-dir",
            str(RUNS_DIR),
        ]
        child_env = os.environ.copy()
        for key in ("LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MONETARY", "LC_TIME"):
            if child_env.get(key) == "C.UTF-8":
                child_env.pop(key)
        if Path(executable).resolve().is_relative_to(BUNDLED_R_HOME.resolve()):
            child_env["R_HOME"] = str(BUNDLED_R_HOME)
            child_env["R_LIBS_USER"] = str(PROJECT_DIR / ".Rlib")
        popen_options = dict(
            cwd=PROJECT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if os.name == "nt" and FROZEN:
            # PyInstaller changes the DLL search path; an external R must not
            # inherit the path to Python's bundled DLLs.
            kernel32 = ctypes.windll.kernel32
            kernel32.SetDllDirectoryW(None)
            try:
                process = subprocess.Popen(command, **popen_options)
            finally:
                kernel32.SetDllDirectoryW(str(PROJECT_DIR))
        else:
            process = subprocess.Popen(command, **popen_options)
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
                        raise PipelineError(
                            "本次分析已取消；没有 complete 标记的输出不可使用。",
                            log or "",
                        )
            return_code = process.returncode
    log = log or ""
    if return_code != 0:
        useful = [line.strip() for line in log.splitlines() if line.strip()]
        error_positions = [
            index for index, line in enumerate(useful) if line.startswith("Error")
        ]
        if error_positions:
            position = error_positions[-1]
            following = useful[position + 1] if position + 1 < len(useful) else ""
            last_error = (
                following
                if following and not following.startswith(("Calls:", "Execution halted"))
                else useful[position]
            )
        else:
            last_error = useful[-1] if useful else f"R 进程退出码 {return_code}"
        raise PipelineError(last_error, log)

    run_lines = [
        line.partition("Run completed: ")[2].strip()
        for line in log.splitlines()
        if line.startswith("Run completed: ")
    ]
    if len(run_lines) != 1:
        raise PipelineError("R 流程已结束，但没有报告唯一的结果目录。", log)
    run_dir = Path(run_lines[0]).resolve()
    expected_root = RUNS_DIR.resolve()
    try:
        inside_runs = os.path.commonpath((run_dir, expected_root)) == str(expected_root)
    except ValueError:
        inside_runs = False
    if not inside_runs or run_dir == expected_root:
        raise PipelineError("R 流程报告的结果目录不在本项目 runs/ 下。", log)

    manifest_path = run_dir / "run_info.tsv"
    if not manifest_path.is_file():
        raise PipelineError("结果目录缺少 run_info.tsv，运行可能未完整结束。", log)
    manifest = _read_manifest(manifest_path)
    if manifest.get("status") != "complete":
        raise PipelineError("运行记录未标记为 complete。", log)
    files = {label: run_dir / name for label, name in OUTPUT_FILES.items()}
    missing = [name for name, path in files.items() if not path.is_file()]
    if missing:
        raise PipelineError("结果文件缺失：" + "、".join(missing), log)
    return RunResult(run_dir=run_dir, metrics=manifest, files=files, log=log)
