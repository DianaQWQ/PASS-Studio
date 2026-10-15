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


def verify_acetyl(ace_file: str, protein_file: str) -> None:
    """Exercise the frozen acetylation module with a pair of real workbooks."""
    from app.acetylation import run_acetyl_preprocess

    result = run_acetyl_preprocess(ace_file, protein_file)
    report = result.run_dir / "package_verification.txt"
    report.write_text(
        "status=complete\n"
        f"acetyl_dir={result.run_dir}\n"
        + "".join(f"{key}={value}\n" for key, value in result.metrics.items()),
        encoding="utf-8",
    )


def verify_batch(protein_file: str, ace_file: str) -> None:
    """Exercise both preprocessing branches and both volcano plots."""
    from app.presets import BatchItem, built_in_presets, run_batch

    stages = ("preprocess", "acetyl", "volcano", "acetyl_volcano")
    preset = next(
        (candidate for candidate in built_in_presets()
         if tuple(candidate.stages) == stages),
        None,
    )
    if preset is None:
        raise RuntimeError("Full four-stage preset is missing")
    result = run_batch(
        preset,
        [BatchItem(label="package-check", protein_file=protein_file,
                   ace_file=ace_file)],
    )
    if result.status != "complete":
        raise RuntimeError(
            f"Preset batch verification failed ({result.status}): "
            f"{result.summary_file}"
        )
    (result.run_dir / "package_verification.txt").write_text(
        "status=complete\n"
        f"batch_dir={result.run_dir}\n"
        f"summary_file={result.summary_file}\n",
        encoding="utf-8",
    )


def verify_graphs(protein_dir: str, acetyl_dir: str, ace_file: str,
                  external_a: str, external_b: str, coverage_csv: str,
                  enzyme_points: str) -> None:
    """Exercise every registered graph in the frozen package with real inputs."""
    from uuid import uuid4

    from app.graphs import GraphSource, catalog, run_graph
    from app.proteomics import RUNS_DIR

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    report_dir = RUNS_DIR / f"package-graphs-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    report_dir.mkdir()
    report = report_dir / "verification.tsv"
    site_dir = ""
    with report.open("x", encoding="utf-8") as handle:
        handle.write("module\tstatus\trun_dir\n")
        for spec in catalog():
            source = GraphSource(
                protein_dir=protein_dir,
                acetyl_dir=acetyl_dir,
                site_dir=site_dir,
                external_file=(
                    ace_file if spec.key == "site_count" else
                    coverage_csv if spec.key == "enzyme_coverage" else
                    enzyme_points if spec.key.startswith("enzyme_scatter_") else
                    external_a
                ),
                external_file_2=external_b,
            )
            try:
                result = run_graph(spec.key, source)
            except Exception:
                handle.write(f"{spec.key}\tfailed\t\n")
                handle.flush()
                raise
            handle.write(f"{spec.key}\tcomplete\t{result.run_dir}\n")
            handle.flush()
            if spec.key == "site_count":
                site_dir = str(result.run_dir)


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--verify-package":
            if len(sys.argv) != 3:
                raise ValueError("--verify-package requires one .xlsx input path")
            verify_package(sys.argv[2])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-acetyl":
            if len(sys.argv) != 4:
                raise ValueError("--verify-acetyl requires ACE and protein .xlsx paths")
            verify_acetyl(sys.argv[2], sys.argv[3])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-batch":
            if len(sys.argv) != 4:
                raise ValueError("--verify-batch requires protein and ACE .xlsx paths")
            verify_batch(sys.argv[2], sys.argv[3])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-graphs":
            if len(sys.argv) != 9:
                raise ValueError("--verify-graphs requires protein and acetyl directories, "
                                 "ACE Excel, two Venn Excel files, enzyme CSV and points Excel")
            verify_graphs(*sys.argv[2:9])
        else:
            from app.main import main

            main()
    except Exception as exc:
        report_startup_error(
            exc,
            show_dialog=not any(
                flag in sys.argv for flag in
                ("--verify-package", "--verify-acetyl", "--verify-batch",
                 "--verify-graphs")
            ),
        )
        raise SystemExit(1) from exc
