# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder package for the desktop shell and portable R."""

import os
from pathlib import Path

project = Path.cwd().resolve()
r_home = Path(os.environ["PROMS_PASS_R_HOME"]).resolve()
if not (project / "app" / "main.py").is_file():
    raise RuntimeError("Run PyInstaller from the ProMS PASS project directory")
if not (r_home / "bin" / "x64" / "Rscript.exe").is_file():
    raise RuntimeError(f"Rscript.exe not found in {r_home}")

data_files = [
    (str(project / "config"), "config"),
    (str(project / "R"), "R"),
    (str(project / "scripts"), "scripts"),
    (str(project / ".Rlib"), ".Rlib"),
    (str(r_home), "runtime/R"),
]

a = Analysis(
    [str(project / "packaging" / "launcher.py")],
    pathex=[str(project)],
    binaries=[],
    datas=data_files,
    hiddenimports=[
        "app.graphs", "app.graph_ui", "app.graph_matrix", "app.graph_joint", "app.graph_custom_volcano",
        "app.graph_site", "app.graph_external_venn", "app.graph_enzyme",
        "app.enrichment", "app.enrichment_r", "app.david_analysis", "app.david_inputs", "app.david_ui",
        "app.david_connection", "app.david_connection_ui", "app.david_pair", "app.david_email_settings",
        "app.legacy_results", "app.pathway_gene_names", "app.david_custom", "app.david_custom_ui",
        "app.data_workflow",
        "app.paper_style", "app.paper_style_ui", "app.pca_vector", "app.analysis_data", "app.resume_store", "app.module_contracts", "app.xlsx_reader", "app.result_sources", "app.input_import", "app.input_ui", "app.workspace_ui",
        "app.project_files", "app.path_relocation", "app.preflight", "app.sample_display",
        "app.results_library", "app.results_history_ui", "app.recent_results_ui", "app.output_paths",
        "app.maxquant_import", "app.maxquant_ui", "app.maxquant_reference", "app.maxquant_peptides", "app.maxquant_flags",
        "app.result_figures",
        "app.runtime_progress", "app.runtime_progress_ui", "app.david_timing",
        "app.workflow_config", "app.workflow_editor", "app.workflow_inputs", "app.preset_management",
        "app.protein_reuse", "app.protein_reuse_ui", "app.batch_feedback",
        "app.preparation", "app.preparation_builtins", "app.preparation_ui",
        "app.pca_compute", "app.pca_style", "app.rsd_compute", "app.rsd_style",
        "app.pearson_compute", "app.pearson_style", "app.preprocess_summary",
        "app.zoom_preview", "PIL.ImageTk",
        "matplotlib.backends.backend_agg", "matplotlib.backends.backend_pdf",
        "matplotlib.backends.backend_svg",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ProMS PASS",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ProMS PASS",
)
