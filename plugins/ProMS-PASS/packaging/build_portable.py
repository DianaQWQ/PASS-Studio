"""Build the reviewed one-folder spec in an isolated, explicit build root."""
from __future__ import annotations
import argparse
import csv
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

PROJECT=Path(__file__).resolve().parents[1]
def clean_commit():
    """Only mark packages from a clean checkout as eligible for publishing."""
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=PROJECT, stderr=subprocess.DEVNULL).strip()
    try:
        if not git('status', '--porcelain', '--', '.'):
            return git('rev-parse', 'HEAD').decode('ascii')
    except (OSError, subprocess.CalledProcessError):
        pass
    return None

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def frontend_licenses(root, package):
    licenses=package/'third-party-licenses/frontend';licenses.mkdir(parents=True,exist_ok=True)
    rows=[]
    for manifest in (root/'frontend/node_modules').rglob('package.json'):
        try:info=json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        name=info.get('name');version=info.get('version')
        if not name or not version:continue
        destination=licenses/(name.replace('@','').replace('/','__')+'-'+version);destination.mkdir(exist_ok=True)
        metadata={key:info[key] for key in ('name','version','license','homepage','repository') if key in info}
        (destination/'PACKAGE.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
        for file in manifest.parent.iterdir():
            if file.is_file() and file.name.lower().startswith(('license','notice','copying')):shutil.copy2(file,destination/file.name)
        rows.append({'name':name,'version':version,'license':info.get('license','See package notices')})
    (licenses/'INDEX.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    verification=package/'verification';verification.mkdir(exist_ok=True)
    shutil.copy2(root/'frontend/package-lock.json',verification/'frontend-package-lock.json')
    return len(rows)
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True);parser.add_argument('--output-root');parser.add_argument('--frontend');parser.add_argument('--frontend-info')
    args=parser.parse_args();root=Path(args.root).resolve();output=Path(args.output_root).resolve() if args.output_root else root;package=output/'release'/'ProMS PASS'
    if package.exists():raise SystemExit('Existing release preserved: '+str(package))
    if sys.prefix==sys.base_prefix:raise SystemExit('Use the isolated build-env Python.')
    source_commit=clean_commit()
    runtime=root/'runtime';frontend=Path(args.frontend).resolve() if args.frontend else root/'frontend'/'dist'
    import runpy
    version=runpy.run_path(str(PROJECT/'app/version.py'))['APP_VERSION']
    exe_name=f'ProMS PASS v{version}.exe'
    version_tuple=tuple(int(part) for part in version.split('.'))
    if len(version_tuple)!=4 or any(part<0 or part>65535 for part in version_tuple):raise RuntimeError('Invalid Windows application version')
    output.mkdir(parents=True,exist_ok=True)
    version_file=output/'windows-version.txt'
    version_file.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={version_tuple!r}, prodvers={version_tuple!r}, "
        "mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)), "
        "kids=[StringFileInfo([StringTable('040904B0', [StringStruct('ProductName','ProMS PASS'), "
        f"StringStruct('FileDescription','ProMS PASS'), StringStruct('FileVersion',{version!r}), "
        f"StringStruct('ProductVersion',{version!r}), StringStruct('OriginalFilename',{exe_name!r})])]), "
        "VarFileInfo([VarStruct('Translation',[1033,1200])])])",
        encoding='utf-8',
    )
    required=[runtime/'R/bin/x64/Rscript.exe',runtime/'WebView2/msedgewebview2.exe',runtime/'dotnet/dotnet.exe',frontend/'index.html',root/'r-library/writexl/DESCRIPTION']
    if not all(p.is_file() for p in required):raise SystemExit('Prepare all isolated runtimes and frontend first.')
    from pythonnet import load
    load('coreclr',runtime_config=str(runtime/'desktop.runtimeconfig.json'),dotnet_root=str(runtime/'dotnet'))
    import clr
    clr.AddReference('System.Windows.Forms')
    # pywebview ships .NET Framework SDK assemblies. Use Microsoft's official
    # .NET Core variants with the self-contained .NET Desktop runtime.
    import zipfile,importlib.util
    webview_lib=Path(importlib.util.find_spec('webview').origin).parent/'lib'
    from pywebview_coreclr import apply
    apply(webview_lib.parent)
    with zipfile.ZipFile(root/'downloads/webview2-sdk-license.nupkg') as sdk:
        for name in ('Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll'):
            (webview_lib/name).write_bytes(sdk.read('lib_manual/netcoreapp3.0/'+name))
        (webview_lib/'runtimes/win-x64/native/WebView2Loader.dll').write_bytes(sdk.read('runtimes/win-x64/native/WebView2Loader.dll'))
    from System import Environment
    packages={d.metadata['Name']:d.version for d in importlib.metadata.distributions()}
    (root/'build-environment.freeze.txt').write_text(''.join(f'{name}=={v}\n' for name,v in sorted(packages.items(),key=lambda x:x[0].lower())),encoding='utf-8')
    node=json.loads((root/'downloads/node-selected.json').read_text(encoding='utf-8'))
    r_packages=list(csv.DictReader((root/'r-binary-cache/installed-packages.csv').open(encoding='utf-8-sig')))
    downloads=[]
    for file in sorted((root/'downloads').iterdir()):
        if file.suffix in {'.exe','.zip','.cab'} or file.name=='R-4.6.1.tar.gz':downloads.append({'name':file.name,'size':file.stat().st_size,'sha256':sha(file)})
    manifest={'schema_version':1,'python':sys.version.split()[0],'architecture':'AMD64','r':'4.6.1','writexl':'2.0.1',
        'dotnet':str(Environment.Version),'pywebview_adapter':'6.2.1 + public .NET 8 single-folder API', 'webview2_sdk':'1.0.4314.35 (official netcoreapp3.0 assemblies)', 'webview2':json.loads((root/'downloads/ui-selected.json').read_text(encoding='utf-8'))['webview2']['version'],
        'python_packages':packages,'r_packages':r_packages,'build_node':node['version'],'downloads':downloads}
    (runtime/'runtime-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    env=dict(os.environ,PROMS_PASS_R_HOME=str(runtime/'R'),PROMS_PASS_R_LIBRARY=str(root/'r-library'),PROMS_PASS_RUNTIME=str(runtime),PROMS_PASS_FRONTEND=str(frontend),PROMS_PASS_VERSION_FILE=str(version_file),PROMS_PASS_EXE_NAME=exe_name,PYTHONNOUSERSITE='1')
    subprocess.run([sys.executable,'-m','PyInstaller',str(PROJECT/'packaging/ProMS-PASS.spec'),'--noconfirm','--distpath',str(output/'release'),'--workpath',str(output/'pyinstaller-work')],cwd=PROJECT,env=env,check=True)
    for name in ('README.md','AGENTS.md','CHANGELOG.md'):shutil.copy2(PROJECT/name,package/name)
    (package/'docs').mkdir();(package/'examples').mkdir()
    for name in ('DEVELOPMENT.md','METHODS.md'):shutil.copy2(PROJECT/'docs'/name,package/'docs'/name)
    for name in ('batch-template.csv','volcano-custom-template.csv'):shutil.copy2(PROJECT/'config'/name,package/'examples'/name)
    shutil.copy2(PROJECT/'packaging/README-运行说明.txt',package/'README-运行说明.txt')
    shutil.copytree(root/'sources',package/'third-party-sources')
    shutil.copy2(root/'downloads/R-4.6.1.tar.gz',package/'third-party-sources/R-4.6.1.tar.gz')
    licenses=package/'third-party-licenses';licenses.mkdir()
    shutil.copy2(root/'downloads/WebView2-SDK-LICENSE.txt',licenses/'WebView2-SDK-LICENSE.txt')
    shutil.copy2(root/'downloads/WebView2-Fixed-Version-License.html',licenses/'WebView2-Fixed-Version-License.html')
    shutil.copy2(PROJECT/'packaging/pywebview_coreclr.py',licenses/'pywebview-coreclr-adapter.py')
    notices=[]
    for dist in importlib.metadata.distributions():
        directory=licenses/dist.metadata['Name'];directory.mkdir()
        (directory/'METADATA.txt').write_text(dist.read_text('METADATA') or dist.read_text('PKG-INFO') or '',encoding='utf-8')
        for file in dist.files or []:
            if any(t in str(file).lower() for t in ('license','copying','notice')):
                source=Path(dist.locate_file(file))
                if source.is_file():shutil.copy2(source,directory/(str(file).replace('/','_').replace('\\','_')))
        notices.append(f"{dist.metadata['Name']} {dist.version}: {dist.metadata.get('License-Expression') or dist.metadata.get('License') or 'See METADATA.txt and license files'}")
    notices += ['R 4.6.1: _internal/runtime/R/COPYING; exact R and R package sources: third-party-sources/',
                '.NET 8.0.34: _internal/runtime/dotnet/LICENSE.txt and ThirdPartyNotices.txt',
                'WebView2 Fixed Runtime: third-party-licenses/WebView2-Fixed-Version-License.html; Chromium notices: _internal/runtime/WebView2/show_third_party_software_licenses.bat',
                'Python: _internal/python313.dll; PSF license below. Node.js is a build tool and is not distributed.']
    python_license=Path(sys.base_prefix)/'LICENSE.txt'
    if python_license.is_file():shutil.copy2(python_license,licenses/'Python-LICENSE.txt')
    (package/'THIRD-PARTY-NOTICES.txt').write_text('\n'.join(notices)+'\n',encoding='utf-8')
    frontend_licenses(frontend.parent.parent,package)
    # Uninstallers record the build machine installation; they are not runtime components.
    for p in (package/'_internal/runtime/R').glob('unins*'):
        if p.is_file():p.unlink()
    for flag,name in (('', '启动软件.cmd'),('--page batch','启动批处理.cmd')):
        (package/name).write_bytes((f'@echo off\r\ncd /d "%~dp0"\r\nstart "" "%~dp0{exe_name}" {flag}\r\n').encode('ascii'))
    code={}
    for folder in ('app','R','scripts','config'):
        for file in (PROJECT/folder).rglob('*'):
            if file.is_file() and '__pycache__' not in file.parts and file.suffix!='.pyc':code[str(file.relative_to(PROJECT)).replace('\\','/')]=sha(file)
    release={'schema_version':1,'version':version,'entry':exe_name,'ui':'React only; Tk and historical window modules excluded','runtime':manifest,'source_sha256':code,
             'validation':{'clean_windows':'NOT_RUN','status':'pending'},'network':'Offline startup and local analysis; DAVID requires network.'}
    if args.frontend_info:
        info=json.loads(Path(args.frontend_info).read_text(encoding='utf-8'))
        actual={str(p.relative_to(frontend)).replace('\\','/'):sha(p) for p in frontend.rglob('*') if p.is_file()}
        if info.get('assets_sha256')!=actual:raise RuntimeError('Frontend build evidence does not match the packaged assets')
        release['frontend_build']=info
    if source_commit and source_commit == clean_commit():
        release['source_commit']=source_commit
    (package/'RELEASE.json').write_text(json.dumps(release,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Portable folder built: '+str(package),flush=True)
if __name__=='__main__':main()
