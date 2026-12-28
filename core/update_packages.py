"""Verified downloads, reusable dependency trees, and transactional managed installs."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

VERSION_RE = re.compile(r'v\d+\.\d+\.\d+(?:\.\d+)?')
RUNTIME_SPEC = dict(id='pass-runtime', name='PASS Runtime', repo='DianaQWQ/PASS-Studio',
                    releasePrefix='PASS-Runtime/', assetPatterns=['PASS-Runtime-v*-win64.zip'])


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def download(home, release, folder, progress=None):
    from .github_updater import _api_request, resolve_token, _parse_expected_sha256
    token = resolve_token(home)[0]
    asset = release['asset']
    name = asset['name']
    if Path(name).name != name or ':' in name or '/' in name or '\\' in name:
        raise ValueError('安装包文件名无效')
    expected = asset.get('digest') or ''
    if expected and not re.fullmatch('sha256:[0-9a-fA-F]{64}', expected):
        raise ValueError('GitHub 校验信息无效')
    expected = expected.removeprefix('sha256:').lower()
    sidecar = release.get('shaAsset')
    if sidecar:
        with _api_request(sidecar['apiUrl'], token=token, accept='application/octet-stream', timeout=25) as resp:
            other = _parse_expected_sha256(resp.read().decode('utf-8-sig'), name)
        if not other or (expected and expected != other):
            raise ValueError('SHA-256 校验文件无效或与 GitHub 不一致')
        expected = other
    if not expected:
        raise ValueError('未提供 SHA-256，已停止安装')
    target = folder / name
    size = int(asset.get('size') or 0)
    h = hashlib.sha256()
    with _api_request(asset['apiUrl'], token=token, accept='application/octet-stream', timeout=90) as resp, target.open('xb') as out:
        while block := resp.read(1024 * 512):
            out.write(block)
            h.update(block)
            if progress:
                progress('downloading', min(98, out.tell()*100//size) if size else 0,
                         f'下载 {name} · {out.tell()/1048576:.1f} MB')
    if progress:
        progress('verifying', 99, '校验 SHA-256 和文件大小…')
    if (size and target.stat().st_size != size) or h.hexdigest() != expected:
        raise ValueError('下载不完整或 SHA-256 不匹配，原版本保持不变')
    return target, expected


def linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def check_tree(root):
    if linked(root):
        raise ValueError('安装目录不能是链接')
    for base, dirs, files in os.walk(root):
        if any(linked(Path(base)/x) for x in dirs+files):
            raise ValueError('安装目录包含链接，已停止替换')


def reuse_dependencies(stage, current):
    """Only use the files explicitly named and hashed by the signed-off code package."""
    doc = json.loads((stage/'pass-dependencies.json').read_text(encoding='utf8'))
    if not doc.get('files') or not current.is_dir():
        return False
    check_tree(current)
    for item in doc['files']:
        rel = Path(item['path'])
        if rel.is_absolute() or rel.drive or '..' in rel.parts or len(rel.parts)<2 or ':' in str(rel):
            raise ValueError('依赖清单路径无效')
        src, dst = current / rel, stage / doc['root'] / rel
        if not dst.resolve().is_relative_to(stage.resolve()) or dst.exists():
            raise ValueError('依赖目标无效')
        if not src.is_file() or src.stat().st_size != item['size']:
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if digest(dst) != item['sha256']:
            return False
    return True


def preserve_workspace(module, previous, stage):
    """Carry application-owned writable folders forward without overwriting package files."""
    names = {
        'prm-pass': ('data',),
        'dia-nn-pass': ('config','runs','databases','engine'),
    }.get(module.name, ())
    if not names:
        return set()
    def app_root(folder):
        info = json.loads((folder/'release-meta.json').read_text(encoding='utf8'))
        entry = (folder/info['entry']).resolve()
        if not entry.is_relative_to(folder.resolve()) or not entry.is_file():
            raise ValueError('无法定位插件数据目录，已保留原版本')
        return entry.parent
    source, destination = app_root(previous), app_root(stage)
    carried = set()
    for name in names:
        data = source/name
        if not data.is_dir():
            continue
        for item in data.rglob('*'):
            relative = item.relative_to(source)
            target = destination/relative
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists():
                shutil.copy2(item,target)
            if not target.is_file() or digest(target) != digest(item):
                raise ValueError(f'用户文件冲突，已保留原版本：{relative}')
        (destination/name).mkdir(parents=True,exist_ok=True)
        carried.add(data)
    return carried


def deploy_plugin(module, stage, tag, tmp):
    """Move old managed releases aside until the new entry and pointer are committed."""
    versions = module / 'releases'
    if not VERSION_RE.fullmatch(tag) or any(linked(x) for x in (module, versions, module/'current.txt')):
        raise ValueError('非法托管目录或版本')
    old = []
    for path in versions.iterdir():
        if not VERSION_RE.fullmatch(path.name) or not path.is_dir():
            continue
        check_tree(path)
        if not (path/'release-meta.json').is_file():
            raise ValueError(f'无法确认目录归属，请检查 {path}')
        carried = preserve_workspace(module, path, stage)
        for item in path.rglob('*'):
            if any(root in item.parents for root in carried):
                continue
            if item.name.lower() in ('user-preferences.json','settings.local.json') or item.suffix.lower() in ('.d','.raw','.mzml','.wiff','.sne','.cys'):
                raise ValueError(f'检测到用户文件，请先将其移出托管目录：{item.name}')
        old.append(path)
    rollback = tmp/'previous'
    rollback.mkdir()
    pointer = tmp/'next.txt'
    pointer.write_text(tag+'\n', encoding='utf8')
    installed = versions/tag
    moved = []
    try:
        for path in old:
            path.rename(rollback/path.name)
            moved.append(path)
        stage.rename(installed)
        try:
            pointer.replace(module/'current.txt')
        except Exception:
            installed.rename(stage)
            raise
    except Exception:
        for path in reversed(moved):
            (rollback/path.name).rename(path)
        raise


def install_runtime(home, suite, release, progress=None):
    from .github_updater import _safe_extract_zip
    from .runtime import runtime_python_dir, inspect_shared_python
    target = runtime_python_dir(suite)
    if linked(target.parent) or linked(target):
        raise ValueError('运行环境路径无效')
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='runtime-update-') as tmp:
        tmp = Path(tmp)
        package, sha = download(home, release, tmp, progress)
        _safe_extract_zip(package, tmp/'stage')
        stage = tmp/'stage'/'python312'
        meta = json.loads((stage/'pass-runtime.json').read_text(encoding='utf8'))
        if meta.get('release') != release['tag'] or not (stage/'pythonw.exe').is_file():
            raise ValueError('共享环境版本或入口不匹配')
        if progress:
            progress('installing', 99, '测试 Python、NumPy 和绘图库…')
        subprocess.run([str(stage/'python.exe'), '-B', '-I', '-c',
                        'import sys,matplotlib,numpy,PIL;assert sys.version_info[:2]==(3,12)'],
                       check=True, timeout=60, cwd=stage, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if target.exists():
            check_tree(target)
            if not (target/'pass-runtime.json').is_file():
                raise ValueError('非托管 Python 环境，已保留原目录')
            target.rename(tmp/'previous')
        try:
            stage.rename(target)
        except Exception:
            if (tmp/'previous').exists():
                (tmp/'previous').rename(target)
            raise
    return inspect_shared_python(suite)
