"""Assemble reviewed Windows release assets into one portable PASS Studio ZIP."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.catalog import BUILTIN_TOOLS, extract_version_label, find_entry_in_dir
from core.github_updater import _filesystem_path, _safe_extract_zip
from release_tool import sha256_file, write_sha256_sidecar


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
    parser.add_argument('--studio', type=Path, required=True)
    parser.add_argument('--python-runtime', type=Path, required=True,
                        help='Prepared shared portable Python 3.12 directory')
    parser.add_argument('--output', type=Path, required=True)
    plugins = [spec for spec in BUILTIN_TOOLS if spec['group'] == 'pass']
    for spec in plugins:
        parser.add_argument('--' + spec['id'], type=Path, required=True)
    args = parser.parse_args()
    if not args.studio.is_file() or args.studio.suffix.lower() != '.exe':
        parser.error('--studio must be a built Studio EXE')
    if not (args.python_runtime / 'pythonw.exe').is_file():
        parser.error('--python-runtime must contain pythonw.exe')
    output = args.output.resolve()
    if output.suffix.lower() != '.zip' or output.exists():
        parser.error('--output must be a new .zip path')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pass-suite-', dir=_filesystem_path(output.parent)) as temp:
        bundle = Path(temp) / 'PASS Studio'
        bundle.mkdir()
        shutil.copy2(args.studio, bundle / args.studio.name)
        (bundle / 'portable.txt').touch()
        shutil.copytree(args.python_runtime, bundle / 'runtime' / 'python312')
        for spec in plugins:
            add_plugin(bundle, spec, getattr(args, spec['id'].replace('-', '_')))
        archive = shutil.make_archive(str(Path(temp) / 'bundle'), 'zip', root_dir=temp, base_dir=bundle.name)
        shutil.move(archive, output)
    write_sha256_sidecar(output)
    print(output)


if __name__ == '__main__':
    main()
