from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path


VERSION = '1.0.0'
PYTHON_VERSION = '3.12.10'
PYTHON_EMBED_URL = f'https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip'
GET_PIP_URL = 'https://bootstrap.pypa.io/get-pip.py'
SHARED_PACKAGES = ['matplotlib']
USER_AGENT = 'PASS-Studio/0.6.1'

_SITECUSTOMIZE_PY = """\"\"\"PASS Studio unified portable Python 3.12 bootstrapper.\"\"\"
import os
import sys

# Ensure script directory (or cwd) and PYTHONPATH are importable even with python312._pth present.
_py_path = os.environ.get('PYTHONPATH', '')
if _py_path:
    for _entry in reversed(_py_path.split(os.pathsep)):
        if _entry and _entry not in sys.path:
            sys.path.insert(0, _entry)

if sys.argv and sys.argv[0] and sys.argv[0] not in ('-c', '-m'):
    _script_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    if _script_dir and _script_dir not in sys.path:
        sys.path.insert(0, _script_dir)
elif '' not in sys.path:
    _cwd = os.getcwd()
    if _cwd not in sys.path:
        sys.path.insert(0, _cwd)
"""


def runtime_python_dir(suite_root: Path) -> Path:
    return suite_root / 'runtime' / 'python312'


def _find_system_python312() -> Path | None:
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    candidates = [
        local / 'Programs' / 'Python' / 'Python312',
        Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Python312',
    ]
    which_py = shutil.which('python.exe')
    if which_py:
        candidates.append(Path(which_py).resolve().parent)
    for d in candidates:
        if (d / 'python.exe').is_file() and (d / 'pythonw.exe').is_file():
            if 'python312' in str(d).lower() or (d / 'python312.dll').is_file():
                return d
    return None


def resolve_python312(suite_root: Path) -> tuple[Path | None, str]:
    """Return (python_dir, kind) where kind is 'portable' | 'system' | 'none'."""
    portable = runtime_python_dir(suite_root)
    if (portable / 'python.exe').is_file() and (portable / 'pythonw.exe').is_file():
        return portable, 'portable'
    system = _find_system_python312()
    if system:
        return system, 'system'
    return None, 'none'


def inspect_shared_python(suite_root: Path) -> dict:
    portable = runtime_python_dir(suite_root)
    py_dir, kind = resolve_python312(suite_root)
    has_mpl = False
    meta = {}
    meta_file = portable / 'pass-runtime.json'
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            pass

    if py_dir is not None:
        has_mpl = (py_dir / 'Lib' / 'site-packages' / 'matplotlib').is_dir()

    if kind == 'portable':
        detail = f'便携 Python {meta.get("version", PYTHON_VERSION)} · {"已含 matplotlib 绘图库" if has_mpl else "缺少 matplotlib（可点修复）"}'
        ready = has_mpl
    elif kind == 'system':
        detail = f'回退至系统 Python 3.12（{py_dir}）· 建议部署便携运行时以实现工作站零依赖'
        ready = True
    else:
        detail = '未检测到 Python 3.12 · 点击右侧一键部署到 runtime/python312（约 11 MB + 绘图库）'
        ready = False

    return {
        'kind': kind,
        'ready': ready,
        'portableReady': kind == 'portable' and has_mpl,
        'hasMatplotlib': has_mpl,
        'release': meta.get('release',''),
        'path': str(py_dir) if py_dir else str(portable),
        'portableDir': str(portable),
        'pythonExe': str(py_dir / 'python.exe') if py_dir else '',
        'pythonwExe': str(py_dir / 'pythonw.exe') if py_dir else '',
        'version': meta.get('version', PYTHON_VERSION if kind == 'portable' else '3.12'),
        'detail': detail,
    }


def _download_file(url: str, dest: Path, label: str, pct_start: int, pct_end: int, on_progress=None) -> None:
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get('Content-Length') or 0)
        got = 0
        with dest.open('wb') as out:
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if on_progress:
                    frac = (got / total) if total > 0 else 0.5
                    pct = int(pct_start + (pct_end - pct_start) * min(1.0, frac))
                    on_progress('installing', pct, f'{label}（{got / 1048576:.1f} MB）…')


def _configure_embeddable_pth(py_dir: Path) -> None:
    pth_files = sorted(py_dir.glob('python*._pth'))
    if not pth_files:
        return
    pth = pth_files[0]
    lines = [ln.strip() for ln in pth.read_text(encoding='utf-8').splitlines() if ln.strip()]
    cleaned = []
    for ln in lines:
        if ln.replace(' ', '') == '#importsite':
            continue
        cleaned.append(ln)
    for required in ('.', r'Lib\site-packages', 'import site'):
        if required not in cleaned:
            cleaned.append(required)
    pth.write_text('\n'.join(cleaned) + '\n', encoding='utf-8')

    site_pkg = py_dir / 'Lib' / 'site-packages'
    site_pkg.mkdir(parents=True, exist_ok=True)
    (site_pkg / 'sitecustomize.py').write_text(_SITECUSTOMIZE_PY, encoding='utf-8')


def install_shared_python(suite_root: Path, on_progress=None) -> dict:
    """Provision a self-contained portable Python 3.12 x64 + matplotlib into <suite_root>/runtime/python312."""
    if sys.platform != 'win32':
        raise RuntimeError('便携 Python 3.12 运行时仅支持 Windows x64。')

    runtime_root = suite_root / 'runtime'
    runtime_root.mkdir(parents=True, exist_ok=True)
    target = runtime_python_dir(suite_root)
    flags = subprocess.CREATE_NO_WINDOW

    with tempfile.TemporaryDirectory(prefix='pass-py-', dir=runtime_root) as tmp:
        tmp_path = Path(tmp)
        stage = tmp_path / 'python312'
        stage.mkdir()

        # 1. Download official Python 3.12 embeddable zip
        embed_zip = tmp_path / f'python-{PYTHON_VERSION}-embed-amd64.zip'
        if on_progress:
            on_progress('installing', 5, f'正在下载官方 Python {PYTHON_VERSION} 便携包…')
        _download_file(PYTHON_EMBED_URL, embed_zip, f'正在下载 Python {PYTHON_VERSION}', 5, 35, on_progress)

        # 2. Extract and configure ._pth + sitecustomize.py
        if on_progress:
            on_progress('installing', 38, '正在解压并配置便携 Python 路径…')
        with zipfile.ZipFile(embed_zip, 'r') as zf:
            zf.extractall(stage)
        _configure_embeddable_pth(stage)

        py_exe = stage / 'python.exe'
        if not py_exe.is_file() or not (stage / 'pythonw.exe').is_file():
            raise RuntimeError('下载的 Python 便携包缺少 python.exe 或 pythonw.exe。')

        # 3. Bootstrap pip cleanly inside staged portable Python
        get_pip = tmp_path / 'get-pip.py'
        if on_progress:
            on_progress('installing', 45, '正在初始化便携环境包管理器 (pip)…')
        _download_file(GET_PIP_URL, get_pip, '正在下载 get-pip.py', 45, 55, on_progress)

        res_pip = subprocess.run(
            [str(py_exe), str(get_pip), '--no-warn-script-location', '--disable-pip-version-check'],
            cwd=str(stage),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            creationflags=flags,
            timeout=180,
        )
        if res_pip.returncode != 0:
            raise RuntimeError(f'初始化 pip 失败：{(res_pip.stderr or res_pip.stdout)[-400:]}')

        # 4. Install shared plotting dependencies (matplotlib + numpy + pillow binary wheels)
        if on_progress:
            on_progress('installing', 68, '正在安装共享绘图依赖（matplotlib / numpy / pillow）…')
        res_pkg = subprocess.run(
            [
                str(py_exe), '-m', 'pip', 'install',
                '--no-warn-script-location', '--disable-pip-version-check',
                '--only-binary', ':all:',
                *SHARED_PACKAGES,
            ],
            cwd=str(stage),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            creationflags=flags,
            timeout=300,
        )
        if res_pkg.returncode != 0:
            raise RuntimeError(f'安装共享依赖失败：{(res_pkg.stderr or res_pkg.stdout)[-400:]}')

        # 5. Self-check staged runtime before atomic swap
        if on_progress:
            on_progress('installing', 92, '正在校验便携 Python 3.12 与 matplotlib…')
        chk = subprocess.run(
            [str(py_exe), '-c', 'import sys, matplotlib, numpy; print(sys.version.split()[0], matplotlib.__version__)'],
            cwd=str(stage),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            creationflags=flags,
            timeout=30,
        )
        if chk.returncode != 0:
            raise RuntimeError(f'运行时自检失败：{(chk.stderr or chk.stdout)[-300:]}')

        meta = {
            'version': PYTHON_VERSION,
            'packages': SHARED_PACKAGES,
            'checkOutput': chk.stdout.strip(),
            'installedAt': datetime.now().astimezone().isoformat(),
        }
        (stage / 'pass-runtime.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(stage), str(target))

    if on_progress:
        on_progress('done', 100, f'统一便携 Python {PYTHON_VERSION} 已部署就绪')
    return inspect_shared_python(suite_root)
