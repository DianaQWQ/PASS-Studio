from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import json
import os
import re
import sqlite3
import stat
import sys
import threading
from collections import deque
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from preset_library import PresetLibrary, builtin_presets, preset_summaries
from prm_targets import PRM_COLUMNS, preview_prm, write_prm_csv
from prosearch import (APP_NAME, DATA_TYPES, DEFAULT_PRESET, FragPipeProcess, Job,
                       JobError, Sample, checked_output_parent, cli, detect_installation, find_installation, java_launcher,
                       prepare_job, read_manifest, state_folder, write_json)
from recycle_bin import recycle


VERSION = '0.4.7'
ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / 'frontend'
PATH_FIELDS = {
    'installation': (), 'workflow': ('FragPipe 工作流 (*.workflow)',),
    'fasta': ('蛋白 FASTA (*.fasta;*.fa;*.fas;*.faa)',), 'output_parent': (),
    'tools': (), 'python': ('可执行文件 (*.exe)',), 'diann': ('可执行文件 (*.exe)',),
    'manifest': ('FragPipe 样本清单 (*.fp-manifest;*.tsv)',),
    'raw': ('质谱文件 (*.raw;*.mzML;*.mzXML;*.mgf;*.wiff;*.wiff2)',), 'bruker': (),
    'prm_target': ('Excel 工作簿 (*.xlsx)', '制表符分隔文件 (*.tsv)', 'CSV 文件 (*.csv)'),
    'prm_report': ('FragPipe 离子报告 (*.tsv)',),
}
JOB_SETTING_FIELDS = ('installation', 'preset', 'workflow', 'fasta', 'output_parent', 'tools', 'python', 'diann',
                      'threads', 'ram')
SETTING_FIELDS = (*JOB_SETTING_FIELDS, 'prm_report')
RUNNING = ('preparing', 'running')
FINISHED = {'complete', 'failed', 'cancelled', 'dry_run_finished', 'review_outputs'}
RUN_NAME = re.compile(r'fragpipe-\d{8}-\d{6}-[a-z0-9_]{8}')
PRESET_ERRORS = (OSError, ValueError, sqlite3.Error)


def preset_catalog(presets):
    selected = presets.get(DEFAULT_PRESET)
    visible_default = {key: value for key, value in selected.items() if key != 'output_parent'} if selected else None
    return {
        'presets': preset_summaries(presets),
        'can_restore_builtin': visible_default != builtin_presets()[DEFAULT_PRESET],
    }


def read_json_dict(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def check_run_tree(folder):
    pending = [folder]
    while pending:
        path = pending.pop()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('任务目录含有链接或联接点，无法安全移入回收站。')
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())


def _hex_to_colorref(value: str | None) -> int | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip('#')
    if len(text) == 3:
        text = ''.join(ch * 2 for ch in text)
    if len(text) != 6:
        return None
    try:
        r = int(text[0:2], 16)
        g = int(text[2:4], 16)
        b = int(text[4:6], 16)
    except ValueError:
        return None
    return (b << 16) | (g << 8) | r


def _apply_dwm_chrome(window, payload: dict) -> None:
    if sys.platform != 'win32' or window is None:
        return
    try:
        native = getattr(window, 'native', None)
        if native is None:
            return
        handle = getattr(native, 'Handle', None)
        if handle is None:
            return
        hwnd = handle.ToInt64() if hasattr(handle, 'ToInt64') else int(handle)
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        dark = 1 if payload.get('variant') == 'dark' else 0
        window_handle = ctypes.c_void_p(hwnd)
        mode = ctypes.c_int(dark)
        # Older Windows 10 builds used attribute 19.
        if dwmapi.DwmSetWindowAttribute(window_handle, 20, ctypes.byref(mode), ctypes.sizeof(mode)) != 0:
            dwmapi.DwmSetWindowAttribute(window_handle, 19, ctypes.byref(mode), ctypes.sizeof(mode))
        # DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND (2)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4
        )
        caption = _hex_to_colorref(payload.get('background'))
        if caption is not None:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 35, ctypes.byref(ctypes.c_uint32(caption)), 4
            )
        text_color = _hex_to_colorref(payload.get('foreground'))
        if text_color is not None:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 36, ctypes.byref(ctypes.c_uint32(text_color)), 4
            )
        border = _hex_to_colorref(payload.get('border'))
        if border is not None:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 34, ctypes.byref(ctypes.c_uint32(border)), 4
            )
        # Refresh the non-client frame after changing the DWM attributes.
        hwnd_unchanged = 0x0001 | 0x0002 | 0x0004 | 0x0010  # size, position, z-order, activation
        ctypes.windll.user32.SetWindowPos(window_handle, None, 0, 0, 0, 0,
                                           hwnd_unchanged | 0x0020 | 0x4000)  # FRAMECHANGED, ASYNCWINDOWPOS
    except Exception:
        pass


def _read_studio_appearance() -> tuple[bool, dict]:
    app_file = (os.environ.get('PASS_APPEARANCE_FILE') or '').strip()
    env_theme = (os.environ.get('PASS_THEME') or '').strip().lower()
    studio_home = (os.environ.get('PASS_STUDIO_HOME') or '').strip()
    managed = bool(app_file or studio_home or env_theme in ('light', 'dark'))
    if app_file:
        shared = read_json_dict(Path(app_file).expanduser())
        if shared:
            return True, {key: value for key, value in shared.items()
                          if key not in ('sidebarWidth', 'sidebarCollapsed', 'overrideStudio')}
    return managed, {'mode': env_theme} if env_theme in ('light', 'dark') else {}


def _initial_chrome(appearance: dict) -> dict:
    mode = appearance.get('mode')
    if mode not in ('light', 'dark'):
        mode = 'light'
        if sys.platform == 'win32':
            import winreg

            # WebView follows the application theme. Windows can use a different shell theme.
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                    if winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] == 0:
                        mode = 'dark'
            except OSError:
                pass
    theme = appearance.get(f'{mode}Theme')
    theme = theme if isinstance(theme, dict) else {}
    surface = theme.get('surface')
    return {'variant': mode, 'background': surface if _hex_to_colorref(surface) is not None else
            ('#181818' if mode == 'dark' else '#ffffff')}


class DesktopApi:
    def __init__(self, home: Path):
        self._home = home
        self._presets = PresetLibrary(home)
        self._window = None
        self._lock = threading.Lock()
        self._job = None
        self._runner = None
        self._worker = None
        self._sequence = 0
        self._lines = deque(maxlen=4000)
        self._last_chrome = _initial_chrome(self._effective_appearance()[0])
        self._prm_preview = None

    def _load_appearance(self) -> dict:
        return read_json_dict(self._home / 'appearance.json')

    def _effective_appearance(self) -> tuple[dict, dict]:
        local = self._load_appearance()
        managed, shared = _read_studio_appearance()
        override = bool(local.get('overrideStudio'))
        context = {'managed': managed, 'following': managed and not override,
                   'fragpipeEnv': (os.environ.get('PASS_FRAGPIPE_DIR') or '').strip(),
                   'fastaEnv': (os.environ.get('PASS_FASTA_DIR') or '').strip()}
        if context['following']:
            layout = {key: local[key] for key in ('sidebarWidth', 'sidebarCollapsed') if key in local}
            return {**shared, **layout, 'overrideStudio': False}, context
        return {**local, 'overrideStudio': override}, context

    def get_studio_appearance(self):
        managed, appearance = _read_studio_appearance()
        return {'managed': managed, 'appearance': appearance}

    def initialize(self):
        settings = dict.fromkeys(SETTING_FIELDS, '')
        detected_installation = detect_installation()
        settings['installation'] = detected_installation
        preset_error = ''
        try:
            presets = self._presets.entries()
        except PRESET_ERRORS as exc:
            presets, preset_error = builtin_presets(), str(exc)
        saved = read_json_dict(self._home / 'settings.json')
        settings.update({key: saved[key] for key in settings if isinstance(saved.get(key), str)})
        if detected_installation:
            try:
                find_installation(settings['installation'])
            except JobError:
                settings['installation'] = detected_installation
        if 'preset' not in saved and not settings['workflow'] and DEFAULT_PRESET in presets:
            settings['preset'] = DEFAULT_PRESET
        elif settings['preset'] not in presets:
            settings['preset'] = ''
        if (selected := presets.get(settings['preset'])) and 'fasta' not in saved:
            settings['fasta'] = selected['fasta']
        legacy_roots = [preset.get('output_parent') for preset in presets.values()]
        try:
            with self._lock:
                self._remember_run_roots(*legacy_roots)
        except (OSError, ValueError) as exc:
            preset_error = preset_error or f'无法登记旧预设中的结果目录：{exc}'
        appearance, studio_context = self._effective_appearance()
        return {
            'settings': settings,
            'appearance': appearance,
            'studioContext': studio_context,
            'sampleTypes': DATA_TYPES,
            'version': VERSION,
            'preset_error': preset_error,
            **preset_catalog(presets),
        }

    def list_presets(self):
        try:
            return preset_catalog(self._presets.entries())
        except PRESET_ERRORS as exc:
            return {'error': str(exc)}

    def save_preset(self, key, data):
        try:
            key, presets = self._presets.save(key, data)
            return {'id': key, **preset_catalog(presets)}
        except PRESET_ERRORS as exc:
            return {'error': str(exc)}

    def delete_preset(self, key):
        try:
            return preset_catalog(self._presets.delete(key))
        except PRESET_ERRORS as exc:
            return {'error': str(exc)}

    def restore_builtin_preset(self):
        try:
            return {'id': DEFAULT_PRESET, **preset_catalog(self._presets.restore_builtin())}
        except PRESET_ERRORS as exc:
            return {'error': str(exc)}

    def save(self, settings):
        try:
            with self._lock:
                self._home.mkdir(parents=True, exist_ok=True)
                path = self._home / 'settings.json'
                previous = read_json_dict(path).get('output_parent')
                selection = settings.get('output_parent')
                if previous != selection:
                    self._remember_run_roots(previous, selection)
                write_json(path, {key: settings.get(key, '') for key in SETTING_FIELDS})
        except (OSError, ValueError) as exc:
            return {'error': str(exc)}
        return {}

    def save_appearance(self, appearance):
        if not isinstance(appearance, dict):
            return {'error': '无效的外观配置。'}
        try:
            with self._lock:
                self._home.mkdir(parents=True, exist_ok=True)
                managed, _ = _read_studio_appearance()
                if managed and not appearance.get('overrideStudio'):
                    local = self._load_appearance()
                    layout = {key: appearance[key] for key in ('sidebarWidth', 'sidebarCollapsed') if key in appearance}
                    appearance = {**local, **layout, 'overrideStudio': False}
                write_json(self._home / 'appearance.json', appearance)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def apply_appearance(self, payload):
        if isinstance(payload, dict):
            self._last_chrome = dict(payload)
            _apply_dwm_chrome(self._window, payload)
        return {}

    def _sync_window_chrome(self):
        _apply_dwm_chrome(self._window, self._last_chrome)

    def inspect_engine(self, installation):
        if not installation:
            return {'ready': False, 'label': '未选择安装目录'}
        try:
            path = find_installation(installation)
            java_launcher(path)
        except JobError as exc:
            return {'ready': False, 'label': str(exc)}
        versions = sorted(p.stem.removeprefix('fragpipe-') for p in (path / 'lib').glob('fragpipe-*.jar'))
        return {'ready': True, 'label': 'FragPipe ' + ' / '.join(versions)}

    def list_runs(self, output_parent='', limit=24):
        target = Path(output_parent).expanduser() if output_parent else (self._home / 'runs')
        runs = []
        try:
            if not target.is_dir():
                return {'runs': []}
            candidates = sorted(
                (p for p in target.iterdir() if p.is_dir() and p.name.startswith('fragpipe-')),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:limit]
            for folder in candidates:
                meta = read_json_dict(folder / 'job.json')
                if meta.get('engine') != 'FragPipe':
                    continue
                manifest_path = folder / 'inputs' / 'run.fp-manifest'
                sample_count = 0
                try:
                    if manifest_path.is_file():
                        sample_count = sum(1 for ln in manifest_path.read_text(encoding='utf-8').splitlines() if ln.strip())
                except OSError:
                    pass
                runs.append({
                    'folder': str(folder),
                    'name': folder.name,
                    'status': meta.get('status', 'unknown'),
                    'dry_run': bool(meta.get('dry_run', False)),
                    'created_at': meta.get('created_at', ''),
                    'finished_at': meta.get('finished_at', ''),
                    'workflow_preset': meta.get('workflow_preset') or '',
                    'workflow_preset_title': meta.get('workflow_preset_title') or '',
                    'workflow_original': meta.get('workflow_original') or '',
                    'fasta': meta.get('fasta') or '',
                    'reports': meta.get('reports') if isinstance(meta.get('reports'), list) else [],
                    'error': meta.get('error') or '',
                    'exit_code': meta.get('exit_code'),
                    'sample_count': sample_count,
                })
        except OSError:
            return {'runs': []}
        return {'runs': runs}

    def _history_roots(self, current=''):
        settings = read_json_dict(self._home / 'settings.json')
        history = read_json_dict(self._home / 'run_roots.json').get('folders', [])
        roots = [str(self._home / 'runs'), settings.get('output_parent'), current]
        if isinstance(history, list):
            roots.extend(history)
        return {Path(root).expanduser().resolve() for root in roots if isinstance(root, str) and root.strip()}

    def _remember_run_roots(self, *roots):
        additions = [str(Path(root).expanduser().resolve()) for root in roots
                     if isinstance(root, (str, Path)) and str(root).strip()]
        if not additions:
            return
        path = self._home / 'run_roots.json'
        saved = read_json_dict(path).get('folders', [])
        saved = [value for value in saved if isinstance(value, str)] if isinstance(saved, list) else []
        merged = list(dict.fromkeys([*saved, *additions]))
        if merged != saved:
            self._home.mkdir(parents=True, exist_ok=True)
            write_json(path, {'folders': merged})

    def list_history(self, output_parent=None):
        if output_parent is None:
            output_parent = read_json_dict(self._home / 'settings.json').get('output_parent', '')
        root = Path(output_parent).expanduser().resolve() if output_parent else None
        runs = self.list_runs(str(root), limit=None)['runs'] if root else []
        runs.sort(key=lambda run: (run['created_at'] or '', run['name']), reverse=True)
        folders = sorted(map(str, self._history_roots(output_parent)), key=str.casefold)
        return {'runs': runs, 'folders': folders, 'selected_folder': str(root) if root else ''}

    def recycle_run(self, folder):
        try:
            chosen = Path(folder).expanduser()
            base = chosen.resolve()
            with self._lock:
                if self._job and self._job['status'] in RUNNING:
                    raise ValueError('请等待当前搜库任务结束后再删除。')
                if (not chosen.is_absolute() or chosen != base or not RUN_NAME.fullmatch(base.name)
                        or base.parent not in self._history_roots()):
                    raise ValueError('只能删除已登记的 ProSearch PASS 任务目录。')
                meta = read_json_dict(base / 'job.json')
                command = meta.get('command')
                workdir = command[command.index('--workdir') + 1:] if isinstance(command, list) and '--workdir' in command else []
                if (meta.get('engine') != 'FragPipe' or meta.get('status') not in FINISHED
                        or workdir[:1] != [str(base / 'output')]):
                    raise ValueError('只能删除已结束且目录归属可核验的 FragPipe 任务。')
                check_run_tree(base)
                known_runs = (run for root in self._history_roots()
                              for run in self.list_runs(str(root), limit=None)['runs'])
                for run in known_runs:
                    manifest = Path(run['folder']) / 'inputs' / 'run.fp-manifest'
                    lines = manifest.read_text(encoding='utf-8').splitlines() if manifest.is_file() else []
                    raw_inputs = (line.split('\t', 1)[0] for line in lines)
                    if any(source and Path(source).is_absolute() and Path(source).resolve().is_relative_to(base)
                           for source in (*raw_inputs, run['fasta'], run['workflow_original'])):
                        raise ValueError(f'结果目录内的文件仍被任务「{run["name"]}」用作输入。')
                recycle(base)
                if self._job and self._job.get('folder') == str(base):
                    self._job = None
                    self._lines.clear()
                if self._prm_preview and any(path.resolve().is_relative_to(base) for path in self._prm_preview.inputs):
                    self._prm_preview = None
        except (OSError, ValueError) as exc:
            return {'error': str(exc)}
        return {'recycled': True}

    def open_run(self, folder, report=''):
        try:
            base = Path(folder).expanduser().resolve()
            if not (base / 'job.json').is_file():
                return {'error': '无效的任务目录。'}
            if report:
                output_dir = (base / 'output').resolve()
                target = (output_dir / report).resolve()
                if output_dir not in target.parents or not target.is_file():
                    return {'error': '报告不存在。'}
            else:
                target = base
            os.startfile(target)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def read_run_log(self, folder):
        try:
            base = Path(folder).expanduser().resolve()
            if not (base / 'job.json').is_file():
                return {'error': '无效的任务目录。'}
            log_path = base / 'fragpipe.log'
            if not log_path.is_file():
                return {'lines': []}
            lines = log_path.read_text(encoding='utf-8', errors='replace').splitlines()
            return {'lines': lines[-1200:]}
        except OSError as exc:
            return {'error': str(exc)}

    def browse(self, kind, value):
        import webview

        types = PATH_FIELDS[kind]
        if not value and kind in ('fasta', 'installation'):
            key = 'PASS_FASTA_DIR' if kind == 'fasta' else 'PASS_FRAGPIPE_DIR'
            value = (os.environ.get(key) or '').strip()
        candidate = Path(value).expanduser() if value else None
        directory = (candidate if candidate.is_dir() else candidate.parent) if candidate else None
        options = {'allow_multiple': kind == 'raw'}
        if directory and directory.is_dir():
            options['directory'] = str(directory)
        if types:
            options['file_types'] = (*types, '所有文件 (*.*)')
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN if types else webview.FileDialog.FOLDER,
                                                 **options) or ()
        if isinstance(chosen, str):
            chosen = (chosen,)
        try:
            if kind == 'manifest' and chosen:
                samples = read_manifest(Path(chosen[0]))
                if not samples:
                    raise JobError('样品清单为空。')
                return {'samples': [asdict(sample) for sample in samples]}
            if kind in ('raw', 'bruker'):
                samples = []
                for name in chosen:
                    file = Path(name)
                    if kind == 'bruker' and file.suffix.lower() != '.d':
                        raise JobError('请选择以 .d 结尾的单个 Bruker 样品目录。')
                    sample = Sample(str(file), file.stem, '1').checked(file.parent)
                    samples.append(asdict(sample))
                return {'samples': samples}
        except (JobError, OSError, UnicodeError) as exc:
            return {'error': str(exc)}
        return {'value': chosen[0] if chosen else ''}

    def list_prm_batches(self, output_parent='', previous_report=''):
        roots = self._history_roots(output_parent)
        with self._lock:
            current = self._job.get('folder') if self._job else None
        if current:
            roots.add(Path(current).parent.resolve())

        previous = Path(previous_report).expanduser().resolve() if previous_report else None
        previous_job = previous and previous.parent.parent / 'job.json'
        if previous_job and previous_job.is_file():
            roots.add(previous_job.parent.parent)

        batches = {}
        for root in roots:
            for run in self.list_runs(str(root))['runs']:
                if run['status'] != 'complete' or run['dry_run']:
                    continue
                report = Path(run['folder']) / 'output' / 'combined_ion.tsv'
                if report.is_file() and report.stat().st_size:
                    batches[str(report.resolve())] = {**run, 'report': str(report.resolve())}

        if (previous and previous.name.lower() == 'combined_ion.tsv' and not previous_job.is_file()
                and previous.is_file() and previous.stat().st_size
                and (previous.parent / 'fragpipe-files.fp-manifest').is_file()):
            batches[str(previous)] = {
                'report': str(previous), 'name': previous.parent.name,
                'created_at': datetime.fromtimestamp(previous.stat().st_mtime).astimezone().isoformat(),
            }
        return {'batches': sorted(batches.values(), key=lambda batch: batch.get('created_at') or '', reverse=True)}

    def calculate_prm(self, targets, report):
        self._prm_preview = None
        try:
            preview = preview_prm(Path(targets).expanduser(), Path(report).expanduser())
        except (OSError, ValueError, csv.Error) as exc:
            return {'error': str(exc)}
        self._prm_preview = preview
        return {'columns': PRM_COLUMNS, 'rows': preview.rows[:200], 'row_count': len(preview.rows),
                'target_count': preview.target_count, 'unmatched': preview.unmatched,
                'incomplete': preview.incomplete, 'filtered': preview.filtered}

    def export_prm(self, instrument=False):
        import webview

        preview = self._prm_preview
        if not preview or not preview.rows:
            return {'error': '请先计算可导出的 PRM 靶向结果。'}
        target, report = preview.inputs
        suffix = '_PRM_MS.csv' if instrument else '_PRM.csv'
        chosen = self._window.create_file_dialog(
            webview.FileDialog.SAVE, directory=str(report.parent), save_filename=target.stem + suffix,
            file_types=('CSV 文件 (*.csv)',),
        )
        if not chosen:
            return {}
        path = Path(chosen if isinstance(chosen, str) else chosen[0])
        if path.suffix.lower() != '.csv':
            path = path.with_name(f'{path.name}.csv')
        try:
            write_prm_csv(path, preview, include_gene=not instrument)
        except (OSError, ValueError, csv.Error) as exc:
            return {'error': str(exc)}
        return {'path': str(path)}

    def start(self, settings, samples, dry_run):
        with self._lock:
            if self._job and self._job['status'] in RUNNING:
                return {'error': '已有 FragPipe 任务正在运行。'}
            try:
                values = {key: settings.get(key, '').strip() for key in JOB_SETTING_FIELDS}
                for key in ('ram', 'threads'):
                    values[key] = int(values[key] or '0')
            except ValueError:
                return {'error': '线程数和内存应为非负整数。'}
            try:
                values['output_parent'] = str(checked_output_parent(values['output_parent']))
            except (JobError, OSError) as exc:
                return {'error': str(exc)}
            job = Job(**values, samples=[Sample(**sample) for sample in samples], dry_run=dry_run)
            preset = None
            if job.preset:
                try:
                    preset = self._presets.entries().get(job.preset)
                except PRESET_ERRORS as exc:
                    return {'error': str(exc)}
                if preset is None:
                    return {'error': '该预设已不存在，请重新选择搜库流程。'}
            self._runner = FragPipeProcess()
            self._lines.clear()
            self._job = {'status': 'preparing', 'sampleCount': len(samples), 'dryRun': dry_run,
                         'folder': '', 'reports': [], 'error': ''}
            self._worker = threading.Thread(target=self._run_job, args=(job, self._runner, preset), daemon=True)
            self._worker.start()
            return {'sequence': self._sequence}

    def _log(self, line):
        with self._lock:
            self._sequence += 1
            self._lines.append((self._sequence, line))

    def _run_job(self, job, runner, preset):
        try:
            prepared = prepare_job(job, preset=preset)
            try:
                with self._lock:
                    self._remember_run_roots(prepared.folder.parent)
            except OSError as exc:
                self._log(f'无法记录结果目录：{exc}')
            with self._lock:
                self._job.update(status='running', folder=str(prepared.folder))
            result = runner.run(prepared, self._log)
            summary = {key: result[key] for key in ('status', 'reports', 'error', 'exit_code')}
        except (JobError, OSError, UnicodeError) as exc:
            summary = {'status': 'failed', 'reports': [], 'error': str(exc)}
        with self._lock:
            self._job.update(summary)

    def status(self, after=0):
        with self._lock:
            lines = [line for sequence, line in self._lines if sequence > after]
            return {'job': dict(self._job) if self._job else None, 'sequence': self._sequence, 'lines': lines}

    def cancel(self):
        with self._lock:
            runner = self._runner
        try:
            if runner:
                runner.cancel()
        except (JobError, OSError) as exc:
            return {'error': str(exc)}
        return {}

    def open_result(self, name=''):
        job = self.status()['job']
        if not job or not job['folder']:
            return {'error': '当前任务还没有结果目录。'}
        if name and name not in job['reports']:
            return {'error': '报告不存在。'}
        folder = Path(job['folder'])
        target = folder / 'output' / name if name else folder
        try:
            os.startfile(target)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def _closing(self):
        job = self.status()['job']
        if not job or job['status'] not in RUNNING:
            return True
        if not self._window.create_confirmation_dialog('任务正在运行', '取消 FragPipe 任务并关闭窗口？'):
            return False
        if self.cancel().get('error'):
            return False
        self._worker.join(timeout=8)
        return not self._worker.is_alive()


def _logo_data_uri() -> str:
    for candidate in (FRONTEND / 'logo.png', ROOT / 'assets' / 'prosearch-pass.png'):
        if candidate.is_file():
            encoded = base64.b64encode(candidate.read_bytes()).decode('ascii')
            return f'data:image/png;base64,{encoded}'
    return ''


def frontend_html():
    page = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    style = (FRONTEND / 'style.css').read_text(encoding='utf-8')
    script = (FRONTEND / 'app.js').read_text(encoding='utf-8')
    logo = _logo_data_uri()
    html = page.replace('<link rel="stylesheet" href="style.css">', f'<style>{style}</style>').replace(
        '<script src="app.js" defer></script>', f'<script>{script}</script>')
    if logo:
        html = html.replace('src="logo.png"', f'src="{logo}"')
    return html


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'run':
        return cli(sys.argv[2:])
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path)
    parser.add_argument('--test-port', type=int, default=0)
    args = parser.parse_args()
    import webview

    home = (args.data or state_folder()).resolve()
    preview = bool(args.test_port)
    if preview:
        webview.settings['REMOTE_DEBUGGING_PORT'] = args.test_port
    api = DesktopApi(home)
    api._window = webview.create_window(
        f'{APP_NAME} v{VERSION}', html=frontend_html(), js_api=api, width=1320, height=840,
        min_size=(840, 580), text_select=True, background_color=api._last_chrome['background'],
    )
    api._window.events.closing += api._closing
    api._window.events.before_show += api._sync_window_chrome
    api._window.events.shown += api._sync_window_chrome
    webview.start(gui='edgechromium', private_mode=False,
                  storage_path=str(home / ('webview-test' if preview else 'webview2')))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        if sys.stderr is not None:
            raise
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, str(exc), APP_NAME, 0x10)
        sys.exit(1)
