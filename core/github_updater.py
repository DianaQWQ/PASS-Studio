from __future__ import annotations

import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from .catalog import find_entry_in_dir, match_release_asset


USER_AGENT = 'PASS-Studio/0.6.1'

SELF_SPEC: dict = {
    'id': 'pass-studio',
    'name': 'PASS Studio',
    'repo': 'DianaQWQ/PASS-Studio',
    'private': False,
    'assetPatterns': ['*PASS*Studio*.exe', '*PASS*Studio*.zip'],
}


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [('cbData', ctypes.wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(plaintext: str) -> bytes:
    if sys.platform != 'win32':
        return plaintext.encode('utf-8')
    raw = plaintext.encode('utf-8')
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), 'PASS-Studio-GitHub', None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError('Windows DPAPI 加密失败。')
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(cipher: bytes) -> str:
    if sys.platform != 'win32':
        return cipher.decode('utf-8')
    buf = ctypes.create_string_buffer(cipher, len(cipher))
    blob_in = _DATA_BLOB(len(cipher), buf)
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError('Windows DPAPI 解密失败。')
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode('utf-8')
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def save_pat(home: Path, token: str) -> None:
    path = home / 'auth.dpapi'
    clean = (token or '').strip()
    if not clean:
        if path.exists():
            path.unlink()
        return
    home.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_dpapi_protect(clean))


def _load_saved_pat(home: Path) -> str:
    path = home / 'auth.dpapi'
    if not path.is_file():
        return ''
    try:
        return _dpapi_unprotect(path.read_bytes()).strip()
    except OSError:
        return ''


def _load_gh_cli_token() -> str:
    gh = shutil.which('gh')
    if not gh:
        return ''
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        res = subprocess.run([gh, 'auth', 'token'], capture_output=True, text=True, timeout=4, creationflags=flags)
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ''


def resolve_token(home: Path) -> tuple[str, str]:
    pat = _load_saved_pat(home)
    if pat:
        return pat, 'pat'
    gh_tok = _load_gh_cli_token()
    if gh_tok:
        return gh_tok, 'gh'
    env_tok = (os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or '').strip()
    if env_tok:
        return env_tok, 'env'
    return '', 'none'


def _api_request(url: str, token: str = '', accept: str = 'application/vnd.github+json', timeout: int = 15):
    headers = {'User-Agent': USER_AGENT, 'Accept': accept, 'X-GitHub-Api-Version': '2022-11-28'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=timeout)


def get_auth_status(home: Path) -> dict:
    token, source = resolve_token(home)
    if not token:
        return {'authenticated': False, 'source': 'none', 'login': '', 'hasPat': False, 'detail': '未登录（仅可访问公开仓库）'}
    has_pat = source == 'pat' or (home / 'auth.dpapi').is_file()
    try:
        with _api_request('https://api.github.com/user', token=token, timeout=8) as resp:
            user = json.loads(resp.read().decode('utf-8'))
        login = user.get('login', '')
        src_label = {'pat': '本机 DPAPI Token', 'gh': 'GitHub CLI (gh)', 'env': '环境变量'}.get(source, source)
        return {
            'authenticated': True,
            'source': source,
            'login': login,
            'hasPat': has_pat,
            'detail': f'已认证：{login}（来源：{src_label}）',
        }
    except Exception as exc:
        return {
            'authenticated': False,
            'source': source,
            'login': '',
            'hasPat': has_pat,
            'detail': f'认证校验失败：{exc}',
        }


def fetch_module_releases(home: Path, spec: dict, limit: int = 6) -> dict:
    token, _ = resolve_token(home)
    prefix = spec.get('releasePrefix', '')
    raw = []
    try:
        page = 1
        while True:
            url = f'https://api.github.com/repos/{spec["repo"]}/releases?per_page=100&page={page}'
            with _api_request(url, token=token, timeout=12) as resp:
                batch = json.loads(resp.read().decode('utf-8'))
            for release in batch:
                tag = release.get('tag_name', '')
                if prefix and not tag.startswith(prefix):
                    continue
                if not prefix and '/' in tag:
                    continue
                if release.get('draft'):
                    continue
                asset, _ = match_release_asset(release.get('assets', []), spec['assetPatterns'], allow_fallback=False)
                if asset:
                    raw.append(release)
            if len(batch) < 100:
                break
            page += 1
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and spec.get('private'):
            return {'ok': False, 'error': '私有仓库需要 GitHub 认证（请确认 gh 登录或配置 Token）', 'releases': []}
        return {'ok': False, 'error': f'GitHub API HTTP {exc.code}', 'releases': []}
    except Exception as exc:
        return {'ok': False, 'error': f'无法连接 GitHub：{exc}', 'releases': []}

    # Existing installations can still retrieve their original releases while
    # new releases are published exclusively in the unified repository.
    if len(raw) < limit and spec.get('legacyRepo'):
        try:
            url = f'https://api.github.com/repos/{spec["legacyRepo"]}/releases?per_page=100'
            with _api_request(url, token=token, timeout=12) as resp:
                legacy = json.loads(resp.read().decode('utf-8'))
            tags = {r.get('tag_name', '').removeprefix(prefix) for r in raw}
            raw.extend(r for r in legacy if not r.get('draft') and r.get('tag_name') not in tags)
        except (OSError, ValueError):
            pass

    releases = []
    for rel in raw:
        asset, sha_asset = match_release_asset(rel.get('assets', []), spec['assetPatterns'], allow_fallback=False)
        if not asset:
            continue
        releases.append({
            'tag': rel.get('tag_name', '').removeprefix(prefix),
            'name': rel.get('name') or rel.get('tag_name', ''),
            'publishedAt': rel.get('published_at', ''),
            'htmlUrl': rel.get('html_url', ''),
            'body': (rel.get('body') or '')[:1600],
            'prerelease': bool(rel.get('prerelease')),
            'asset': {
                'name': asset['name'],
                'size': asset.get('size', 0),
                'apiUrl': asset['url'],
                'downloadUrl': asset.get('browser_download_url', ''),
            } if asset else None,
            'shaAsset': {
                'name': sha_asset['name'],
                'apiUrl': sha_asset['url'],
            } if sha_asset else None,
        })
    # Imported releases have new publication timestamps even when their versions
    # are older. Order by the actual component version before taking the limit.
    releases.sort(key=lambda item: (tuple(int(part) for part in re.findall(r'\d+', item['tag'])),
                                    item['publishedAt']), reverse=True)
    return {'ok': True, 'error': '', 'releases': releases[:limit]}


def _parse_expected_sha256(text: str, filename: str) -> str:
    low_target = filename.lower()
    fallback = ''
    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        m = re.match(r'^([0-9a-fA-F]{64})(?:\s+\*?(.+))?$', clean)
        if m:
            digest = m.group(1).lower()
            fname = (m.group(2) or '').strip().lower()
            if not fallback:
                fallback = digest
            if fname and (fname == low_target or fname.endswith('/' + low_target) or fname.endswith('\\' + low_target)):
                return digest
    return fallback


def _filesystem_path(path: Path) -> Path:
    """Use Win32 extended paths for archive trees with deep vendor directories."""
    resolved = path.resolve()
    if sys.platform != 'win32':
        return resolved
    value = str(resolved)
    if value.startswith('\\\\?\\'):
        return resolved
    if value.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + value[2:])
    return Path('\\\\?\\' + value)


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for member in zf.infolist():
            target = (dest_resolved / member.filename).resolve()
            if dest_resolved != target and dest_resolved not in target.parents:
                raise ValueError(f'压缩包包含不安全路径：{member.filename}')
        zf.extractall(_filesystem_path(dest_resolved))


def install_module_release(
    home: Path,
    modules_root: Path,
    spec: dict,
    release: dict,
    on_progress=None,
) -> dict:
    asset = release.get('asset')
    if not asset:
        raise ValueError(f'{release.get("tag")} 未附带可安装的 Windows 资产（.exe / .zip）。')
    token, _ = resolve_token(home)
    tag = release['tag']
    if not tag or any(ch in tag for ch in ('/', '\\', '..')):
        raise ValueError(f'非法版本标签：{tag}')

    mod_dir = modules_root / spec['id']
    releases_dir = mod_dir / 'releases'
    releases_dir.mkdir(parents=True, exist_ok=True)
    target_dir = releases_dir / tag

    with tempfile.TemporaryDirectory(prefix='pass-dl-', dir=_filesystem_path(mod_dir)) as tmp:
        tmp_path = Path(tmp)
        dl_file = tmp_path / asset['name']

        # 1. Download asset via GitHub API octet-stream (works for BOTH public and private repos!)
        if on_progress:
            on_progress('downloading', 0, f'正在下载 {asset["name"]}…')
        total = int(asset.get('size') or 0)
        received = 0
        hasher = hashlib.sha256()
        with _api_request(asset['apiUrl'], token=token, accept='application/octet-stream', timeout=60) as resp:
            if not total:
                total = int(resp.headers.get('Content-Length') or 0)
            with dl_file.open('wb') as out:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    if on_progress:
                        pct = min(99, int(received * 100 / total)) if total > 0 else 0
                        on_progress('downloading', pct, f'正在下载 {asset["name"]} ({received // 1048576} MB)…')
        actual_sha = hasher.hexdigest()

        # 2. Optional SHA-256 verification if sidecar exists
        sha_asset = release.get('shaAsset')
        if sha_asset:
            if on_progress:
                on_progress('verifying', 99, '正在校验 SHA-256…')
            with _api_request(sha_asset['apiUrl'], token=token, accept='application/octet-stream', timeout=20) as resp:
                sha_text = resp.read().decode('utf-8', errors='replace')
            expected_sha = _parse_expected_sha256(sha_text, asset['name'])
            if expected_sha and expected_sha != actual_sha:
                raise ValueError(f'SHA-256 校验失败！预期 {expected_sha[:12]}…，实际 {actual_sha[:12]}…')

        # 3. Stage extracted / copied files
        if on_progress:
            on_progress('installing', 99, '正在解压并部署版本…')
        stage_dir = tmp_path / 'staged'
        stage_dir.mkdir()
        if dl_file.suffix.lower() == '.zip':
            _safe_extract_zip(dl_file, stage_dir)
        else:
            shutil.copy2(dl_file, stage_dir / dl_file.name)

        entry = find_entry_in_dir(stage_dir, spec['entryGlobs'])
        rel_entry = str(entry.relative_to(stage_dir)) if entry else ''
        meta = {
            'tag': tag,
            'asset': asset['name'],
            'sha256': actual_sha,
            'entry': rel_entry,
            'installed_at': datetime.now().astimezone().isoformat(),
        }
        (stage_dir / 'release-meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        plugin_manifest = {
            'schema': 'pass-plugin/v1',
            'id': spec['id'],
            'name': spec['name'],
            'version': tag,
            'category': spec.get('category', ''),
            'repo': spec.get('repo', ''),
            'runtime': 'shared-python312' if spec.get('usesSharedPython') else 'self-contained',
            'entry': rel_entry,
            'sha256': actual_sha,
            'installedAt': meta['installed_at'],
        }
        (stage_dir / 'pass-plugin.json').write_text(json.dumps(plugin_manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

        if target_dir.exists():
            shutil.rmtree(_filesystem_path(target_dir))
        stage_dir.replace(_filesystem_path(target_dir))

    # 4. Atomic current.txt switch
    tmp_cur = mod_dir / 'current.txt.tmp'
    tmp_cur.write_text(tag + '\n', encoding='utf-8')
    tmp_cur.replace(mod_dir / 'current.txt')
    if on_progress:
        on_progress('done', 100, f'已安装并切换至 {tag}')
    return {'version': tag, 'sha256': actual_sha, 'entry': rel_entry}


def switch_managed_version(modules_root: Path, module_id: str, version: str) -> dict:
    mod_dir = modules_root / module_id
    target = mod_dir / 'releases' / version
    if not target.is_dir():
        raise ValueError(f'未找到已安装版本：{version}')
    tmp_cur = mod_dir / 'current.txt.tmp'
    tmp_cur.write_text(version + '\n', encoding='utf-8')
    tmp_cur.replace(mod_dir / 'current.txt')
    return {'version': version}


def switch_local_version(local_dir_str: str, version: str) -> dict:
    root = Path(local_dir_str).expanduser()
    target = root / 'releases' / version
    if not target.is_dir():
        raise ValueError(f'本机目录中未找到版本：{version}')
    cur = root / 'current-release.txt'
    tmp_cur = root / 'current-release.txt.tmp'
    tmp_cur.write_text(version + '\n', encoding='utf-8')
    tmp_cur.replace(cur)
    return {'version': version}


def download_self_update(home: Path, release: dict, on_progress=None) -> dict:
    """Download & SHA-256 verify a PASS Studio Release executable into <home>/self-updates/<tag>/."""
    asset = release.get('asset')
    if not asset:
        raise ValueError(f'{release.get("tag")} 未附带可下载的 Windows 可执行文件。')
    token, _ = resolve_token(home)
    tag = release['tag']
    if not tag or any(ch in tag for ch in ('/', '\\', '..')):
        raise ValueError(f'非法版本标签：{tag}')

    updates_root = home / 'self-updates'
    updates_root.mkdir(parents=True, exist_ok=True)
    target_dir = updates_root / tag

    with tempfile.TemporaryDirectory(prefix='pass-self-', dir=updates_root) as tmp:
        tmp_path = Path(tmp)
        dl_file = tmp_path / asset['name']

        if on_progress:
            on_progress('downloading', 0, f'正在下载 {asset["name"]}…')
        total = int(asset.get('size') or 0)
        received = 0
        hasher = hashlib.sha256()
        with _api_request(asset['apiUrl'], token=token, accept='application/octet-stream', timeout=60) as resp:
            if not total:
                total = int(resp.headers.get('Content-Length') or 0)
            with dl_file.open('wb') as out:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    if on_progress:
                        pct = min(99, int(received * 100 / total)) if total > 0 else 0
                        on_progress('downloading', pct, f'正在下载 {asset["name"]} ({received / 1048576:.1f} MB)…')
        actual_sha = hasher.hexdigest()

        sha_asset = release.get('shaAsset')
        if sha_asset:
            if on_progress:
                on_progress('verifying', 99, '正在校验 SHA-256…')
            with _api_request(sha_asset['apiUrl'], token=token, accept='application/octet-stream', timeout=20) as resp:
                sha_text = resp.read().decode('utf-8', errors='replace')
            expected_sha = _parse_expected_sha256(sha_text, asset['name'])
            if expected_sha and expected_sha != actual_sha:
                raise ValueError(f'SHA-256 校验失败！预期 {expected_sha[:12]}…，实际 {actual_sha[:12]}…')

        if on_progress:
            on_progress('installing', 99, '正在校验并准备升级包…')
        stage_dir = tmp_path / 'staged'
        stage_dir.mkdir()
        if dl_file.suffix.lower() == '.zip':
            _safe_extract_zip(dl_file, stage_dir)
            exe_hits = sorted(stage_dir.rglob('*.exe'))
            if not exe_hits:
                raise ValueError('压缩包中未找到 PASS Studio 可执行文件。')
            staged_name = str(exe_hits[0].relative_to(stage_dir))
        else:
            shutil.copy2(dl_file, stage_dir / dl_file.name)
            staged_name = dl_file.name

        if target_dir.exists():
            shutil.rmtree(_filesystem_path(target_dir))
        stage_dir.replace(_filesystem_path(target_dir))

    final_exe = (target_dir / staged_name).resolve()
    return {
        'tag': tag,
        'path': str(final_exe),
        'sha256': actual_sha,
        'asset': asset['name'],
        'frozen': bool(getattr(sys, 'frozen', False)),
    }


_PS_SELF_SWAP = r"""
$oldPid = [int]$env:PASS_OLD_PID
$oldExe = $env:PASS_OLD_EXE
$srcExe = $env:PASS_NEW_SRC
$dstExe = $env:PASS_NEW_DST
$bakDir = $env:PASS_BACKUP_DIR

for ($i = 0; $i -lt 60; $i++) {
    if (-not (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 250
}
try {
    if ($bakDir) { New-Item -ItemType Directory -Path $bakDir -Force | Out-Null }
    if (Test-Path -LiteralPath $oldExe) {
        Copy-Item -LiteralPath $oldExe -Destination (Join-Path $bakDir (Split-Path $oldExe -Leaf)) -Force -ErrorAction SilentlyContinue
    }
    Copy-Item -LiteralPath $srcExe -Destination $dstExe -Force
    if (($oldExe.ToLower() -ne $dstExe.ToLower()) -and (Test-Path -LiteralPath $oldExe)) {
        Remove-Item -LiteralPath $oldExe -Force -ErrorAction SilentlyContinue
    }
    Start-Process -FilePath $dstExe
} catch {
    Start-Process -FilePath $srcExe
}
"""


def apply_self_update_and_restart(home: Path, staged_exe_str: str, tag: str) -> dict:
    """Apply a verified PASS Studio self-update. In frozen .exe mode, swaps & relaunches cleanly."""
    staged = Path(staged_exe_str).expanduser().resolve()
    if not staged.is_file() or staged.suffix.lower() != '.exe':
        raise ValueError(f'找不到已下载的升级程序：{staged}')

    if not getattr(sys, 'frozen', False):
        os.startfile(staged.parent)
        return {
            'restarting': False,
            'target': str(staged),
            'message': f'当前为开发源码运行态，已打开新版本所在目录：{staged.parent}',
        }

    if sys.platform != 'win32':
        raise ValueError('自更新替换仅支持 Windows 桌面版。')

    cur_exe = Path(sys.executable).resolve()
    versioned_cur = bool(re.search(r'v?\d+\.\d+', cur_exe.stem, re.IGNORECASE))
    clean_tag = tag if tag.lower().startswith('v') else f'v{tag}'
    dst_exe = (cur_exe.parent / f'PASS Studio {clean_tag}.exe') if versioned_cur else cur_exe

    ps = shutil.which('powershell.exe') or shutil.which('powershell')
    if not ps:
        os.startfile(staged)
        return {'restarting': True, 'target': str(staged)}

    env = os.environ.copy()
    env['PASS_OLD_PID'] = str(os.getpid())
    env['PASS_OLD_EXE'] = str(cur_exe)
    env['PASS_NEW_SRC'] = str(staged)
    env['PASS_NEW_DST'] = str(dst_exe)
    env['PASS_BACKUP_DIR'] = str((home / 'self-updates' / 'backup').resolve())

    flags = subprocess.CREATE_NO_WINDOW | getattr(subprocess, 'DETACHED_PROCESS', 0x00000008)
    subprocess.Popen(
        [ps, '-NoProfile', '-NonInteractive', '-Command', _PS_SELF_SWAP],
        env=env,
        close_fds=True,
        creationflags=flags,
    )
    return {'restarting': True, 'target': str(dst_exe)}
