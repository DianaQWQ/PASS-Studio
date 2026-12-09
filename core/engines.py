from __future__ import annotations

import os
import shutil
from pathlib import Path


ENGINE_META = [
    {
        'id': 'fragpipe',
        'name': 'FragPipe',
        'kind': 'dir',
        'envVar': 'PASS_FRAGPIPE_DIR',
        'placeholder': r'例如 D:\FragPipe-24.0',
        'description': '供 ProSearch PASS 搜库工作台调用（需含 lib/fragpipe-*.jar 与 Java）',
    },
    {
        'id': 'maxquant',
        'name': 'MaxQuant',
        'kind': 'dir',
        'envVar': 'PASS_MAXQUANT_DIR',
        'placeholder': r'例如 D:\maxquant\MaxQuant_v2.8.1.0',
        'description': '供 ProSearch PASS 后续搜库与 ProMS PASS 原始表整理共享',
    },
    {
        'id': 'skyline',
        'name': 'SkylineCmd',
        'kind': 'file',
        'envVar': 'PASS_SKYLINE_EXE',
        'fileTypes': ('Skyline 可执行文件 (*.exe)',),
        'placeholder': r'例如 SkylineCmd.exe 或 Skyline 安装目录',
        'description': '供 PRM PASS 靶向定量调用（支持 Skyline / Skyline-daily）',
    },
    {
        'id': 'fasta',
        'name': 'FASTA 数据库目录',
        'kind': 'dir',
        'envVar': 'PASS_FASTA_DIR',
        'placeholder': r'例如 D:\FASTA',
        'description': '公共蛋白序列库目录，打开各模块选择 FASTA 时自动定位到此位置',
    },
    {
        'id': 'rscript',
        'name': 'Rscript（可选）',
        'kind': 'file',
        'envVar': 'PASS_R_EXE',
        'fileTypes': ('Rscript 可执行文件 (*.exe)',),
        'placeholder': r'留空时使用 ProMS PASS 内置或系统 R',
        'description': '供 ProMS PASS 富集分析与科研绘图扩展使用',
    },
]


def _find_fragpipe_root(raw: str) -> tuple[Path | None, str]:
    if not raw:
        return None, '未配置 FragPipe 目录'
    p = Path(raw).expanduser()
    if p.is_file():
        p = p.parent
    if p.name.lower() == 'bin':
        p = p.parent
    if not p.is_dir():
        return None, '目录不存在'
    jars = sorted(j.stem.removeprefix('fragpipe-') for j in (p / 'lib').glob('fragpipe-*.jar')) if (p / 'lib').is_dir() else []
    if not jars:
        return None, '未找到 lib/fragpipe-*.jar'
    java_ok = any((p / rel).is_file() for rel in ('jre/bin/java.exe', 'bin/java.exe', 'java/bin/java.exe')) or bool(shutil.which('java.exe'))
    if not java_ok:
        return None, f'找到 FragPipe {"/".join(jars)}，但未检测到 Java'
    return p, f'FragPipe {" / ".join(jars)} 已就绪'


def _find_maxquant_root(raw: str) -> tuple[Path | None, str]:
    if not raw:
        return None, '未配置 MaxQuant 目录'
    p = Path(raw).expanduser()
    if p.is_file():
        p = p.parent
    if not p.is_dir():
        return None, '目录不存在'
    candidates = [p, *(c for c in p.iterdir() if c.is_dir())]
    for cand in candidates:
        for rel in ('bin/MaxQuantCmd.exe', 'MaxQuantCmd.exe', 'MaxQuant.exe', 'MaxQuantGui.exe'):
            if (cand / rel).is_file():
                return cand, f'{cand.name} 已就绪'
    return None, '目录中未找到 MaxQuantCmd.exe / MaxQuant.exe'


def _find_skyline_exe(raw: str) -> tuple[Path | None, str]:
    if not raw:
        return None, '未配置 SkylineCmd.exe'
    p = Path(raw).expanduser()
    if p.is_file() and p.suffix.lower() == '.exe':
        return p, f'{p.name} 已就绪'
    if p.is_dir():
        for name in ('SkylineCmd.exe', 'Skyline-dailyCmd.exe', 'Skyline.exe'):
            cand = p / name
            if cand.is_file():
                return cand, f'{cand.name} 已就绪'
        # Shallow search inside dir
        for exe in p.rglob('Skyline*Cmd.exe'):
            if exe.is_file():
                return exe, f'{exe.name} 已就绪'
    return None, '未找到 SkylineCmd.exe'


def _inspect_fasta_dir(raw: str) -> tuple[Path | None, str]:
    if not raw:
        return None, '未配置公共 FASTA 目录'
    p = Path(raw).expanduser()
    if not p.is_dir():
        return None, '目录不存在'
    exts = {'.fasta', '.fa', '.fas', '.faa'}
    count = 0
    for f in p.rglob('*'):
        if f.is_file() and f.suffix.lower() in exts:
            count += 1
            if count >= 200:
                break
    return p, f'目录可用 · 发现 {count}{"+" if count >= 200 else ""} 个 FASTA 文件' if count else '目录存在（当前无 .fasta 文件）'


def _r_version_label(exe: Path) -> str:
    for parent in exe.parents:
        if parent.name.lower().startswith('r-'):
            return parent.name
    return exe.name


def _inspect_rscript(raw: str) -> tuple[Path | None, str]:
    if not raw:
        which = shutil.which('Rscript.exe')
        if which:
            p = Path(which)
            return p, f'系统 PATH：{_r_version_label(p)}'
        return None, '未配置（ProMS PASS 可使用内置 R）'
    p = Path(raw).expanduser()
    if p.is_file() and p.name.lower() == 'rscript.exe':
        return p, f'已就绪：{_r_version_label(p)}'
    if p.is_dir():
        for rel in ('bin/x64/Rscript.exe', 'bin/Rscript.exe', 'Rscript.exe'):
            cand = p / rel
            if cand.is_file():
                return cand, f'已就绪：{_r_version_label(cand)}'
    return None, '未找到 Rscript.exe'


def auto_detect_engines() -> dict[str, str]:
    detected: dict[str, str] = {'fragpipe': '', 'maxquant': '', 'skyline': '', 'fasta': '', 'rscript': ''}
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    prog = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))

    # FragPipe
    for base in (Path('D:/'), prog, local / 'Programs', local):
        if not base.is_dir():
            continue
        for cand in sorted(base.glob('FragPipe*'), reverse=True):
            root, _ = _find_fragpipe_root(str(cand))
            if root:
                detected['fragpipe'] = str(root)
                break
        if detected['fragpipe']:
            break

    # MaxQuant
    for base in (Path(r'D:\maxquant'), Path('D:/'), prog):
        if not base.is_dir():
            continue
        for cand in sorted(base.glob('MaxQuant*'), reverse=True):
            root, _ = _find_maxquant_root(str(cand))
            if root:
                detected['maxquant'] = str(root)
                break
        if detected['maxquant']:
            break

    # SkylineCmd
    sky_candidates = [prog / 'Skyline', prog / 'Skyline-daily', local / 'Apps' / '2.0']
    for base in sky_candidates:
        if not base.is_dir():
            continue
        for name in ('SkylineCmd.exe', 'Skyline-dailyCmd.exe'):
            if (base / name).is_file():
                detected['skyline'] = str(base / name)
                break
        if not detected['skyline'] and base.name == '2.0':
            try:
                for exe in base.rglob('Skyline*Cmd.exe'):
                    if exe.is_file():
                        detected['skyline'] = str(exe)
                        break
            except OSError:
                pass
        if detected['skyline']:
            break

    # FASTA
    for cand in (Path(r'D:\FASTA'), Path(r'D:\FragPipe-24.0\databases')):
        if cand.is_dir():
            detected['fasta'] = str(cand)
            break

    # Rscript
    r_root = prog / 'R'
    if r_root.is_dir():
        for ver in sorted(r_root.glob('R-*'), reverse=True):
            cand = ver / 'bin' / 'x64' / 'Rscript.exe'
            if cand.is_file():
                detected['rscript'] = str(cand)
                break
    if not detected['rscript']:
        which = shutil.which('Rscript.exe')
        if which:
            detected['rscript'] = which

    return detected


def inspect_all_engines(config: dict[str, str]) -> list[dict]:
    checkers = {
        'fragpipe': _find_fragpipe_root,
        'maxquant': _find_maxquant_root,
        'skyline': _find_skyline_exe,
        'fasta': _inspect_fasta_dir,
        'rscript': _inspect_rscript,
    }
    results = []
    for meta in ENGINE_META:
        eid = meta['id']
        raw = (config.get(eid) or '').strip()
        resolved, detail = checkers[eid](raw)
        results.append({
            **meta,
            'path': raw,
            'resolved': str(resolved) if resolved else '',
            'ready': resolved is not None,
            'detail': detail,
        })
    return results
