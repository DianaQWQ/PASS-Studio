"""Entry point for the packaged Windows executable."""

from __future__ import annotations

import ctypes
import sys
import traceback
from datetime import datetime
from pathlib import Path


def report_startup_error(error: Exception, show_dialog: bool = True) -> None:
    details = traceback.format_exc()
    log_path = None
    try:
        folder = Path(sys.executable).resolve().parent / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        log_path = folder / f"startup-{datetime.now():%Y%m%d-%H%M%S}.txt"
        log_path.write_text(details, encoding="utf-8")
    except OSError:
        pass
    message = f"ProMS PASS 无法启动：{error}"
    if log_path is not None:
        message += f"\n\n诊断日志：{log_path}"
    if sys.platform == "win32" and show_dialog:
        ctypes.windll.user32.MessageBoxW(None, message, "ProMS PASS 启动失败", 0x10)
    else:
        print(message, file=sys.stderr)


def verify_package(input_file: str) -> None:
    """Exercise both frozen modules for release verification."""
    from app.proteomics import (
        CONFIG_DIR,
        read_settings,
        run_preprocess,
        run_volcano,
    )

    prepared = run_preprocess(
        input_file=input_file,
        design_file=str(CONFIG_DIR / "sample-design.csv"),
        analysis=read_settings(CONFIG_DIR / "analysis-defaults.csv"),
    )
    figure = run_volcano(
        preprocess_dir=prepared.run_dir,
        plot=read_settings(CONFIG_DIR / "plot-starter.csv"),
    )
    report = figure.run_dir / "package_verification.txt"
    report.write_text(
        "status=complete\n"
        f"preprocess_dir={prepared.run_dir}\n"
        f"volcano_dir={figure.run_dir}\n"
        + "".join(f"{key}={value}\n" for key, value in figure.metrics.items()),
        encoding="utf-8",
    )


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--verify-package":
            if len(sys.argv) != 3:
                raise ValueError("--verify-package requires one .xlsx input path")
            verify_package(sys.argv[2])
        else:
            from app.main import main

            main()
    except Exception as exc:
        report_startup_error(exc, show_dialog="--verify-package" not in sys.argv)
        raise SystemExit(1) from exc
