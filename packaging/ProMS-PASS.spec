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

# The current product has only React/pywebview. Historical Tk source remains in
# the repository and older releases, but no Tk shell or launcher is distributed.
legacy_modules = {
    'app.main','app.enrichment_picker','app.ui_theme','app.workflow_editor',
    'app.workflow_inputs','app.zoom_preview',
}
app_modules = collect_submodules('app')
legacy_modules.update(m for m in app_modules if m.endswith('_ui'))
app_modules = [m for m in app_modules if m not in legacy_modules]

a = Analysis(
    [str(project / "packaging" / "launcher.py")],
    pathex=[str(project)],
    binaries=[],
    datas=data_files,
    hiddenimports=app_modules + [
        'webview.platforms.winforms', 'webview.platforms.edgechromium', 'webview.platforms.win32',
        'pythonnet', 'clr', 'clr_loader',
        "matplotlib.backends.backend_agg", "matplotlib.backends.backend_pdf",
        "matplotlib.backends.backend_svg",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=sorted(legacy_modules)+['tkinter','_tkinter','PIL.ImageTk','matplotlib.backends.backend_tkagg'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=os.environ.get('PROMS_PASS_EXE_NAME', 'ProMS PASS.exe'),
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
