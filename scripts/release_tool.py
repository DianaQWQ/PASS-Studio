"""Unified Windows build, SHA-256 checksum, and GitHub Release publisher for the PASS suite.

Examples:
    # Build PASS Studio v0.3.0 + .sha256 locally
    python scripts/release_tool.py pass-studio v0.3.0

    # Build & publish directly to GitHub Releases
    python scripts/release_tool.py pass-studio v0.3.0 --publish

    # Package portable ZIP + .sha256 for PRM PASS or Report PASS
    python scripts/release_tool.py prm-pass v1.6.6 --publish
    python scripts/release_tool.py spectronaut-pass v2.0.0 --publish
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from .release_checks import SUITE_REPO, check_publish, prefix
else:
    from release_checks import SUITE_REPO, check_publish, prefix


ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / 'plugins'
REPO = SUITE_REPO
DEFAULT_PYINSTALLER_PYTHON = Path(sys.executable)

SKIP_DIRS = {
    '.git', '.work', '.venv', 'node_modules', '__pycache__',
    'data', '_probe', 'tests', 'build', 'dist',
}
SKIP_EXTS = {'.pyc', '.pyo', '.log', '.tmp'}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_sha256_sidecar(asset: Path, github_asset_name: str | None = None) -> Path:
    digest = sha256_file(asset)
    # GitHub replaces spaces in uploaded release asset filenames with dots
    gh_name = github_asset_name or asset.name.replace(' ', '.')
    sidecar = asset.with_name(gh_name + '.sha256')
    sidecar.write_text(f'{digest}  {gh_name}\n', encoding='ascii')
    return sidecar


def normalize_tag(ver: str) -> str:
    v = ver.strip()
    return v if v.lower().startswith('v') else f'v{v}'


def run_cmd(cmd: list[str], cwd: Path | None = None) -> None:
    print('>', ' '.join(str(c) for c in cmd))
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None)
    if res.returncode != 0:
        raise SystemExit(res.returncode)


def build_pyinstaller_onefile(
    python_exe: Path,
    app_name: str,
    tag: str,
    repo_root: Path,
    entry_script: Path,
    icon_path: Path,
    add_datas: list[tuple[Path, str]],
) -> Path:
    dist_dir = repo_root / 'dist'
    work_dir = repo_root / '.work' / 'build'
    spec_dir = repo_root / '.work'
    exe_stem = f'{app_name} {tag}'
    cmd = [
        str(python_exe), '-m', 'PyInstaller',
        '--noconfirm', '--onefile', '--windowed',
        '--name', exe_stem,
        '--icon', str(icon_path),
        '--distpath', str(dist_dir),
        '--workpath', str(work_dir),
        '--specpath', str(spec_dir),
    ]
    # Some Python builds load a CA rejection list beside the frozen _ssl module.
    base = subprocess.check_output(
        [str(python_exe), '-I', '-X', 'utf8', '-c', 'import sys; print(sys.base_prefix)'],
        text=True, encoding='utf-8',
    ).strip()
    rejected = Path(base) / 'Lib' / 'codex-rejected-cas.pem'
    if rejected.is_file():
        cmd.extend(['--add-data', f'{rejected};.'])
    if app_name == 'PASS Studio':
        cmd.extend(['--paths', str(PLUGINS / 'ProSearch-PASS')])
    for src, dst in add_datas:
        cmd.extend(['--add-data', f'{src};{dst}'])
    cmd.append(str(entry_script))
    run_cmd(cmd, cwd=repo_root)
    out = dist_dir / f'{exe_stem}.exe'
    if not out.is_file():
        raise FileNotFoundError(f'Expected build output missing: {out}')
    return out


def build_portable_zip(
    src_root: Path,
    out_zip: Path,
    top_folder: str,
    extra_skip_dirs: set[str] | None = None,
) -> Path:
    skips = set(SKIP_DIRS) | (extra_skip_dirs or set())
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()

    count = 0
    with zipfile.ZipFile(out_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(src_root.rglob('*')):
            if not p.is_file():
                continue
            rel = p.relative_to(src_root)
            parts = rel.parts
            # Keep frontend/dist even though top-level dist/ is skipped
            bad_dir = False
            for idx, part in enumerate(parts[:-1]):
                low = part.lower()
                if low == 'dist' and idx > 0 and parts[idx - 1].lower() == 'frontend':
                    continue
                if low in skips:
                    bad_dir = True
                    break
            if bad_dir:
                continue
            if p.suffix.lower() in SKIP_EXTS:
                continue
            zf.write(p, arcname=str(Path(top_folder) / rel))
            count += 1
    print(f'Packed {count} files -> {out_zip} ({out_zip.stat().st_size / 1048576:.2f} MB)')
    return out_zip


def build_python_plugin(src_root: Path, out_zip: Path, top_folder: str,
                        python: Path, *, build_launcher: bool = False,
                        cytoscape_dir: Path | None = None) -> Path:
    """Prepare frontend and plugin-local dependencies in an isolated staging tree."""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pb-', dir=out_zip.parent) as temp:
        stage = Path(temp) / ('report' if cytoscape_dir is not None else src_root.name)
        shutil.copytree(src_root, stage, ignore=shutil.ignore_patterns(
            '__pycache__', 'node_modules', 'dist', 'runtime', '.git', '.work', '.venv', 'data', '_probe', '.qa', 'cytoscape'))
        if cytoscape_dir is not None:
            shutil.copytree(cytoscape_dir, stage / 'cytoscape', ignore=shutil.ignore_patterns(
                'sampleData', 'examples', 'jmods', 'include', 'findmem.out', '*.log'))
        run_cmd([str(python), '-m', 'pip', 'install', '--target', str(stage / 'runtime'),
                 '-r', str(stage / 'requirements.txt')], cwd=stage)
        run_cmd(['cmd.exe', '/d', '/c', 'npm.cmd', '--prefix', 'frontend', 'ci'], cwd=stage)
        run_cmd(['cmd.exe', '/d', '/c', 'npm.cmd', '--prefix', 'frontend', 'run', 'build'], cwd=stage)
        if build_launcher:
            # Use the source's versioned launcher and rebuild its native resources.
            run_cmd([str(python), 'build_launcher.py'], cwd=stage)
        if not (stage / 'frontend' / 'dist' / 'index.html').is_file():
            raise FileNotFoundError('Built component frontend was not found')
        return build_portable_zip(stage, out_zip, top_folder, extra_skip_dirs={'frontend_src', 'launcher'})


def build_code_package(asset: Path, tag: str) -> Path | None:
    """Create a small business archive with a per-file dependency manifest."""
    if asset.suffix != '.zip':
        return None
    with zipfile.ZipFile(asset) as full:
        paths = [p for p in full.namelist() if not p.endswith('/')]
        roots = {p.split('/')[0] for p in paths}
        if len(roots)!=1:
            return None
        root = roots.pop()
        deps = {'runtime','cytoscape','python','python312','deps','jre','_internal'}
        heavy = {p for p in paths if len(p.split('/'))>2 and p.split('/')[1].lower() in deps
                 and not p.endswith(('/RECORD','/direct_url.json')) and '/runtime/bin/' not in p}
        if not heavy:
            return None
        folder = asset.parent / asset.stem
        folder.mkdir(exist_ok=True)
        out = folder/f'PASS-code-{tag}.zip'
        items = []
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as code:
            for path in paths:
                if path in heavy:
                    with full.open(path) as stream:
                        sha = hashlib.file_digest(stream,'sha256').hexdigest()
                    items.append(dict(path=path.split('/',1)[1],size=full.getinfo(path).file_size,sha256=sha))
                else:
                    code.writestr(path,full.read(path))
            code.writestr('pass-dependencies.json',json.dumps(dict(root=root,files=items)))
    return out


def publish_github_release(
    repo: str,
    tag: str,
    title: str,
    assets: list[Path],
    commit: str,
    notes: str = '',
    notes_file: Path | None = None,
) -> None:
    gh = shutil.which('gh')
    if not gh:
        raise RuntimeError('未找到 GitHub CLI (gh)，请先安装并登录 gh auth login。')
    cmd = [gh, 'release', 'create', tag, *(str(a) for a in assets),
           '--repo', repo, '--target', commit, '--title', title]
    if '/' in tag:
        cmd.append('--latest=false')
    if notes_file and notes_file.is_file():
        cmd.extend(['--notes-file', str(notes_file)])
    elif notes:
        cmd.extend(['--notes', notes])
    else:
        cmd.extend(['--generate-notes'])
    run_cmd(cmd, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description='Build, checksum, and publish PASS suite Windows releases.')
    parser.add_argument('tool', choices=['pass-studio', 'pass-runtime', 'prosearch-pass', 'dia-nn-pass', 'prm-pass', 'proms-pass', 'spectronaut-pass'])
    parser.add_argument('version', help='Version tag, e.g. v0.3.0 or 1.6.6')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--publish', action='store_true', help='Build and publish from clean, synchronized main')
    mode.add_argument('--check', action='store_true', help='Check publish eligibility without building or uploading')
    parser.add_argument('--notes-file', type=Path, help='Optional Markdown release notes file')
    parser.add_argument('--python', type=Path, default=DEFAULT_PYINSTALLER_PYTHON, help='Python env with PyInstaller')
    parser.add_argument('--proms-package', type=Path, help='Validated ProMS PASS folder produced by its portable build')
    parser.add_argument('--diann-python-dir', type=Path, help='CPython 3.12 embedded distribution for DIA-NN PASS')
    parser.add_argument('--diann-deps', type=Path, help='Prepared DIA-NN PASS Python dependencies')
    parser.add_argument('--cytoscape-dir', type=Path,
                        help='Prepared portable Cytoscape 3.10.5 directory with CyREST and Java 17')
    args = parser.parse_args()

    tag = normalize_tag(args.version)
    release_tag = prefix(args.tool) + tag
    if args.publish or args.check:
        commit = check_publish(args.tool, tag, args.proms_package)
        print(f'Publish check passed: {release_tag} @ {commit}')
        if args.check:
            return 0
    repo = REPO
    release_dir = ROOT / '.work' / 'releases'

    if args.tool == 'pass-runtime':
        from core.runtime import install_shared_python
        title = f'PASS Runtime {tag}'
        release_dir.mkdir(parents=True, exist_ok=True)
        asset = release_dir / f'PASS-Runtime-{tag}-win64.zip'
        with tempfile.TemporaryDirectory(dir=release_dir) as tmp:
            install_shared_python(Path(tmp))
            runtime = Path(tmp)/'runtime'/'python312'
            manifest = runtime/'pass-runtime.json'
            meta = json.loads(manifest.read_text(encoding='utf8'))
            meta['release'] = tag
            manifest.write_text(json.dumps(meta, ensure_ascii=False), encoding='utf8')
            build_portable_zip(runtime, asset, 'python312')
    elif args.tool == 'pass-studio':
        root = ROOT
        title = f'PASS Studio {tag}'
        asset = build_pyinstaller_onefile(
            args.python, 'PASS Studio', tag, root,
            root / 'studio.py', root / 'assets' / 'pass-studio.ico',
            [(root / 'frontend', 'frontend'), (PLUGINS / 'ProSearch-PASS' / 'workflows', 'workflows')],
        )
        subprocess.run([str(asset), '--test-update', 'tls'], check=True, timeout=60)
    elif args.tool == 'prosearch-pass':
        root = PLUGINS / 'ProSearch-PASS'
        title = f'ProSearch PASS {tag}'
        asset = build_pyinstaller_onefile(
            args.python, 'ProSearch PASS', tag, root,
            root / 'desktop.py', root / 'assets' / 'prosearch-pass.ico',
            [(root / 'frontend', 'frontend'), (root / 'workflows', 'workflows')],
        )
    elif args.tool == 'dia-nn-pass':
        if args.diann_python_dir is None or args.diann_deps is None:
            parser.error('--diann-python-dir and --diann-deps are required')
        root = PLUGINS / 'DIA-NN-PASS'
        title = f'DIA-NN PASS {tag}'
        asset = release_dir / f'DIA-NN-PASS-{tag}-win64-portable.zip'
        run_cmd([str(args.python), str(root / 'build_windows.py'), '--python-dir',
                 str(args.diann_python_dir.resolve()), '--deps', str(args.diann_deps.resolve()),
                 '--output', str(release_dir)], cwd=root)
        if not asset.is_file():
            raise FileNotFoundError(f'Expected build output missing: {asset}; check plugin version')
    elif args.tool == 'prm-pass':
        root = PLUGINS / 'PrmWorkbench'
        title = f'PRM PASS {tag}'
        out_zip = release_dir / f'PRM-PASS-{tag}-win64-portable.zip'
        asset = build_python_plugin(root, out_zip, f'PRM-PASS-{tag}', args.python.resolve(), build_launcher=True)
    elif args.tool == 'proms-pass':
        root = PLUGINS / 'ProMS-PASS'
        title = f'ProMS PASS {tag}'
        if args.proms_package is None:
            parser.error('--proms-package must point to the validated portable build folder')
        release_dir.mkdir(parents=True, exist_ok=True)
        asset = release_dir / f'ProMS-PASS-{tag}-win64-portable.zip'
        run_cmd([str(args.python), str(root / 'packaging' / 'make_portable_zip.py'),
                 '--package', str(args.proms_package.resolve()), '--output', str(asset)], cwd=root)
    else:
        root = PLUGINS / 'Spectronaut-PASS'
        title = f'Report PASS {tag}'
        out_zip = release_dir / f'Spectronaut-PASS-{tag}-win64-portable.zip'
        cy = (args.cytoscape_dir or root / 'cytoscape').resolve()
        required = ('cytoscape.bat', 'apps/cy-rest-3.13.3.jar', 'jre/bin/java.exe', 'framework/bin/karaf.bat')
        if not all((cy / name).is_file() for name in required):
            parser.error('--cytoscape-dir must contain Cytoscape 3.10.5, CyREST 3.13.3, and portable Java 17')
        asset = build_python_plugin(root, out_zip, f'Spectronaut-PASS-{tag}', args.python.resolve(),
                                   cytoscape_dir=cy)

    sidecar = write_sha256_sidecar(asset)
    files = [asset, sidecar]
    if args.tool != 'pass-runtime':
        code = build_code_package(asset,tag)
        if code:
            files.extend([code, write_sha256_sidecar(code)])
            print('Code package:',code,code.stat().st_size)
    print(f'Asset:   {asset}')
    print(f'SHA-256: {sidecar.read_text(encoding="ascii").strip()}')

    if args.publish:
        check_publish(args.tool, tag, args.proms_package, built_from=commit)
        publish_github_release(repo, release_tag, title, files, commit, notes_file=args.notes_file)
    else:
        print('Local build only. Use --check before publishing with --publish from main.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'Release stopped: {exc}') from None
