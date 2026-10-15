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
        "app.graphs", "app.graph_ui", "app.graph_matrix", "app.graph_joint",
        "app.graph_site", "app.graph_external_venn", "app.graph_enzyme",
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
