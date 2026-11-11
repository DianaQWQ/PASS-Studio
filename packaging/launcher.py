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
        from app.portable_runtime import data_dir
        folder = data_dir() / "logs"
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


def verify_workflow(request_file: str) -> None:
    """Exercise packaged workflow runners with an explicit local test manifest."""
    import json
    from dataclasses import asdict
    from app.presets import WorkflowPreset, BatchItem, run_batch
    from app.output_paths import scoped_run_root
    request=json.loads(Path(request_file).read_text(encoding="utf-8-sig"))
    if request.get("schema_version")!=1:raise ValueError("Unsupported workflow verification manifest")
    values=dict(request["preset"]);values.pop("schema_version",None)
    values["stages"]=tuple(values["stages"])
    preset=WorkflowPreset(**values)
    email='';fixture=request.get('local_david_fixture','')
    from app import david_analysis
    original_client=david_analysis.DavidSOAPClient
    if 'david_enrichment' in preset.stages and not request.get('replot_from'):
        if fixture:
            import re
            if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/',fixture):raise ValueError('Offline fixture must be a loopback endpoint')
            david_analysis.DavidSOAPClient=lambda **kwargs:original_client(endpoint=fixture,connection_mode='direct')
            email='verification@example.invalid'
        elif request.get('online_public_demo'):
            from app.david_custom import batch_inputs,preview_inputs
            from app.david_email_settings import load_email
            if preset.david_settings.get('analysis_mode')!='custom' or preset.david_settings.get('id_type')!='ENTREZ_GENE_ID' or preset.david_settings.get('species')!='Homo sapiens':raise ValueError('Online verification only accepts the documented public human GeneID demo')
            for row in request['items']:
                value=preview_inputs(batch_inputs(preset.david_settings,row),'ENTREZ_GENE_ID','Homo sapiens')
                if not set(value['foreground']['identifiers'])<={'2919','6347','6348','6364'} or value['background'] is not None:raise ValueError('Online verification does not upload experimental or background lists')
            email=load_email()
            if not email:raise ValueError('No local DAVID authentication email available')
        else:raise ValueError('Verification does not submit experimental lists to DAVID; use saved results or an explicit local fixture/public demo')
    output=Path(request["output"]).resolve();output.mkdir(parents=True,exist_ok=True)
    try:
        with scoped_run_root(output):
            result=run_batch(preset,[BatchItem(**row) for row in request["items"]],david_email=email,replot_from=request.get("replot_from"),resume_from=request.get("resume_from"))
    finally:david_analysis.DavidSOAPClient=original_client
    report={"verification_service":"offline-local-fixture" if fixture else "real-online-public-demo" if request.get("online_public_demo") else "local-only", "status":result.status,"run_dir":str(result.run_dir),"items":[asdict(row) for row in result.items]}
    with (output/"verification.json").open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2,default=str)
    if result.status!="complete":raise RuntimeError("Workflow verification failed: "+result.log)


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
        from app.portable_runtime import configure
        configure()
        if len(sys.argv)>1 and sys.argv[1]=='--verify-portable':
            from app.release_verify import run
            run(sys.argv[2])
        elif len(sys.argv)>1 and sys.argv[1]=='--verify-portable-ui':
            from app.release_verify import gui
            gui(sys.argv[2])
        elif len(sys.argv)>1 and sys.argv[1]=='--portable-self-test':
            from app.portable_runtime import self_test
            self_test(sys.argv[2])
        elif len(sys.argv)>1 and sys.argv[1]=='--verify-general-server':
            from app.release_verify import general_server
            general_server(sys.argv[2])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-pathway-excel":
            import json
            from pathlib import Path
            from app.pathway_gene_names import write_chart_workbook
            request = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
            write_chart_workbook(request['output'], request['tables'], request['source_dir'],
                                 request['dataset'], request['species'], request['id_type'])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-package":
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
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-workflow":
            if len(sys.argv)!=3:raise ValueError("--verify-workflow requires one local test manifest")
            verify_workflow(sys.argv[2])
        elif len(sys.argv) > 1 and sys.argv[1] == "--verify-graphs":
            if len(sys.argv) != 9:
                raise ValueError("--verify-graphs requires protein and acetyl directories, "
                                 "ACE Excel, two Venn Excel files, enzyme CSV and points Excel")
            verify_graphs(*sys.argv[2:9])
        else:
            from app.desktop import main

            main()
    except Exception as exc:
        report_startup_error(
            exc,
            show_dialog=not any(
                flag in sys.argv for flag in
                ("--verify-package", "--verify-acetyl", "--verify-batch",
                 "--verify-graphs", "--verify-workflow", "--verify-pathway-excel", "--portable-self-test", "--verify-portable", "--verify-portable-ui", "--verify-general-server")
            ),
        )
        raise SystemExit(1) from exc
