"""Prepare only locked, verified build inputs in an explicit isolated directory.

Run with an existing build-host Python, then use root/build-env for build.ps1.
No downloaded setup adds PATH, desktop shortcuts, or file associations.
"""
from __future__ import annotations
import argparse,concurrent.futures as cf,hashlib,json,os,shutil,subprocess,sys,time,urllib.request,zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
def fetch(item,folder):
    path=folder/item['filename'];folder.mkdir(parents=True,exist_ok=True)
    if path.is_file():
        if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:raise RuntimeError('Existing cache has unexpected SHA256: '+str(path))
        return path
    for attempt in range(4):
        try:
            url=item['url'] if attempt<2 else item.get('archive_url',item['url'])
            with urllib.request.urlopen(url,timeout=60) as r,path.with_name(path.name+'.part').open('wb') as f:
                while block:=r.read(1024*1024):f.write(block)
            partial=path.with_name(path.name+'.part')
            if hashlib.sha256(partial.read_bytes()).hexdigest()!=item['sha256']:raise RuntimeError('Downloaded SHA256 mismatch: '+item['filename'])
            partial.replace(path);return path
        except Exception:
            if attempt==3:raise
            time.sleep(1)
def extract(archive,target):
    target.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        if any(not (target/n).resolve().is_relative_to(target.resolve()) for n in z.namelist()):raise RuntimeError('Invalid ZIP member')
        z.extractall(target)
def run(args,**kwargs):subprocess.run([str(a) for a in args],check=True,**kwargs)
def main():
    p=argparse.ArgumentParser();p.add_argument('--root',required=True);args=p.parse_args()
    if os.name!='nt':raise SystemExit('A Windows x64 build host is required')
    root=Path(args.root).resolve();root.mkdir(parents=True,exist_ok=True)
    if (root/'release').exists():raise SystemExit('Existing release preserved; choose a fresh build root')
    lock=json.loads((HERE/'runtime-lock.json').read_text(encoding='utf-8'))
    pylock=json.loads((HERE/'python-windows-lock.json').read_text(encoding='utf-8'))
    downloads=root/'downloads';runtime=root/'runtime';runtime.mkdir(exist_ok=True)
    jobs=[(item,downloads) for item in lock['downloads']]
    jobs += [(item,root/'wheelhouse') for item in pylock['packages']]
    jobs += [(item['binary'],root/'r-binary-cache') for item in lock['r_packages']]
    jobs += [(item['source'],root/'sources/R-packages') for item in lock['r_packages']]
    with cf.ThreadPoolExecutor(10) as pool:list(pool.map(lambda job:fetch(*job),jobs))
    python=root/'build-python/python.exe'
    if not python.is_file():
        run([downloads/f"python-{lock['python']}-amd64.exe",'/quiet','InstallAllUsers=0',f'TargetDir={python.parent}',
            'Include_launcher=0','InstallLauncherAllUsers=0','Include_test=0','Include_doc=0','Include_pip=1','Include_tcltk=1','Shortcuts=0','PrependPath=0','AssociateFiles=0'])
    rscript=runtime/'R/bin/x64/Rscript.exe'
    if not rscript.is_file():
        run([downloads/f"R-{lock['r']}-win.exe",'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CURRENTUSER','/NOICONS',f'/DIR={runtime / "R"}', '/MERGETASKS=!desktopicon,!quicklaunchicon,!recordversion,!associate'])
    for name in (f"dotnet-runtime-{lock['dotnet']}-win-x64.zip",f"windowsdesktop-runtime-{lock['dotnet']}-win-x64.zip"):
        extract(downloads/name,runtime/'dotnet')
    if not (runtime/'WebView2/msedgewebview2.exe').is_file():
        unpack=root/'webview-extract';unpack.mkdir(exist_ok=True)
        run([Path(os.environ['SystemRoot'])/'System32/expand.exe',downloads/f"Microsoft.WebView2.FixedVersionRuntime.{lock['webview2']}.x64.cab",'-F:*',unpack],stdout=subprocess.DEVNULL)
        shutil.copytree(unpack/f"Microsoft.WebView2.FixedVersionRuntime.{lock['webview2']}.x64",runtime/'WebView2')
    config={'runtimeOptions':{'tfm':'net8.0','frameworks':[{'name':'Microsoft.NETCore.App','version':lock['dotnet']},{'name':'Microsoft.WindowsDesktop.App','version':lock['dotnet']}],'rollForward':'Disable'}}
    (runtime/'desktop.runtimeconfig.json').write_text(json.dumps(config),encoding='utf-8')
    run([python,'-m','venv',root/'build-env'])
    builder=root/'build-env/Scripts/python.exe';wheels=root/'wheelhouse'
    setuptools=next(e for e in pylock['packages'] if e['name']=='setuptools')
    run([builder,'-m','pip','--isolated','install','--no-index','--find-links',wheels,'setuptools=='+setuptools['version']])
    run([builder,'-m','pip','--isolated','install','--no-index','--find-links',wheels,'--no-build-isolation','--require-hashes','-r',HERE/'requirements-windows.lock','--report',root/'python-install-report.json'])
    env=dict(os.environ,LC_CTYPE='.UTF-8',R_LIBS_USER=str(root/'r-library'),R_LIBS_SITE=str(root/'r-library'),R_ENVIRON_USER='NUL',R_PROFILE_USER='NUL');env.pop('LC_ALL',None)
    (root/'r-library').mkdir(exist_ok=True)
    run([rscript,'--vanilla',HERE/'prepare_r.R',root/'r-library',root/'r-binary-cache',root/'sources/R-packages',HERE/'r-packages.lock.csv'],env=env)
    nodeitem=next(i for i in lock['downloads'] if i['filename'].startswith('node-'));extract(downloads/nodeitem['filename'],root/'build-tools')
    node=root/'build-tools'/nodeitem['filename'].removesuffix('.zip');front=root/'frontend';front.mkdir(exist_ok=True)
    for name in ('package.json','package-lock.json','index.html','tsconfig.json','vite.config.ts'):shutil.copy2(HERE.parent/'frontend'/name,front/name)
    shutil.copytree(HERE.parent/'frontend/src',front/'src',dirs_exist_ok=True)
    env=dict(os.environ,PATH=str(node)+';'+os.environ['PATH'])
    npm=node/'node_modules/npm/bin/npm-cli.js'
    run([node/'node.exe',npm,'--prefix',front,'ci','--ignore-scripts'],env=env)
    run([node/'node.exe',npm,'--prefix',front,'run','build'],env=env)
    (downloads/'node-selected.json').write_text(json.dumps({'version':lock['node'],'url':nodeitem['url']}),encoding='utf-8')
    (downloads/'ui-selected.json').write_text(json.dumps({'webview2':{'version':lock['webview2']}}),encoding='utf-8')
    with zipfile.ZipFile(downloads/'webview2-sdk-license.nupkg') as z:(downloads/'WebView2-SDK-LICENSE.txt').write_bytes(z.read('LICENSE.txt'))
    license=(HERE/'licenses/WebView2-Fixed-Version-License.html').read_bytes()
    if hashlib.sha256(license).hexdigest()!=lock['webview2_license']['sha256_document']:raise RuntimeError('Bundled license checksum changed; review before rebuilding')
    (downloads/'WebView2-Fixed-Version-License.html').write_bytes(license)
    print('Locked preparation complete. Run packaging/build.ps1 -BuildRoot '+str(root))
if __name__=='__main__':main()
