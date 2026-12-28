"""Shared checks for official releases. Local builds do not need GitHub."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.catalog import SPEC_BY_ID, SUITE_REPO


def command(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, encoding='utf-8').strip()


def api(path: str, *args: str):
    return json.loads(command('gh', 'api', f'repos/{SUITE_REPO}/{path}', *args))


def releases() -> list[dict]:
    pages = api('releases?per_page=100', '--paginate', '--slurp')
    return [r for page in pages for r in page if not r['draft'] and not r['prerelease']]


def version_key(tag: str) -> tuple[int, ...]:
    if not re.fullmatch(r'v\d+\.\d+\.\d+(?:\.\d+)?', tag):
        raise ValueError(f'Invalid stable version: {tag}')
    return tuple(map(int, tag[1:].split('.')))


def prefix(tool: str) -> str:
    if tool == 'pass-runtime':
        return 'PASS-Runtime/'
    return '' if tool == 'pass-studio' else SPEC_BY_ID[tool]['releasePrefix']


def latest(stable: list[dict], tool: str) -> dict | None:
    channel = prefix(tool)
    candidates = [r for r in stable if re.fullmatch(re.escape(channel) + r'v\d+\.\d+\.\d+(?:\.\d+)?', r['tag_name'])]
    return max(candidates, key=lambda r: version_key(r['tag_name'].removeprefix(channel)), default=None)


def source_version(tool: str) -> str:
    if tool == 'prm-pass':
        package = ROOT / 'plugins/PrmWorkbench/frontend/package.json'
        return 'v' + json.loads(package.read_text(encoding='utf-8'))['version']
    path = {
        'pass-studio': 'studio.py',
        'pass-runtime': 'core/runtime.py',
        'prosearch-pass': 'plugins/ProSearch-PASS/desktop.py',
        'dia-nn-pass': 'plugins/DIA-NN-PASS/engine.py',
        'proms-pass': 'plugins/ProMS-PASS/app/version.py',
        'spectronaut-pass': 'plugins/Spectronaut-PASS/spectronaut_version.py',
    }[tool]
    text = (ROOT / path).read_text(encoding='utf-8-sig')
    match = re.search(r'''^(?:APP_)?VERSION\s*=\s*['"]([\d.]+)['"]''', text, re.M)
    if not match:
        raise ValueError(f'No version in {path}')
    return 'v' + match[1]


def check_publish(tool: str, tag: str, package: Path | None = None, *, built_from: str = '') -> str:
    """Call before the build and again immediately before creating a release."""
    branch = command('git', 'branch', '--show-current')
    if branch != 'main' or (os.getenv('GITHUB_ACTIONS') and os.getenv('GITHUB_REF') != 'refs/heads/main'):
        raise ValueError('Publish only from main. Merge your branch first.')
    if command('git', 'status', '--porcelain', '--untracked-files=all'):
        raise ValueError('Working tree is not clean. Commit or move local changes before publishing.')
    sha = command('git', 'rev-parse', 'HEAD')
    if built_from and sha != built_from:
        raise ValueError('HEAD changed during build. Rebuild from the current main.')
    requested = version_key(tag)
    source = source_version(tool)
    if source != tag:
        raise ValueError(f'{tool}: requested {tag}, source is {source}.')
    if tool == 'proms-pass':
        if package is None:
            raise ValueError('ProMS requires --proms-package.')
        info = json.loads((package / 'RELEASE.json').read_text(encoding='utf-8-sig'))
        if info.get('version') != tag[1:] or info.get('source_commit') != sha:
            raise ValueError('Rebuild ProMS from this clean commit. Package version or source_commit differs.')
    current = latest(releases(), tool)
    if current and requested <= version_key(current['tag_name'].removeprefix(prefix(tool))):
        raise ValueError(f"{tool}: {tag} must be newer than {current['tag_name']}.")
    ref = 'tags/' + prefix(tool) + tag
    if any(item['ref'] == 'refs/' + ref for item in api('git/matching-refs/' + ref)):
        raise ValueError(f'Existing tag: {ref}. Never reuse a release tag.')
    if api('git/ref/heads/main')['object']['sha'] != sha:
        raise ValueError('HEAD differs from GitHub main. Synchronize first, then rebuild.')
    return sha
