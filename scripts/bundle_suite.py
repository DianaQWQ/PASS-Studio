"""Bundle the latest stable GitHub assets. Use --offline only for local tests."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.catalog import BUILTIN_TOOLS, SUITE_REPO, extract_version_label, find_entry_in_dir, match_release_asset
from core.github_updater import SELF_SPEC, _filesystem_path, _safe_extract_zip
from scripts.release_checks import latest, prefix, releases
from scripts.release_tool import sha256_file, write_sha256_sidecar


def official_assets(specs: list[dict]) -> dict:
    stable = releases()
    result = {}
    for spec in specs:
        tool = spec['id']
        release = latest(stable, tool)
        if not release:
            raise ValueError(f'No stable release: {tool}')
        tag = release['tag_name']
        version = tag.removeprefix(prefix(tool))
        asset, _ = match_release_asset(release['assets'], spec['assetPatterns'], allow_fallback=False)
        if not asset or (tool == 'pass-studio' and not asset['name'].lower().endswith('.exe')):
            raise ValueError(f'Missing application asset: {tag}')
        name = asset['name']
        if Path(name).name != name or extract_version_label(name) != version:
            raise ValueError(f'Asset name does not match {tag}: {name}')
        digest = asset.get('digest') or ''
        if not digest.startswith('sha256:') or len(digest) != 71:
            raise ValueError(f'Missing GitHub SHA-256: {name}')
        result[tool] = (tag, name, digest[7:])
    return result


def verified_file(record, supplied: Path | None, folder: Path) -> Path:
    tag, name, expected = record
    path = supplied or folder / name
    if not supplied:
        subprocess.run(['gh', 'release', 'download', tag, '--repo', SUITE_REPO,
                        '--pattern', name, '--output', str(path)], check=True)
    if path.name.replace(' ', '.') != name or sha256_file(path) != expected:
        raise ValueError(f'Expected the official {tag} asset {name}, got {path}')
    return path


def add_plugin(bundle: Path, spec: dict, asset: Path) -> None:
    version = extract_version_label(asset.name)
    module = bundle / 'plugins' / spec['id']
    target = module / 'releases' / version
    target.mkdir(parents=True)
    if asset.suffix.lower() == '.zip':
        _safe_extract_zip(asset, target)
    elif asset.suffix.lower() == '.exe':
        shutil.copy2(asset, target / asset.name)
    else:
        raise ValueError(f'Unsupported release asset: {asset}')
    entry = find_entry_in_dir(target, spec['entryGlobs'])
    if entry is None:
        raise ValueError(f'No launch entry found in {asset}')
    entry_path = str(entry.relative_to(target))
    digest = sha256_file(asset)
    installed = datetime.now().astimezone().isoformat()
    meta = {'tag': version, 'asset': asset.name, 'sha256': digest,
            'entry': entry_path, 'installed_at': installed}
    manifest = {'schema': 'pass-plugin/v1', 'id': spec['id'], 'name': spec['name'],
                'version': version, 'category': spec.get('category', ''), 'repo': spec['repo'],
                'runtime': 'shared-python312' if spec.get('usesSharedPython') else 'self-contained',
                'entry': entry_path, 'sha256': digest, 'installedAt': installed}
    for filename, data in [('release-meta.json', meta), ('pass-plugin.json', manifest)]:
        (target / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (module / 'current.txt').write_text(version + '\n', encoding='utf-8')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', action='store_true', help='List current stable assets without downloading')
    parser.add_argument('--offline', action='store_true', help='Local test only. Supply all six files explicitly')
    parser.add_argument('--studio', type=Path)
    parser.add_argument('--python-runtime', type=Path,
                        help='Prepared shared portable Python 3.12 directory')
    parser.add_argument('--output', type=Path)
    plugins = [spec for spec in BUILTIN_TOOLS if spec['group'] == 'pass']
    for spec in plugins:
        parser.add_argument('--' + spec['id'], type=Path)
    args = parser.parse_args()
    supplied = {'pass-studio': args.studio, **{
        s['id']: getattr(args, s['id'].replace('-', '_')) for s in plugins}}
    if args.offline and (args.plan or not all(supplied.values())):
        parser.error('--offline requires all local assets and cannot be combined with --plan')
    if args.plan:
        for tag, name, digest in official_assets([SELF_SPEC, *plugins]).values():
            print(tag, name, digest)
        return
    if not args.python_runtime or not (args.python_runtime / 'pythonw.exe').is_file():
        parser.error('--python-runtime must contain pythonw.exe')
    if not args.output:
        parser.error('--output is required')
    output = args.output.resolve()
    if output.suffix.lower() != '.zip' or output.exists():
        parser.error('--output must be a new .zip path')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pass-suite-', dir=_filesystem_path(output.parent)) as temp:
        if args.offline:
            print('OFFLINE TEST: release versions and hashes are not verified.')
            assets = supplied
        else:
            records = official_assets([SELF_SPEC, *plugins])
            assets = {}
            for tool, record in records.items():
                print('Checking', record[0], flush=True)
                assets[tool] = verified_file(record, supplied[tool], Path(temp))
        studio = assets['pass-studio']
        if studio.suffix.lower() != '.exe':
            parser.error('--studio must be a built Studio EXE')
        bundle = Path(temp) / 'PASS Studio'
        bundle.mkdir()
        shutil.copy2(studio, bundle / studio.name)
        (bundle / 'portable.txt').touch()
        shutil.copytree(args.python_runtime, bundle / 'runtime' / 'python312')
        for spec in plugins:
            add_plugin(bundle, spec, assets[spec['id']])
        archive = shutil.make_archive(str(Path(temp) / 'bundle'), 'zip', root_dir=temp, base_dir=bundle.name)
        if not args.offline and records != official_assets([SELF_SPEC, *plugins]):
            raise ValueError('Stable releases changed during assembly. Retry with the latest versions.')
        shutil.move(archive, output)
    write_sha256_sidecar(output)
    print(output)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'Bundle stopped: {exc}') from None
