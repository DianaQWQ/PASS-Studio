"""Build a clean portable Windows x64 application. Neither engine nor data is distributed."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from engine import HERE, VERSION

FILES = ('desktop.py','engine.py','performance.py','recycle_bin.py','index.html','paths.js','profiles.json','theme.js',
         'ui.css','ui.js','workbench.css','README.md','LICENSE-proxy_tools.txt')
DEPS = {'webview','pyarrow','pyarrow.libs','bottle.py','clr.py','typing_extensions.py',
        'cffi','pycparser','clr_loader','pythonnet','proxy_tools','_cffi_backend.cp312-win_amd64.pyd'}
METADATA = {'pywebview','pyarrow','bottle','typing_extensions','cffi','pycparser',
            'clr_loader','pythonnet','proxy_tools'}


def build(python_dir, deps, output):
    output.mkdir(parents=True,exist_ok=True)
    stem = f'DIA-NN-PASS-v{VERSION}'
    asset = output/f'{stem}-win64-portable.zip'
    compiler = Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/stem
        py = root/'python312'
        runtime = root/'runtime'
        py.mkdir(parents=True)
        runtime.mkdir()
        for name in FILES:
            shutil.copyfile(HERE/name, root/name)
        for item in python_dir.iterdir():
            if item.is_file() and (item.suffix.lower() in {'.pyd','.dll'} or
                                   item.name in {'python.exe','pythonw.exe','python312.zip','LICENSE.txt'}):
                shutil.copyfile(item,py/item.name)
        for name in ('python.exe','pythonw.exe','python312.dll','python312.zip','LICENSE.txt'):
            if not (py/name).is_file():
                raise FileNotFoundError(name)
        (py/'python312._pth').write_text('python312.zip\n.\n..\nimport site\n', encoding='ascii')
        for item in deps.iterdir():
            metadata = item.name.endswith('.dist-info') and item.name.split('-')[0] in METADATA
            if item.name not in DEPS and not metadata:
                continue
            if item.is_dir():
                shutil.copytree(item,runtime/item.name,ignore=shutil.ignore_patterns(
                    '__pycache__','*.pyc','*.pdb','tests','benchmarks','direct_url.json','*.exe'))
            else:
                shutil.copyfile(item,runtime/item.name)
        subprocess.run([str(compiler),'/nologo','/target:winexe','/codepage:65001',
                        '/reference:System.Windows.Forms.dll','/out:'+str(root/'DIA-NN PASS.exe'),
                        str(HERE/'launcher.cs')],check=True)
        subprocess.run([str(py/'python.exe'),'-B','-X','utf8','-c',
                        'import desktop,webview,pyarrow.parquet,sqlite3;print(desktop.VERSION)'],
                       cwd=root,check=True)
        with zipfile.ZipFile(asset,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for f in sorted(root.rglob('*')):
                if f.is_file():
                    archive.write(f,f.relative_to(root.parent))
    with asset.open('rb') as f:
        sha=hashlib.file_digest(f,'sha256').hexdigest()
    asset.with_suffix('.zip.sha256').write_text(f'{sha}  {asset.name}\n',encoding='ascii')
    print(asset,sha)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('python-dir','deps','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    build(**vars(parser.parse_args()))
