from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import sys
import threading
from collections import deque
from dataclasses import asdict
from pathlib import Path

from prosearch import (APP_NAME, DATA_TYPES, DEFAULT_PRESET, WORKFLOW_PRESETS, FragPipeProcess, Job,
                       JobError, Sample, cli, detect_installation, find_installation, java_launcher,
                       prepare_job, read_manifest, state_folder, write_json)


VERSION = '0.4.1'
ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / 'frontend'
PATH_FIELDS = {
    'installation': (), 'workflow': ('FragPipe 工作流 (*.workflow)',),
    'fasta': ('蛋白 FASTA (*.fasta;*.fa;*.fas;*.faa)',), 'output_parent': (),
    'tools': (), 'python': ('可执行文件 (*.exe)',), 'diann': ('可执行文件 (*.exe)',),
    'manifest': ('FragPipe 样本清单 (*.fp-manifest;*.tsv)',),
    'raw': ('质谱文件 (*.raw;*.mzML;*.mzXML;*.mgf;*.wiff;*.wiff2)',), 'bruker': (),
}
SETTING_FIELDS = ('installation', 'preset', 'workflow', 'fasta', 'output_parent', 'tools', 'python', 'diann', 'threads', 'ram')
RUNNING = ('preparing', 'running')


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
        # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10 20H1+)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(ctypes.c_int(dark)), 4
        )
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
    except Exception:
        pass


def _read_studio_appearance() -> tuple[bool, dict]:
    """Read shared Cage appearance injected by PASS Studio (PASS_APPEARANCE_FILE / PASS_THEME)."""
    app_file = (os.environ.get('PASS_APPEARANCE_FILE') or '').strip()
    env_theme = (os.environ.get('PASS_THEME') or '').strip().lower()
    studio_home = (os.environ.get('PASS_STUDIO_HOME') or '').strip()
    managed = bool(app_file or studio_home or env_theme in ('light', 'dark'))
    if not managed:
        return False, {}
    if app_file:
        p = Path(app_file).expanduser()
        if p.is_file():
            try:
                loaded = json.loads(p.read_text(encoding='utf-8-sig'))
                if isinstance(loaded, dict):
                    shared = {k: v for k, v in loaded.items() if k not in ('sidebarWidth', 'sidebarCollapsed', 'overrideStudio')}
                    return True, shared
            except (OSError, ValueError):
                pass
    if env_theme in ('light', 'dark'):
        return True, {'mode': env_theme}
    return True, {}


def _initial_background(home: Path) -> str:
    local_data = {}
    try:
        loaded = json.loads((home / 'appearance.json').read_text(encoding='utf-8-sig'))
        if isinstance(loaded, dict):
            local_data = loaded
    except (OSError, ValueError, TypeError):
        pass
    managed, studio_data = _read_studio_appearance()
    data = studio_data if (managed and not local_data.get('overrideStudio') and studio_data) else local_data
    try:
        if isinstance(data, dict):
            mode = data.get('mode', 'light')
            if mode == 'dark':
                surface = (data.get('darkTheme') or {}).get('surface')
                if isinstance(surface, str) and surface.startswith('#'):
                    return surface
                return '#181818'
            if mode == 'light':
                surface = (data.get('lightTheme') or {}).get('surface')
                if isinstance(surface, str) and surface.startswith('#'):
                    return surface
    except (OSError, ValueError, TypeError):
        pass
    return '#ffffff'


class DesktopApi:
    def __init__(self, home: Path):
        self._home = home
        self._window = None
        self._lock = threading.Lock()
        self._job = None
        self._runner = None
        self._worker = None
        self._sequence = 0
        self._lines = deque(maxlen=4000)
        self._last_chrome: dict = {}

    def _load_local_appearance(self) -> dict:
        try:
            loaded = json.loads((self._home / 'appearance.json').read_text(encoding='utf-8-sig'))
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError):
            pass
        return {}

    def _effective_appearance(self) -> tuple[dict, dict]:
        local_data = self._load_local_appearance()
        managed, studio_data = _read_studio_appearance()
        override = bool(local_data.get('overrideStudio', False))
        studio_ctx = {
            'managed': managed,
            'following': bool(managed and not override),
            'fragpipeEnv': (os.environ.get('PASS_FRAGPIPE_DIR') or '').strip(),
            'fastaEnv': (os.environ.get('PASS_FASTA_DIR') or '').strip(),
        }
        if managed and not override:
            merged = dict(studio_data)
            for key in ('sidebarWidth', 'sidebarCollapsed'):
                if key in local_data:
                    merged[key] = local_data[key]
            merged['overrideStudio'] = False
            return merged, studio_ctx
        out = dict(local_data)
        out['overrideStudio'] = override
        return out, studio_ctx

    def get_studio_appearance(self):
        managed, studio_data = _read_studio_appearance()
        return {'managed': managed, 'appearance': studio_data}

    def initialize(self):
        settings = dict.fromkeys(SETTING_FIELDS, '')
        detected_fp = detect_installation()
        settings.update(installation=detected_fp, output_parent=str(self._home / 'runs'))
        saved = {}
        try:
            loaded = json.loads((self._home / 'settings.json').read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                saved = loaded
        except (OSError, ValueError):
            pass
        settings.update({key: saved[key] for key in settings if isinstance(saved.get(key), str)})
        if not settings['installation'] and detected_fp:
            settings['installation'] = detected_fp
        elif settings['installation'] and detected_fp:
            try:
                find_installation(settings['installation'])
            except JobError:
                settings['installation'] = detected_fp
        if 'preset' not in saved and not settings['workflow']:
            settings['preset'] = DEFAULT_PRESET
        elif settings['preset'] not in WORKFLOW_PRESETS:
            settings['preset'] = ''
        eff_appearance, studio_ctx = self._effective_appearance()
        return {
            'settings': settings,
            'appearance': eff_appearance,
            'studioContext': studio_ctx,
            'sampleTypes': DATA_TYPES,
            'version': VERSION,
            'presets': {key: {'title': item['title'], 'detail': item['detail']}
                        for key, item in WORKFLOW_PRESETS.items()},
        }

    def save(self, settings):
        try:
            with self._lock:
                self._home.mkdir(parents=True, exist_ok=True)
                write_json(self._home / 'settings.json', {key: settings.get(key, '') for key in SETTING_FIELDS})
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def save_appearance(self, appearance):
        if not isinstance(appearance, dict):
            return {'error': '无效的外观配置。'}
        try:
            with self._lock:
                self._home.mkdir(parents=True, exist_ok=True)
                managed, _ = _read_studio_appearance()
                if managed and not appearance.get('overrideStudio', False):
                    # Preserve user's own standalone theme while recording overrideStudio=False + layout
                    existing = self._load_local_appearance()
                    existing['overrideStudio'] = False
                    for key in ('sidebarWidth', 'sidebarCollapsed'):
                        if key in appearance:
                            existing[key] = appearance[key]
                    write_json(self._home / 'appearance.json', existing)
                else:
                    write_json(self._home / 'appearance.json', appearance)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def apply_appearance(self, payload):
        if isinstance(payload, dict):
            self._last_chrome = dict(payload)
            _apply_dwm_chrome(self._window, payload)
        return {}

    def _on_shown(self):
        if self._last_chrome:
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

    def list_runs(self, output_parent=''):
        target = Path(output_parent).expanduser() if output_parent else (self._home / 'runs')
        runs = []
        try:
            if not target.is_dir():
                return {'runs': []}
            candidates = sorted(
                (p for p in target.iterdir() if p.is_dir() and p.name.startswith('fragpipe-')),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:24]
            for folder in candidates:
                meta_path = folder / 'job.json'
                if not meta_path.is_file():
                    continue
                try:
                    meta = json.loads(meta_path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                if not isinstance(meta, dict):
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
        initial_val = value
        if not initial_val and kind == 'fasta':
            initial_val = (os.environ.get('PASS_FASTA_DIR') or '').strip()
        elif not initial_val and kind == 'installation':
            initial_val = (os.environ.get('PASS_FRAGPIPE_DIR') or '').strip()
        candidate = Path(initial_val).expanduser() if initial_val else None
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

    def start(self, settings, samples, dry_run):
        with self._lock:
            if self._job and self._job['status'] in RUNNING:
                return {'error': '已有 FragPipe 任务正在运行。'}
            try:
                values = {key: settings.get(key, '').strip() for key in SETTING_FIELDS}
                for key in ('ram', 'threads'):
                    values[key] = int(values[key] or '0')
            except ValueError:
                return {'error': '线程数和内存应为非负整数。'}
            job = Job(**values, samples=[Sample(**sample) for sample in samples], dry_run=dry_run)
            self._runner = FragPipeProcess()
            self._lines.clear()
            self._job = {'status': 'preparing', 'sampleCount': len(samples), 'dryRun': dry_run,
                         'folder': '', 'reports': [], 'error': ''}
            self._worker = threading.Thread(target=self._run_job, args=(job, self._runner), daemon=True)
            self._worker.start()
            return {'sequence': self._sequence}

    def _log(self, line):
        with self._lock:
            self._sequence += 1
            self._lines.append((self._sequence, line))

    def _run_job(self, job, runner):
        try:
            prepared = prepare_job(job)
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
        min_size=(840, 580), text_select=True, background_color=_initial_background(home),
    )
    api._window.events.closing += api._closing
    api._window.events.shown += api._on_shown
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
