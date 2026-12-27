from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import sys
from pathlib import Path

SUITE_REPO = 'DianaQWQ/PASS-Studio'
SOURCE_PLUGINS = Path(__file__).resolve().parent.parent / 'plugins'


def _plugin_source(name: str) -> str:
    return '' if getattr(sys, 'frozen', False) else str(SOURCE_PLUGINS / name)


def _find_first_file(candidates: list[Path]) -> str:
    for c in candidates:
        if c and c.is_file():
            return str(c)
    return ''


def _detect_maxquant_gui() -> str:
    for base in (Path(r'D:\maxquant'), Path(r'C:\Program Files')):
        if not base.is_dir():
            continue
        hits = sorted(base.rglob('MaxQuantGui.exe'), key=lambda p: str(p), reverse=True)
        for h in hits:
            if h.is_file():
                return str(h)
    return ''


def _detect_skyline_gui() -> str:
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    prog = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
    for base in (prog / 'Skyline', prog / 'Skyline-daily', local / 'Apps' / '2.0'):
        if not base.is_dir():
            continue
        for name in ('Skyline.exe', 'Skyline-daily.exe'):
            direct = base / name
            if direct.is_file():
                return str(direct)
        if base.name == '2.0':
            try:
                for exe in base.rglob('Skyline.exe'):
                    if exe.is_file():
                        return str(exe)
            except OSError:
                pass
    return ''


def _detect_prism() -> str:
    return _find_first_file([
        Path(r'D:\GraphPad\Prism 10\prism_CN.exe'),
        Path(r'D:\GraphPad\Prism 10\prism.exe'),
        Path(r'C:\Program Files\GraphPad\Prism 10\prism.exe'),
    ])


def _detect_rstudio() -> str:
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    return _find_first_file([
        local / 'Programs' / 'RStudio' / 'rstudio.exe',
        Path(r'C:\Program Files\RStudio\rstudio.exe'),
    ])


def _detect_fragpipe_gui() -> str:
    return _find_first_file([
        Path(r'D:\FragPipe-24.0\bin\FragPipe-24.0.exe'),
        Path(r'C:\Program Files\FragPipe\bin\fragpipe.exe'),
    ])


def _detect_python312_gui() -> str:
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    cand = local / 'Programs' / 'Python' / 'Python312' / 'pythonw.exe'
    if cand.is_file():
        return str(cand)
    return shutil.which('pythonw.exe') or shutil.which('python.exe') or ''


BUILTIN_TOOLS: list[dict] = [
    # --- Group 1: PASS 自研组学套件 ---
    {
        'id': 'prosearch-pass',
        'name': 'ProSearch PASS',
        'group': 'pass',
        'category': '上游搜库',
        'tagline': 'FragPipe 24.0 质谱搜库工作台 · 内置多肽组学流程',
        'icon': 'prosearch-pass',
        'repo': SUITE_REPO,
        'releasePrefix': 'ProSearch-PASS/',
        'legacyRepo': 'DianaQWQ/ProSearch-PASS',
        'private': False,
        'kind': 'pass',
        'assetPatterns': ['*ProSearch*PASS*.exe', '*ProSearch*PASS*.zip'],
        'entryGlobs': ['ProSearch*PASS*.exe', '*ProSearch*.exe'],
        'defaultLocalDir': _plugin_source('ProSearch-PASS'),
        'defaultDevDir': _plugin_source('ProSearch-PASS'),
        'devEntry': 'desktop.py',
        'devPythonCandidates': [r'.work\ui-env\Scripts\pythonw.exe', r'.work\ui-env\Scripts\python.exe', r'.venv\Scripts\pythonw.exe'],
    },
    {
        'id': 'dia-nn-pass',
        'name': 'DIA-NN PASS',
        'group': 'pass',
        'category': '上游搜库',
        'tagline': 'DIA-NN 蛋白组与五类 PTM 预测建库及并行搜库',
        'icon': 'svg:diann',
        'repo': SUITE_REPO,
        'releasePrefix': 'DIA-NN-PASS/',
        'private': False,
        'kind': 'pass',
        'assetPatterns': ['DIA-NN-PASS-*-win64-portable.zip'],
        'entryGlobs': ['DIA-NN PASS.exe'],
        'defaultLocalDir': _plugin_source('DIA-NN-PASS'),
        'defaultDevDir': _plugin_source('DIA-NN-PASS'),
        'devEntry': 'desktop.py',
        'devPythonCandidates': [r'.venv\Scripts\pythonw.exe', r'.venv\Scripts\python.exe'],
    },
    {
        'id': 'prm-pass',
        'name': 'PRM PASS',
        'group': 'pass',
        'category': '靶向定量',
        'tagline': 'Bruker prm-PASEF 靶向定量与 Skyline 峰积分复核',
        'icon': 'prm-pass',
        'repo': SUITE_REPO,
        'releasePrefix': 'PrmWorkbench/',
        'legacyRepo': 'DianaQWQ/PrmWorkbench',
        'private': False,
        'kind': 'pass',
        'usesSharedPython': True,
        'assetPatterns': ['*PRM*PASS*.zip', '*PRM*PASS*.exe', '*PrmWorkbench*.zip', '*PrmWorkbench*.exe'],
        'entryGlobs': ['PRM-PASS*.exe', 'PRM PASS*.exe', '*PRM*.exe'],
        'defaultLocalDir': _plugin_source('PrmWorkbench'),
        'defaultDevDir': _plugin_source('PrmWorkbench'),
        'devEntry': 'desktop.py',
        'devPythonCandidates': [r'.venv\Scripts\pythonw.exe', r'.venv\Scripts\python.exe'],
    },
    {
        'id': 'proms-pass',
        'name': 'ProMS PASS',
        'group': 'pass',
        'category': '下游分析',
        'tagline': '蛋白组与乙酰化组预处理、差异统计与科研绘图',
        'icon': 'svg:proms',
        'repo': SUITE_REPO,
        'releasePrefix': 'ProMS-PASS/',
        'legacyRepo': 'DianaQWQ/ProMS-PASS',
        'private': False,
        'kind': 'pass',
        'assetPatterns': ['*ProMS*PASS*portable*.zip', '*ProMS*PASS*.zip', '*ProMS*PASS*.exe'],
        'entryGlobs': ['ProMS PASS/ProMS PASS*.exe', 'ProMS PASS*.exe', 'ProMS-PASS*.exe'],
        'defaultLocalDir': _plugin_source('ProMS-PASS'),
        'defaultDevDir': _plugin_source('ProMS-PASS'),
        'devModule': 'app.desktop',
        'devPythonCandidates': [r'.venv\Scripts\pythonw.exe', r'.venv\Scripts\python.exe'],
    },
    {
        'id': 'spectronaut-pass',
        'name': 'Report PASS',
        'group': 'pass',
        'category': 'DIA 下游分析',
        'tagline': 'DIA-NN / Spectronaut 双源分析 · 质控、差异、富集、Cytoscape PPI 与 V12 客户报告',
        'icon': 'svg:spectronaut',
        'repo': SUITE_REPO,
        'releasePrefix': 'Spectronaut-PASS/',
        'private': False,
        'kind': 'pass',
        'usesSharedPython': True,
        'assetPatterns': ['*Spectronaut*.zip', '*Spectronaut*.exe'],
        'entryGlobs': ['启动ReportPASS.cmd', '*Spectronaut*.exe', '启动SpectronautPASS.cmd', '启动分析器.cmd'],
        'defaultLocalDir': _plugin_source('Spectronaut-PASS'),
        'defaultDevDir': _plugin_source('Spectronaut-PASS'),
        'devEntry': 'desktop.py',
        'devPythonCandidates': [r'.venv\Scripts\pythonw.exe'],
        'preferPython312Gui': True,
    },
    # --- Group 2: 常用外部组学桌面软件 ---
    {
        'id': 'fragpipe-gui',
        'name': 'FragPipe',
        'group': 'external',
        'category': '搜库引擎',
        'tagline': 'Nesvilab FragPipe 24.0 图形界面（MSFragger / IonQuant）',
        'icon': 'fragpipe',
        'repo': '',
        'kind': 'external',
        'detectExe': _detect_fragpipe_gui,
    },
    {
        'id': 'maxquant-gui',
        'name': 'MaxQuant',
        'group': 'external',
        'category': '定量搜库',
        'tagline': 'MaxQuant 蛋白质组学与修饰定量搜库软件',
        'icon': 'maxquant',
        'repo': '',
        'kind': 'external',
        'detectExe': _detect_maxquant_gui,
    },
    {
        'id': 'skyline-gui',
        'name': 'Skyline',
        'group': 'external',
        'category': '靶向质谱',
        'tagline': 'MacCoss Lab Skyline 靶向质谱峰提取与可视化分析',
        'icon': 'skyline',
        'repo': '',
        'kind': 'external',
        'detectExe': _detect_skyline_gui,
    },
    {
        'id': 'graphpad-prism',
        'name': 'GraphPad Prism',
        'group': 'external',
        'category': '统计绘图',
        'tagline': '生物医学统计检验与科研论文图表绘制',
        'icon': 'prism',
        'repo': '',
        'kind': 'external',
        'detectExe': _detect_prism,
    },
    {
        'id': 'rstudio',
        'name': 'RStudio',
        'group': 'external',
        'category': 'R 环境',
        'tagline': 'R 语言生信分析、富集与自定义脚本开发环境',
        'icon': 'rstudio',
        'repo': '',
        'kind': 'external',
        'detectExe': _detect_rstudio,
    },
]

SPEC_BY_ID: dict[str, dict] = {spec['id']: spec for spec in BUILTIN_TOOLS}


def extract_version_label(name: str) -> str:
    match = re.search(r'(v?\d{4}\.\d{2}\.\d{2}(?:\.\d+)?|v?\d+\.\d+(?:\.\d+)*)', name, re.IGNORECASE)
    return match.group(1) if match else name


def find_entry_in_dir(root: Path, entry_globs: list[str]) -> Path | None:
    if not root.is_dir():
        return None
    for pattern in entry_globs:
        matches = sorted(
            (p for p in root.glob(pattern) if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0]
    for pattern in entry_globs:
        leaf = pattern.split('/')[-1]
        for child in sorted(root.iterdir()):
            if child.is_dir():
                matches = sorted(
                    (p for p in child.glob(leaf) if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if matches:
                    return matches[0]
    return None


def scan_managed_versions(modules_root: Path, spec: dict) -> dict:
    mod_dir = modules_root / spec['id']
    releases_dir = mod_dir / 'releases'
    current_file = mod_dir / 'current.txt'
    current = current_file.read_text(encoding='utf-8').strip() if current_file.is_file() else ''
    versions = []
    if releases_dir.is_dir():
        for folder in sorted(releases_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not folder.is_dir():
                continue
            meta = {}
            meta_file = folder / 'release-meta.json'
            if meta_file.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    pass
            entry = None
            if meta.get('entry'):
                cand = folder / meta['entry']
                if cand.is_file():
                    entry = cand
            if entry is None:
                entry = find_entry_in_dir(folder, spec.get('entryGlobs', []))
            versions.append({
                'version': folder.name,
                'path': str(folder),
                'entry': str(entry) if entry else '',
                'installedAt': meta.get('installed_at', ''),
                'sha256': meta.get('sha256', ''),
                'asset': meta.get('asset', ''),
                'active': folder.name == current,
            })
    if not current and versions:
        current = versions[0]['version']
        versions[0]['active'] = True
    return {'current': current, 'versions': versions}


def scan_local_installation(spec: dict, local_dir_str: str) -> dict:
    if not local_dir_str:
        return {'found': False, 'current': '', 'entry': '', 'versions': [], 'supportsSwitch': False}
    root = Path(local_dir_str).expanduser()
    if root.is_file():
        return {
            'found': True,
            'current': extract_version_label(root.stem),
            'entry': str(root),
            'versions': [{'version': extract_version_label(root.stem), 'path': str(root.parent), 'entry': str(root), 'active': True}],
            'supportsSwitch': False,
        }
    if not root.is_dir():
        return {'found': False, 'current': '', 'entry': '', 'versions': [], 'supportsSwitch': False}

    # Layout 1: current-release.txt + releases/<ver>/ (ProMS PASS)
    releases_dir = root / 'releases'
    current_file = root / 'current-release.txt'
    if releases_dir.is_dir():
        current = current_file.read_text(encoding='utf-8').strip() if current_file.is_file() else ''
        versions = []
        for folder in sorted(releases_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if not folder.is_dir():
                continue
            entry = find_entry_in_dir(folder, spec.get('entryGlobs', []))
            if entry:
                versions.append({
                    'version': folder.name,
                    'path': str(folder),
                    'entry': str(entry),
                    'active': folder.name == current,
                })
        active_item = next((v for v in versions if v['active']), versions[0] if versions else None)
        if active_item:
            return {
                'found': True,
                'current': active_item['version'],
                'entry': active_item['entry'],
                'versions': versions,
                'supportsSwitch': True,
            }

    # Layout 2: dist/ or root-level versioned executables (ProSearch PASS / PRM PASS / Spectronaut PASS)
    search_dirs = [root / 'dist', root] if (root / 'dist').is_dir() else [root]
    found_entries: list[Path] = []
    seen = set()
    for sdir in search_dirs:
        for pat in spec.get('entryGlobs', []):
            leaf = pat.split('/')[-1]
            for exe in sorted(sdir.glob(leaf), key=lambda p: p.stat().st_mtime, reverse=True):
                key = str(exe).lower()
                if exe.is_file() and key not in seen:
                    seen.add(key)
                    found_entries.append(exe)
    if found_entries:
        # Sort versioned exes highest version first if possible, else mtime
        versions = [
            {
                'version': extract_version_label(exe.stem) if exe.suffix.lower() == '.exe' else '本地版',
                'path': str(exe.parent),
                'entry': str(exe),
                'active': i == 0,
            }
            for i, exe in enumerate(found_entries[:12])
        ]
        return {
            'found': True,
            'current': versions[0]['version'],
            'entry': versions[0]['entry'],
            'versions': versions,
            'supportsSwitch': False,
        }
    return {'found': False, 'current': '', 'entry': '', 'versions': [], 'supportsSwitch': False}


def detect_dev_installation(spec: dict, dev_dir_str: str) -> dict:
    if not dev_dir_str:
        return {'found': False, 'python': '', 'entry': '', 'detail': '未设置本地源码目录'}
    root = Path(dev_dir_str).expanduser()
    if not root.is_dir():
        return {'found': False, 'python': '', 'entry': '', 'detail': f'目录不存在：{root}'}
    entry_ok = False
    entry_desc = ''
    if spec.get('devEntry'):
        ep = root / spec['devEntry']
        entry_ok = ep.is_file()
        entry_desc = str(ep)
    elif spec.get('devModule'):
        mod_path = root / Path(*spec['devModule'].split('.')).with_suffix('.py')
        entry_ok = mod_path.is_file()
        entry_desc = f'-m {spec["devModule"]}'
    py = ''
    for rel in spec.get('devPythonCandidates', ()):
        cand = root / rel
        if cand.is_file():
            py = str(cand)
            break
    if not py and spec.get('preferPython312Gui'):
        py = _detect_python312_gui()
    if not entry_ok:
        return {'found': False, 'python': py, 'entry': '', 'detail': f'未找到入口文件（{entry_desc}）'}
    return {
        'found': True,
        'python': py,
        'entry': entry_desc,
        'detail': f'源码就绪 · {Path(py).name if py else "默认 Python"}',
    }


def match_release_asset(assets: list[dict], patterns: list[str], *, allow_fallback: bool = True) -> tuple[dict | None, dict | None]:
    chosen = None
    for pat in patterns:
        pat_low = pat.lower()
        for asset in assets:
            name = asset.get('name', '')
            low = name.lower()
            if low.endswith(('.sha256', '.json', '.txt')):
                continue
            if fnmatch.fnmatch(low, pat_low):
                chosen = asset
                break
        if chosen:
            break
    if not chosen and allow_fallback:
        for ext in ('.zip', '.exe'):
            for asset in assets:
                if asset.get('name', '').lower().endswith(ext):
                    chosen = asset
                    break
            if chosen:
                break
    sha_asset = None
    if chosen:
        expected_sha = (chosen['name'] + '.sha256').lower()
        for asset in assets:
            low = asset.get('name', '').lower()
            if low == expected_sha or low in ('sha256sums.txt', 'sha256.txt'):
                sha_asset = asset
                break
    return chosen, sha_asset
