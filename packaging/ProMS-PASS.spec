# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder package for the desktop shell and portable R."""

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, copy_metadata
import importlib.metadata

project = Path.cwd().resolve()
r_home = Path(os.environ["PROMS_PASS_R_HOME"]).resolve()
r_library = Path(os.environ['PROMS_PASS_R_LIBRARY']).resolve()
runtime = Path(os.environ['PROMS_PASS_RUNTIME']).resolve()
frontend = Path(os.environ['PROMS_PASS_FRONTEND']).resolve()
if not (project / "app" / "main.py").is_file():
    raise RuntimeError("Run PyInstaller from the ProMS PASS project directory")
if not (r_home / "bin" / "x64" / "Rscript.exe").is_file():
    raise RuntimeError(f"Rscript.exe not found in {r_home}")

data_files = [
    *[(str(project/'config'/name),'config') for name in ('analysis-defaults.csv','batch-template.csv','plot-starter.csv','sample-design.csv','volcano-custom-template.csv')],
    (str(project / "R"), "R"),
    (str(project / "scripts"), "scripts"),
    (str(r_library), ".Rlib"),
    (str(r_home), "runtime/R"),
    (str(runtime/'WebView2'), 'runtime/WebView2'),
    (str(runtime/'dotnet'), 'runtime/dotnet'),
    (str(runtime/'desktop.runtimeconfig.json'), 'runtime'),
    (str(runtime/'runtime-manifest.json'), '.'),
    (str(frontend), 'frontend/dist'),
]
data_files += collect_data_files('webview')
for distribution in importlib.metadata.distributions():
    data_files += copy_metadata(distribution.metadata['Name'])

a = Analysis(
    [str(project / "packaging" / "launcher.py")],
    pathex=[str(project)],
    binaries=[],
    datas=data_files,
    hiddenimports=collect_submodules('app') + [
        'webview.platforms.winforms', 'webview.platforms.edgechromium', 'webview.platforms.win32',
        'pythonnet', 'clr', 'clr_loader',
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
    version=os.environ.get('PROMS_PASS_VERSION_FILE'),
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
