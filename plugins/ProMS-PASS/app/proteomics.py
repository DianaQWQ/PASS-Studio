"""Bridge from the desktop shell to the validated R proteomics pipeline."""

from __future__ import annotations

from app.output_paths import output_session

from app.runtime_progress import emit, communicate_live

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
from app.output_paths import RuntimeRunRoot
RUNS_DIR = RuntimeRunRoot(APP_DIR / "runs")
BUNDLED_R_HOME = PROJECT_DIR / "runtime" / "R"

OUTPUT_FILES = {
    "差异分析表": "pro_DE.xlsx",
    "中心化结果表": "pro_centered.xlsx",
    "火山图 PNG": "protein_volcano.png",
    "火山图 PDF": "protein_volcano.pdf",
    "火山图数据": "volcano_data.csv",
}

PREPROCESS_FILES = {
    "差异分析表": "pro_DE.xlsx",
    "中心化结果表": "pro_centered.xlsx",
}

PLOT_FILES = {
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
    candidates = []
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(BUNDLED_R_HOME / "bin" / "x64" / "Rscript.exe")
    pass_r_env = (os.environ.get("PASS_R_EXE") or "").strip()
    if pass_r_env:
        p = Path(pass_r_env).expanduser()
        if p.is_dir():
            for rel in ("bin/x64/Rscript.exe", "bin/Rscript.exe", "Rscript.exe"):
                if (p / rel).is_file():
                    p = p / rel
                    break
        candidates.append(p)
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
        from app.path_relocation import relocate_values
        return relocate_values({row["key"]: row["value"] for row in reader})


def _require_file(path: str | Path, extension: str, description: str) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_file() or candidate.suffix.lower() != extension:
        raise PipelineError(f"请选择存在的 {extension} {description}文件。")
    return candidate.resolve()


def _inside_runs(path: str | Path) -> Path:
    run_dir = Path(path).expanduser().resolve()
    root = RUNS_DIR.resolve()
    if run_dir == root or not run_dir.is_relative_to(root):
        raise PipelineError("结果目录不在本次任务的输出位置内。")
    return run_dir


def _verified_result(
    path: str | Path,
    expected_files: dict[str, str],
    log: str = "",
    *,
    require_runs: bool = True,
    expected_stage: str | None = None,
) -> RunResult:
    from app.result_sources import resolve_result_dir
    run_dir = (_inside_runs(path) if require_runs else
               resolve_result_dir(path, (expected_stage,) if expected_stage else ()))
    if not run_dir.is_dir():
        raise PipelineError(f"结果目录不存在：{run_dir}", log)
    manifest_path = run_dir / "run_info.tsv"
    if not manifest_path.is_file():
        raise PipelineError("结果目录缺少 run_info.tsv，运行可能未完整结束。", log)
    manifest = _read_manifest(manifest_path)
    if manifest.get("status") != "complete":
        raise PipelineError("运行记录未标记为 complete。", log)
    if expected_stage is not None and manifest.get("stage") != expected_stage:
        raise PipelineError(f"该目录不是已完成的 {expected_stage} 阶段结果。", log)
    files = {label: run_dir / name for label, name in expected_files.items()}
    missing = [name for name, output in files.items() if not output.is_file()]
    if missing:
        raise PipelineError("结果文件缺失：" + "、".join(missing), log)
    return RunResult(run_dir=run_dir, metrics=manifest, files=files, log=log)


@output_session
def run_preprocess(
    input_file: str,
    design_file: str,
    analysis: dict[str, str],
    rscript: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Produce independently reusable proteomics tables and volcano input."""
    source = _require_file(input_file, ".xlsx", "蛋白组输入")
    design = _require_file(design_file, ".csv", "样本设计")
    if not analysis:
        raise PipelineError("分析参数为空。")
    from app.preflight import check_protein, attach_quality
    report = check_protein(source, design, analysis, cancel_event)
    report.require()
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        analysis_file = Path(temp_name) / "analysis.csv"
        _write_settings(analysis_file, analysis)
        result = _run_cli(
            "run_preprocess.R",
            ["--input", str(source), "--design", str(design),
             "--analysis", str(analysis_file)],
            PREPROCESS_FILES, rscript, cancel_event,
            expected_stage="preprocess",
        )
    from app.input_import import attach_input_provenance
    from app.analysis_data import publish
    result = attach_quality(attach_input_provenance(result, str(source)), report, "preprocess")
    from app.protein_reuse import sample_contract
    import json
    contract = sample_contract(source, "protein", design, analysis)
    target = result.run_dir / "sample-contract.json"
    with target.open("x", encoding="utf-8") as handle:
        json.dump(contract, handle, ensure_ascii=False, indent=2)
    return publish(RunResult(result.run_dir, result.metrics, {**result.files, "样本与比较方向":target}, result.log), "protein")


def load_preprocess_result(path: str | Path) -> RunResult:
    """Load a completed preprocessing result, including from another installation."""
    from app.analysis_data import validate
    return validate(_verified_result(
        path, PREPROCESS_FILES, require_runs=False, expected_stage="preprocess"
    ), "protein")


@output_session
def run_volcano(
    preprocess_dir: str | Path,
    plot: dict[str, str],
    rscript: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Create a volcano figure from a completed preprocessing result."""
    from app.graph_custom_volcano import CUSTOM_KEYS, run_custom_volcano
    if Path(preprocess_dir).is_file():
        return run_custom_volcano(preprocess_dir, "protein", plot, cancel_event)
    plot = {key: value for key, value in plot.items() if key not in CUSTOM_KEYS}
    preprocess = load_preprocess_result(preprocess_dir)
    if not plot:
        raise PipelineError("绘图参数为空。")
    with tempfile.TemporaryDirectory(prefix="proms-pass-") as temp_name:
        plot_file = Path(temp_name) / "plot.csv"
        _write_settings(plot_file, plot)
        return _run_cli(
            "run_volcano.R",
            ["--preprocess-dir", str(preprocess.run_dir), "--plot", str(plot_file)],
            PLOT_FILES, rscript, cancel_event,
            expected_stage="volcano",
        )


def _run_cli(
    script_name: str,
    options: list[str],
    expected_files: dict[str, str],
    rscript: Path | None,
    cancel_event: threading.Event | None,
    expected_stage: str | None = None,
    dataset: str = '',
) -> RunResult:
    executable = Path(rscript or find_rscript()).expanduser()
    if not executable.is_file():
        raise PipelineError(f"Rscript 不存在：{executable}")
    script = PROJECT_DIR / "scripts" / script_name
    if not script.is_file():
        raise PipelineError(f"R 脚本不存在：{script}")
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次分析已取消。")
    command = [str(executable), "--vanilla", str(script), *options,
               "--runs-dir", str(RUNS_DIR)]
    from app.paper_style import r_environment
    child_env = r_environment(os.environ)
    if os.name == 'nt':
        from app.portable_runtime import r_temp_dir
        r_temp=str(r_temp_dir())
        child_env.update(TMPDIR=r_temp,TEMP=r_temp,TMP=r_temp)
        child_env.pop('R_TempDir',None)
    from app.output_paths import cli_run_dir
    child_env['PROMS_PASS_RUN_DIR']=str(cli_run_dir(script_name,options,expected_stage,dataset))
    for key in ("LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MONETARY", "LC_TIME"):
        if child_env.get(key) == "C.UTF-8":
            child_env.pop(key)
    if executable.resolve().is_relative_to(BUNDLED_R_HOME.resolve()):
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
    from app.david_timing import span, close_phase
    with span("R子进程", "Rscript 执行", location="scripts/" + script_name) as timing:
        try:
            if os.name == "nt" and FROZEN:
                # PyInstaller's DLL directory must not leak into the external R process.
                kernel32 = ctypes.windll.kernel32
                kernel32.SetDllDirectoryW(None)
                try:
                    process = subprocess.Popen(command, **popen_options)
                finally:
                    kernel32.SetDllDirectoryW(str(PROJECT_DIR))
            else:
                process = subprocess.Popen(command, **popen_options)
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
    return _verified_result(
        run_lines[0], expected_files, log, expected_stage=expected_stage
    )


@output_session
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
        from app.paper_style import r_environment
        child_env = r_environment(os.environ)
        from app.output_paths import new_run_dir
        child_env["PROMS_PASS_RUN_DIR"]=str(new_run_dir("proteomics",root=RUNS_DIR,defer_timing=True))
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
        from app.david_timing import span, close_phase
        with span("R子进程", "Rscript 执行", location="scripts/run_proteomics.R") as timing:
            try:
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
                emit("R 进程运行中 · PID " + str(getattr(process, "pid", "")), "scripts/run_proteomics.R")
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
        raise PipelineError("R 流程报告的结果目录不在本次任务的输出位置内。", log)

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
