"""Relocatable, offline runtime setup. No analysis methods live here."""
from __future__ import annotations
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

def data_dir() -> Path:
    override = os.environ.get('PROMS_PASS_DATA_DIR')
    if override:
        return Path(override).expanduser().resolve()
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData'/'Local')/'ProMS PASS Portable'

def resource_dir() -> Path:
    return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1])).resolve()

def configure() -> None:
    if not getattr(sys,'frozen',False): return
    root=resource_dir(); writable=data_dir()
    writable.mkdir(parents=True,exist_ok=True)
    for folder in ('logs','tmp','matplotlib','webview','presets'):
        (writable/folder).mkdir(exist_ok=True)
    probe=writable/'tmp'/'.write-check';probe.write_bytes(b'');probe.unlink()
    required=[root/'runtime/R/bin/x64/Rscript.exe',root/'runtime/WebView2/msedgewebview2.exe',
              root/'runtime/dotnet/dotnet.exe',root/'frontend/dist/index.html']
    for path in required:
        if not path.is_file(): raise RuntimeError('便携运行环境不完整，请完整解压 ZIP：'+str(path))
    for name in list(os.environ):
        if name in ('PYTHONHOME','PYTHONPATH','R_LIBS','LANG') or name.startswith('LC_'):
            os.environ.pop(name,None)
    os.environ.update(PYTHONNOUSERSITE='1',R_HOME=str(root/'runtime/R'),
        R_LIBS_USER=str(root/'.Rlib'),R_LIBS_SITE=str(root/'.Rlib'),
        R_ENVIRON_USER=os.devnull,R_PROFILE_USER=os.devnull,LC_CTYPE='.UTF-8',
        PROMS_PASS_RSCRIPT=str(required[0]),PROMS_PASS_USER_SETTINGS=str(writable/'user-preferences.json'),
        MPLCONFIGDIR=str(writable/'matplotlib'),TEMP=str(writable/'tmp'),TMP=str(writable/'tmp'),
        DOTNET_ROOT=str(root/'runtime/dotnet'),DOTNET_MULTILEVEL_LOOKUP='0',DOTNET_ROLL_FORWARD='Disable',
        PYTHONNET_RUNTIME='coreclr',WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=str(root/'runtime/WebView2'),
        WEBVIEW2_USER_DATA_FOLDER=str(writable/'webview'),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--disable-background-networking --disable-component-update --no-first-run --disable-sync')
    # Microsoft requires read/execute ACLs for fixed runtimes >=120 on Windows 10.
    # These grants apply only to this unpacked runtime; no administrator rights or system install.
    if sys.platform=='win32':
        result=subprocess.run([str(Path(os.environ['SystemRoot'])/'System32/icacls.exe'),str(root/'runtime/WebView2'),
            '/grant','*S-1-15-2-1:(OI)(CI)(RX)','/grant','*S-1-15-2-2:(OI)(CI)(RX)','/T','/C','/Q'],
            capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=60)
        if result.returncode: raise RuntimeError('无法为离线 WebView2 设置读取权限，请解压到当前用户可写目录。')
    from pythonnet import load
    load('coreclr',runtime_config=str(root/'runtime/desktop.runtimeconfig.json'),dotnet_root=str(root/'runtime/dotnet'))
    import clr
    clr.AddReference('Microsoft.Win32.SystemEvents')
    clr.AddReference('System.Drawing.Common')
    from app import presets
    presets.PRESETS_DIR=writable/'presets'

def self_test(output: str) -> None:
    from app.desktop_runtime import probe_runtime
    import importlib.metadata
    import System
    report={'python':sys.version,'architecture':__import__('platform').machine(),
            'dotnet':str(System.Environment.Version),'r':probe_runtime(),
            'python_packages':{p:importlib.metadata.version(p) for p in ('numpy','openpyxl','matplotlib','Pillow','pywebview','pythonnet')},
            'resources':str(resource_dir()),'preferences':str(data_dir()),
            'manifest':json.loads((resource_dir()/'runtime-manifest.json').read_text(encoding='utf-8'))}
    Path(output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if not report['r']['ready']:raise RuntimeError('随包 R 环境检查未通过，见诊断 JSON。')
