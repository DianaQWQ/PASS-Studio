from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from core.assistant import Assistant, connect
from core.business import Business
from core.catalog import (
    BUILTIN_TOOLS,
    SPEC_BY_ID,
    detect_dev_installation,
    scan_local_installation,
    scan_managed_versions,
)
from core.engines import auto_detect_engines, inspect_all_engines
from core.update_packages import RUNTIME_SPEC, install_runtime
from core.github_updater import (
    SELF_SPEC,
    apply_self_update_and_restart,
    download_self_update,
    fetch_module_releases,
    get_auth_status,
    install_module_release,
    save_pat,
    switch_local_version,
    switch_managed_version,
)
from core.icons import extract_tool_icon, load_custom_icon_data_uri, remove_custom_icon
from core.launcher import ToolboxLauncher
from core.runtime import inspect_shared_python


APP_NAME = 'PASS Studio'
VERSION = '0.7.4'
ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / 'frontend'
ICONS_DIR = FRONTEND / 'icons'


def _is_protected_system_dir(path: Path) -> bool:
    low = str(path.resolve()).lower()
    for env_key in ('ProgramFiles', 'ProgramFiles(x86)', 'SystemRoot', 'WINDIR'):
        val = (os.environ.get(env_key) or '').strip().lower()
        if val and (low == val or low.startswith(val + '\\')):
            return True
    return False


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f'.pass-write-test-{os.getpid()}'
        probe.write_text('ok', encoding='ascii')
        probe.unlink()
        return True
    except OSError:
        return False


def default_user_home() -> Path:
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / APP_NAME


def resolve_suite_paths(explicit_data: Path | None, force_portable: bool = False) -> tuple[Path, Path, Path, bool]:
    """Resolve (suite_root, config_dir, plugins_dir, is_portable).

    When running the packaged EXE inside a dedicated folder (e.g. D:\\PASS\\PASS Studio.exe),
    automatically uses Portable Single-Root Mode:
        <suite_root>\\config\\
        <suite_root>\\runtime\\python312\\
        <suite_root>\\plugins\\
    """
    if explicit_data is not None:
        root = explicit_data.resolve()
        return root, root / 'config', root / 'plugins', True

    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        has_marker = (
            force_portable
            or (exe_dir / 'portable.txt').exists()
            or (exe_dir / 'plugins').is_dir()
            or (exe_dir / 'config').is_dir()
        )
        not_dev_dist = exe_dir.name.lower() != 'dist'
        if (has_marker or not_dev_dist) and not _is_protected_system_dir(exe_dir) and _is_dir_writable(exe_dir):
            return exe_dir, exe_dir / 'config', exe_dir / 'plugins', True
    elif force_portable or (ROOT / 'portable.txt').exists():
        return ROOT, ROOT / 'config', ROOT / 'plugins', True

    home = default_user_home().resolve()
    legacy_modules = home / 'modules'
    plugins = home / 'plugins'
    if legacy_modules.is_dir() and not plugins.is_dir():
        plugins = legacy_modules
    return home, home, plugins, False


def write_json(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(content, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def _hex_to_colorref(value: str | None) -> int | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip('#')
    if len(text) == 3:
        text = ''.join(ch * 2 for ch in text)
    if len(text) != 6:
        return None
    try:
        r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return None
    return (b << 16) | (g << 8) | r


def _apply_dwm_chrome(window, payload: dict) -> None:
    if sys.platform != 'win32' or window is None:
        return
    try:
        native = getattr(window, 'native', None)
        handle = getattr(native, 'Handle', None) if native is not None else None
        if handle is None:
            return
        hwnd = handle.ToInt64() if hasattr(handle, 'ToInt64') else int(handle)
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        dark = 1 if payload.get('variant') == 'dark' else 0
        window_handle = ctypes.c_void_p(hwnd)
        native_theme = ctypes.c_int(dark)
        if dwmapi.DwmSetWindowAttribute(window_handle, 20, ctypes.byref(native_theme), 4) != 0:
            dwmapi.DwmSetWindowAttribute(window_handle, 19, ctypes.byref(native_theme), 4)
        dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4)
        caption = _hex_to_colorref(payload.get('background'))
        if caption is not None:
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35, ctypes.byref(ctypes.c_uint32(caption)), 4)
        text_c = _hex_to_colorref(payload.get('foreground'))
        if text_c is not None:
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 36, ctypes.byref(ctypes.c_uint32(text_c)), 4)
        border = _hex_to_colorref(payload.get('border'))
        if border is not None:
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34, ctypes.byref(ctypes.c_uint32(border)), 4)
        # Windows 10 does not support explicit caption colors and can retain the old frame until repainted.
        ctypes.windll.user32.SetWindowPos(window_handle, None, 0, 0, 0, 0, 0x0037)
    except Exception:
        pass


def _initial_chrome(config_dir: Path) -> dict:
    mode = 'light'
    theme = {}
    try:
        data = json.loads((config_dir / 'appearance.json').read_text(encoding='utf-8-sig'))
        if isinstance(data, dict):
            mode = data.get('mode', 'light')
            if mode == 'system' and sys.platform == 'win32':
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                    mode = 'light' if winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] else 'dark'
            saved_theme = data.get('darkTheme' if mode == 'dark' else 'lightTheme')
            if isinstance(saved_theme, dict):
                theme = saved_theme
    except (OSError, ValueError, TypeError):
        pass
    dark = mode == 'dark'
    surface = theme.get('surface')
    return {
        'variant': 'dark' if dark else 'light',
        'background': surface if _hex_to_colorref(surface) is not None else ('#181818' if dark else '#ffffff'),
        'foreground': theme.get('ink'),
    }


def _clean_spec(spec: dict) -> dict:
    return {k: v for k, v in spec.items() if not callable(v)}


class StudioApi:
    def __init__(
        self,
        suite_root: Path,
        config_dir: Path,
        plugins_dir: Path,
        *,
        is_portable: bool = False,
        preview_mode: bool = False,
        ignore_dev_defaults: bool = False,
    ):
        self._suite_root = suite_root
        self._config_dir = config_dir
        self._assistant = Assistant(config_dir)
        self._model_lock = threading.Lock()
        self._plugins_dir = plugins_dir
        self._is_portable = is_portable
        self._preview_mode = preview_mode
        self._ignore_dev_defaults = ignore_dev_defaults
        self._window = None
        self._last_chrome = _initial_chrome(config_dir)
        self._theme_variant = self._last_chrome['variant']
        self._studio_cfg = self._load_studio_config()
        self._launcher = ToolboxLauncher(self._suite_root, self._config_dir, self._plugins_dir)
        self._business = Business(config_dir, suite_root, self.studio_state)
        self._assistant.business = self._business
        self._release_cache: dict[str, dict] = {}
        self._install_tasks: dict[str, dict] = {}
        self._self_release_cache: dict | None = None
        self._self_install_task: dict | None = None
        self._runtime_task: dict | None = None
        self._batch = {}
        self._batch_lock = threading.Lock()
        self._batch_worker = None

    def _strata(self, *args):
        control = self._find_companion('Strata/control')
        result = subprocess.run(
            [str(control / 'python' / 'python.exe'), str(control / 'strata.py'), 'launch', *args],
            cwd=control, env={**os.environ, 'PYTHONUTF8': '1'},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding='utf-8', errors='replace', timeout=480,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            raise ValueError(result.stdout.strip()[-500:] or 'Strata 操作失败。')
        return result.stdout

    def _find_companion(self, relative):
        for root in (self._suite_root, *self._suite_root.parents, ROOT, *ROOT.parents):
            candidate = root / relative
            if candidate.is_dir():
                return candidate
        raise ValueError(f'未找到本地配套目录：{relative}')

    def ai_power(self, action):
        if action not in ('load', 'release'):
            return {'error': '不支持的模型操作。'}
        if not self._model_lock.acquire(blocking=False):
            return {'error': '模型操作进行中。'}
        try:
            if not self._assistant.job['done']:
                return {'error': '请先停止当前生成。'}
            status = self._strata('--status')
            active = 'ultra-16k: ready at http://127.0.0.1:18501' in status.splitlines()
            if action == 'release':
                if not active:
                    return {'error': '未找到受管的 Ultra 16K 实例，已跳过释放。'}
                self._strata('--preset', 'ultra-16k', '--stop')
            elif not active:
                models = self._find_companion('Model')
                if not (models / 'models' / 'qwen4-35b-a3b' / 'Qwen4-35B-A3B-Ultra.strata').is_file():
                    return {'error': '未找到本机 Qwen4 Ultra 模型文件。'}
                self._strata('--model', 'Ultra', '--family', 'qwen4-35b-a3b',
                             '--data-dir', str(models), '--context', '16k', '--vision', 'off',
                             '--thinking', 'off', '--tune', 'skip', '--port', '18501',
                             '--access', 'local', '--no-tui', '--parallel', '1', '--mtp', 'off')
            return {'ok': True}
        except subprocess.TimeoutExpired:
            return {'error': '等待 Strata 超时，请重新检测连接。'}
        except (OSError, ValueError, IndexError) as exc:
            return {'error': str(exc)}
        finally:
            self._model_lock.release()

    def ai_models(self, port, key):
        try:
            with connect(port, key, '/v1/models') as res:
                return {'models': [item['id'] for item in json.load(res)['data']]}
        except (ValueError, KeyError, OSError, TypeError) as exc:
            return {'error': str(exc)}

    def ai_attach(self):
        import webview
        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=('任务、日志与文本 (*.json;*.log;*.md;*.txt;*.csv;*.tsv)',))
        if not chosen:
            return {}
        try:
            return self._assistant.attach(Path(chosen if isinstance(chosen, str) else chosen[0]))
        except (OSError, ValueError, AttributeError) as exc:
            return {'error': str(exc)}

    def ai_add_root(self):
        import webview
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not chosen:
            return {}
        try:
            path = Path(chosen if isinstance(chosen, str) else chosen[0])
            self._business.add_root(path)
            return {'path': str(path)}
        except (OSError, ValueError, KeyError) as exc:
            return {'error': str(exc)}

    def ai_pick_input(self, kind):
        import webview
        formats = {'input': '蛋白组表格 (*.xlsx)', 'design': '样本设计 (*.csv)', 'preset': '分析预设 (*.json)'}
        if kind not in formats:
            return {'error': '未知文件类型'}
        initial = Path(os.environ.get('LOCALAPPDATA', str(self._config_dir))) / 'ProMS PASS Portable' / 'presets'
        options = {'allow_multiple': False, 'file_types': (formats[kind],)}
        if kind == 'preset' and initial.is_dir():
            options['directory'] = str(initial)
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, **options)
        return {'path': (chosen if isinstance(chosen, str) else chosen[0])} if chosen else {}

    def ai_module_schemas(self):
        from core.workflows import schemas
        return schemas()

    def ai_pick_module_file(self, mode, key):
        import webview
        from core.workflows import MODES
        field = next((f for f in MODES.get(mode, ('', [], []))[1] if f['key'] == key), None)
        if not field:
            return {'error': '未知模块输入'}
        if field['ext'] == 'folder':
            chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            pattern = ';'.join('*' + ext for ext in field['ext'].split('|'))
            chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                                    file_types=(f"{field['label']} ({pattern})",))
        return {'path': (chosen if isinstance(chosen, str) else chosen[0])} if chosen else {}

    def ai_search_settings(self):
        from core.prosearch_task import settings
        import sqlite3
        try:
            return settings(self._config_dir)
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            return {'error':str(exc)}

    def ai_search_pick(self, key):
        import webview
        from core.prosearch_task import sample_rows
        try:
            if key in ('folder','installation','output_parent'):
                selected = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            else:
                filters = {'raw':'MS (*.raw;*.mzML;*.mzXML;*.wiff;*.mgf)',
                           'workflow':'FragPipe (*.workflow)', 'manifest':'FragPipe (*.fp-manifest)',
                           'fasta':'FASTA (*.fa;*.fas;*.faa;*.fasta)'}
                if key not in filters:
                    return {'error':'未知输入类型'}
                selected = self._window.create_file_dialog(webview.FileDialog.OPEN,
                    allow_multiple=key=='raw',file_types=(filters[key],))
            if not selected:
                return {}
            paths = [selected] if isinstance(selected,str) else list(selected)
            if key=='manifest':
                return {'samples':sample_rows(paths[0])}
            if key=='folder' and Path(paths[0]).suffix.lower()!='.d':
                paths = sorted(str(p) for p in Path(paths[0]).iterdir() if p.is_dir() and p.suffix.lower()=='.d')
                if not paths:
                    return {'error':'未发现 .d 样本目录'}
            return {'paths':paths}
        except (OSError, ValueError) as exc:
            return {'error':str(exc)}

    def ai_diann_settings(self):
        from core.diann_task import settings
        try:
            return settings(self._suite_root)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {'error': str(exc)}

    def ai_diann_pick(self, key):
        import webview
        if key in ('folder', 'destination'):
            selected = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        elif key in ('engine','fasta','raw'):
            filters = {'engine':'DIA-NN (*.exe)', 'fasta':'FASTA (*.fa;*.faa;*.fasta)',
                       'raw':'DIA (*.raw;*.mzML;*.dia)'}
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=key=='raw',
                                                       file_types=(filters[key],))
        else:
            return {'error':'不支持的输入类型'}
        if not selected:
            return {}
        paths = [selected] if isinstance(selected,str) else list(selected)
        if key == 'folder':
            folder = Path(paths[0])
            if folder.suffix.lower() != '.d':
                paths = sorted(str(p) for p in folder.iterdir() if
                               (p.is_dir() and p.suffix.lower()=='.d') or
                               (p.is_file() and p.suffix.lower() in ('.raw','.mzml','.dia')))
                if not paths:
                    return {'error':'该目录下未找到 DIA 样本'}
        return {'paths':paths}

    def ai_prm_templates(self):
        from core.prm_task import probe
        try:
            return probe(self._suite_root)
        except (OSError, KeyError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_report_inspect(self, source):
        from core.report_task import inspect
        try:
            return inspect(self._business.suite, source)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_prepare_module(self, mode, files, options):
        try:
            return self._business.prepare_module(mode, files, options)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_prepare_run(self, files, case, control, volcano):
        try:
            return self._business.prepare(files, case, control, volcano)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_execute_run(self, identity):
        try:
            return self._business.execute(identity)
        except (OSError, KeyError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_replay_run(self, identity):
        try:
            return self._business.replay(identity)
        except (OSError, KeyError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_run_history(self):
        results = []
        for path in self._business.run_root.glob('*/ai-run.json'):
            try:
                item = json.loads(path.read_text(encoding='utf8'))
                results.append({k:item[k] for k in ('id','title','status','created_at') if k in item})
            except (OSError, ValueError):
                continue
        return sorted(results, key=lambda item:item.get('created_at',''), reverse=True)

    def ai_run_status(self, identity):
        try:
            return self._business.run_status(identity)
        except (OSError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_open_run(self, identity):
        try:
            task = self._business.run_status(identity)
            folder = self._business.run_root / identity
            if task.get('kind') == 'prosearch' and task.get('native_result'):
                candidate = Path(task['native_result'])
                if candidate.is_dir() and candidate.resolve().parent == Path(task['options']['output_parent']).resolve():
                    folder = candidate
            if task.get('kind') == 'prosearch_targets' and (folder/'result').is_dir():
                folder = folder/'result'
            if task.get('kind') == 'diann' and task.get('native_result'):
                candidate = Path(task['native_result'])
                if candidate.is_dir() and candidate.resolve().parent == Path(task['options']['config']['destination']).resolve():
                    folder = candidate
            os.startfile(str(folder))
            return {'ok': True}
        except (OSError, ValueError) as exc:
            return {'error': str(exc)}

    def ai_start(self, port, key, model, messages, selected):
        if not self._model_lock.acquire(blocking=False):
            return {'error': '请等待模型操作完成。'}
        try:
            return self._assistant.start(port, key, model, messages, selected)
        finally:
            self._model_lock.release()

    def ai_poll(self):
        return self._assistant.job.copy()

    def ai_stop(self):
        self._assistant.cancel.set()

    def ai_history(self):
        path = self._config_dir / 'ai-history.json'
        return json.loads(path.read_text(encoding='utf8')) if path.exists() else {}

    def ai_save(self, data):
        write_json(self._config_dir / 'ai-history.json', data)

    def _load_studio_config(self) -> dict:
        detected = auto_detect_engines()
        default_tools: dict[str, dict] = {}
        for spec in BUILTIN_TOOLS:
            tid = spec['id']
            if spec['kind'] == 'external':
                exe = spec['detectExe']() if callable(spec.get('detectExe')) else ''
                default_tools[tid] = {'exePath': exe}
            else:
                cand_local = '' if self._ignore_dev_defaults else spec.get('defaultLocalDir', '')
                cand_dev = '' if self._ignore_dev_defaults else spec.get('defaultDevDir', '')
                local_dir = cand_local if (cand_local and Path(cand_local).exists()) else ''
                dev_dir = cand_dev if (cand_dev and Path(cand_dev).exists()) else ''
                managed_info = scan_managed_versions(self._plugins_dir, spec)
                local_info = scan_local_installation(spec, local_dir) if local_dir else {'found': False}
                source = 'managed' if managed_info['versions'] else ('local' if local_info['found'] else 'managed')
                default_tools[tid] = {
                    'source': source,
                    'localDir': local_dir,
                    'devDir': dev_dir,
                }
        cfg = {
            'engines': detected,
            'tools': default_tools,
            'customTools': [],
            'toolOrder': {'pass': [], 'external': [], 'custom': []},
            'hiddenTools': [],
            'autoCheckUpdates': True,
            'lastUpdateCheck': '',
        }
        try:
            saved = json.loads((self._config_dir / 'toolbox.json').read_text(encoding='utf-8-sig'))
            if isinstance(saved, dict):
                if isinstance(saved.get('engines'), dict):
                    for k, v in saved['engines'].items():
                        if k in cfg['engines'] and isinstance(v, str) and v.strip():
                            cfg['engines'][k] = v.strip()
                if isinstance(saved.get('tools'), dict):
                    for tid, tdata in saved['tools'].items():
                        if tid in cfg['tools'] and isinstance(tdata, dict):
                            cfg['tools'][tid].update({k: v for k, v in tdata.items() if isinstance(v, str)})
                if isinstance(saved.get('customTools'), list):
                    cfg['customTools'] = [c for c in saved['customTools'] if isinstance(c, dict) and c.get('id')]
                if isinstance(saved.get('toolOrder'), dict):
                    for grp in ('pass', 'external', 'custom'):
                        vals = saved['toolOrder'].get(grp)
                        if isinstance(vals, list):
                            cfg['toolOrder'][grp] = [str(x) for x in vals if isinstance(x, str)]
                if isinstance(saved.get('hiddenTools'), list):
                    cfg['hiddenTools'] = [str(x) for x in saved['hiddenTools'] if isinstance(x, str)]
                if isinstance(saved.get('autoCheckUpdates'), bool):
                    cfg['autoCheckUpdates'] = saved['autoCheckUpdates']
                if isinstance(saved.get('lastUpdateCheck'), str):
                    cfg['lastUpdateCheck'] = saved['lastUpdateCheck']
        except (OSError, ValueError):
            pass
        return cfg

    def _save_studio_config(self) -> None:
        write_json(self._config_dir / 'toolbox.json', self._studio_cfg)

    def _load_appearance(self) -> dict:
        try:
            loaded = json.loads((self._config_dir / 'appearance.json').read_text(encoding='utf-8-sig'))
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError):
            pass
        return {}

    def _ordered_group(self, specs: list[dict], group: str) -> list[dict]:
        order = self._studio_cfg.get('toolOrder', {}).get(group, [])
        if not order:
            return specs
        rank = {tid: idx for idx, tid in enumerate(order)}
        return sorted(specs, key=lambda s: (rank.get(s['id'], 10_000), specs.index(s)))

    def _all_specs(self) -> list[dict]:
        pass_specs = self._ordered_group([s for s in BUILTIN_TOOLS if s['group'] == 'pass'], 'pass')
        ext_specs = self._ordered_group([s for s in BUILTIN_TOOLS if s['group'] == 'external'], 'external')
        custom_raw = [
            {
                'id': c['id'],
                'name': c.get('name', '自定义工具'),
                'group': 'custom',
                'category': c.get('category') or '自定义',
                'tagline': c.get('tagline') or '用户添加的独立桌面工具',
                'icon': 'svg:custom',
                'repo': '',
                'private': False,
                'kind': 'custom',
            }
            for c in self._studio_cfg.get('customTools', [])
        ]
        custom_specs = self._ordered_group(custom_raw, 'custom')
        return [*pass_specs, *ext_specs, *custom_specs]

    def _find_spec(self, tool_id: str) -> dict | None:
        if tool_id in SPEC_BY_ID:
            return SPEC_BY_ID[tool_id]
        for c in self._studio_cfg.get('customTools', []):
            if c.get('id') == tool_id:
                return {
                    'id': c['id'],
                    'name': c.get('name', '自定义工具'),
                    'group': 'custom',
                    'category': c.get('category') or '自定义',
                    'tagline': c.get('tagline') or '用户添加的独立桌面工具',
                    'icon': 'svg:custom',
                    'repo': '',
                    'private': False,
                    'kind': 'custom',
                }
        return None

    def _tool_cfg(self, tool_id: str) -> dict:
        if tool_id in self._studio_cfg['tools']:
            return self._studio_cfg['tools'][tool_id]
        for c in self._studio_cfg.get('customTools', []):
            if c.get('id') == tool_id:
                return {'exePath': c.get('exePath', '')}
        return {}

    def _build_tool_state(self, spec: dict, proc_map: dict) -> dict:
        tid = spec['id']
        tcfg = self._tool_cfg(tid)
        base = _clean_spec(spec)
        proc = proc_map.get(tid)
        hidden = tid in self._studio_cfg.get('hiddenTools', [])
        custom_icon = load_custom_icon_data_uri(self._config_dir, tid)

        if spec['kind'] in ('external', 'custom'):
            exe_str = (tcfg.get('exePath') or '').strip()
            exists = bool(exe_str and Path(exe_str).expanduser().exists())
            ver_label = '外部软件' if spec['kind'] == 'external' else '自定义'
            return {
                **base,
                'config': dict(tcfg),
                'source': 'external',
                'ready': exists,
                'hidden': hidden,
                'customIconDataUri': custom_icon,
                'activeVersion': ver_label if exists else '未定位程序',
                'managed': {'current': '', 'versions': []},
                'local': {'found': exists, 'current': ver_label, 'entry': exe_str, 'versions': [], 'supportsSwitch': False},
                'dev': {'found': False, 'python': '', 'entry': '', 'detail': ''},
                'process': proc,
                'remote': None,
                'installTask': None,
            }

        managed = scan_managed_versions(self._plugins_dir, spec)
        local = scan_local_installation(spec, tcfg.get('localDir', ''))
        dev = detect_dev_installation(spec, tcfg.get('devDir', ''))
        source = tcfg.get('source', 'managed')

        active_version = ''
        ready = False
        if source == 'managed':
            active_version = managed['current'] or '未安装'
            ready = bool(managed['current'])
        elif source == 'local':
            active_version = local['current'] or '未检测到'
            ready = local['found']
        elif source == 'dev':
            active_version = '源码开发态'
            ready = dev['found']

        return {
            **base,
            'config': dict(tcfg),
            'source': source,
            'ready': ready,
            'hidden': hidden,
            'customIconDataUri': custom_icon,
            'activeVersion': active_version,
            'managed': managed,
            'local': local,
            'dev': dev,
            'process': proc,
            'remote': self._release_cache.get(tid),
            'installTask': self._install_tasks.get(tid),
        }

    def _self_update_state(self) -> dict:
        return {
            'currentVersion': VERSION,
            'repo': SELF_SPEC['repo'],
            'frozen': bool(getattr(sys, 'frozen', False)),
            'remote': self._self_release_cache,
            'installTask': self._self_install_task,
        }

    def _prefs_state(self) -> dict:
        has_custom_order = any(bool(v) for v in self._studio_cfg.get('toolOrder', {}).values())
        return {
            'autoCheckUpdates': bool(self._studio_cfg.get('autoCheckUpdates', True)),
            'lastUpdateCheck': self._studio_cfg.get('lastUpdateCheck', ''),
            'hasCustomOrder': has_custom_order,
            'previewMode': self._preview_mode,
        }

    def _suite_state(self) -> dict:
        return {
            'root': str(self._suite_root),
            'configDir': str(self._config_dir),
            'pluginsDir': str(self._plugins_dir),
            'portable': self._is_portable,
        }

    # --- Toolbox APIs ---
    def studio_initialize(self) -> dict:
        proc_map = self._launcher.status_all()
        return {
            'version': VERSION,
            'home': str(self._suite_root),
            'suite': self._suite_state(),
            'appearance': self._load_appearance(),
            'engines': inspect_all_engines(self._studio_cfg['engines']),
            'runtime': inspect_shared_python(self._suite_root),
            'runtimeTask': self._runtime_task,
            'runtimeRemote': self._release_cache.get('pass-runtime'),
            'batch': self._batch,
            'tools': [self._build_tool_state(s, proc_map) for s in self._all_specs()],
            'auth': get_auth_status(self._config_dir),
            'selfUpdate': self._self_update_state(),
            'prefs': self._prefs_state(),
        }

    def studio_state(self) -> dict:
        proc_map = self._launcher.status_all()
        return {
            'suite': self._suite_state(),
            'engines': inspect_all_engines(self._studio_cfg['engines']),
            'runtime': inspect_shared_python(self._suite_root),
            'runtimeTask': self._runtime_task,
            'runtimeRemote': self._release_cache.get('pass-runtime'),
            'batch': self._batch,
            'tools': [self._build_tool_state(s, proc_map) for s in self._all_specs()],
            'selfUpdate': self._self_update_state(),
            'prefs': self._prefs_state(),
        }

    def launch_tool(self, tool_id: str, force_new: bool = False) -> dict:
        spec = self._find_spec(tool_id)
        if (self._install_tasks.get(tool_id) or {}).get('state') in ('downloading','installing','verifying') or (
            spec and spec.get('usesSharedPython') and (self._runtime_task or {}).get('state')=='installing'):
            return {'error':'正在更新，请稍后启动'}
        if not spec:
            return {'error': f'未知工具：{tool_id}'}
        try:
            res = self._launcher.launch(
                spec,
                self._tool_cfg(tool_id),
                self._studio_cfg['engines'],
                self._theme_variant,
                force_new=bool(force_new),
            )
        except Exception as exc:
            return {'error': str(exc)}
        return {'launched': res, **self.studio_state()}

    def stop_tool(self, tool_id: str) -> dict:
        try:
            self._launcher.stop(tool_id)
        except Exception as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def set_tool_config(self, tool_id: str, patch: dict) -> dict:
        if not isinstance(patch, dict):
            return {'error': '无效参数'}
        exe_changed = False
        new_exe = ''
        if tool_id in self._studio_cfg['tools']:
            tcfg = self._studio_cfg['tools'][tool_id]
            for k in ('source', 'localDir', 'devDir', 'exePath'):
                if k in patch and isinstance(patch[k], str):
                    val = patch[k].strip()
                    if k == 'exePath' and val != tcfg.get('exePath'):
                        exe_changed = True
                        new_exe = val
                    tcfg[k] = val
        else:
            found = False
            for c in self._studio_cfg.get('customTools', []):
                if c.get('id') == tool_id:
                    for k in ('name', 'category', 'tagline', 'exePath'):
                        if k in patch and isinstance(patch[k], str):
                            val = patch[k].strip()
                            if k == 'exePath' and val != c.get('exePath'):
                                exe_changed = True
                                new_exe = val
                            c[k] = val
                    found = True
                    break
            if not found:
                return {'error': f'未知工具：{tool_id}'}

        if exe_changed and new_exe and tool_id not in SPEC_BY_ID:
            try:
                extract_tool_icon(self._config_dir, tool_id, new_exe)
            except Exception:
                pass
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def add_custom_tool(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            return {'error': '无效工具信息'}
        name = (payload.get('name') or '').strip()
        exe_path = (payload.get('exePath') or '').strip()
        if not name or not exe_path:
            return {'error': '请填写工具名称并选择启动程序路径。'}
        if not Path(exe_path).expanduser().exists():
            return {'error': f'找不到指定程序：{exe_path}'}
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'tool'
        tid = f'custom-{slug}-{int(time.time()) % 100000}'
        self._studio_cfg.setdefault('customTools', []).append({
            'id': tid,
            'name': name,
            'category': (payload.get('category') or '自定义').strip(),
            'tagline': (payload.get('tagline') or Path(exe_path).name).strip(),
            'exePath': exe_path,
        })
        icon_extracted = False
        try:
            icon_extracted = bool(extract_tool_icon(self._config_dir, tid, exe_path))
        except Exception:
            icon_extracted = False
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return {'addedId': tid, 'iconExtracted': icon_extracted, **self.studio_state()}

    def remove_custom_tool(self, tool_id: str) -> dict:
        self._launcher.stop(tool_id)
        before = len(self._studio_cfg.get('customTools', []))
        self._studio_cfg['customTools'] = [c for c in self._studio_cfg.get('customTools', []) if c.get('id') != tool_id]
        if len(self._studio_cfg['customTools']) == before:
            return {'error': '仅可删除自定义添加的工具。'}
        remove_custom_icon(self._config_dir, tool_id)
        self._studio_cfg['hiddenTools'] = [x for x in self._studio_cfg.get('hiddenTools', []) if x != tool_id]
        if isinstance(self._studio_cfg.get('toolOrder', {}).get('custom'), list):
            self._studio_cfg['toolOrder']['custom'] = [
                x for x in self._studio_cfg['toolOrder']['custom'] if x != tool_id
            ]
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def refresh_tool_icon(self, tool_id: str, image_path: str = '') -> dict:
        spec = self._find_spec(tool_id)
        if not spec:
            return {'error': f'未知工具：{tool_id}'}
        if image_path == '__reset__':
            remove_custom_icon(self._config_dir, tool_id)
            return {'iconExtracted': False, **self.studio_state()}
        src = (image_path or '').strip()
        if not src:
            src = (self._tool_cfg(tool_id).get('exePath') or '').strip()
            if not src and spec['kind'] == 'pass':
                local = scan_local_installation(spec, self._tool_cfg(tool_id).get('localDir', ''))
                src = local.get('entry', '')
        if not src:
            return {'error': '未找到可提取图标的程序或图片路径。'}
        try:
            uri = extract_tool_icon(self._config_dir, tool_id, src)
        except Exception as exc:
            return {'error': str(exc)}
        if not uri:
            return {'error': '未能从该文件提取到应用图标，可手动选择 .png / .ico 图片。'}
        return {'iconExtracted': True, **self.studio_state()}

    # --- Reorder, Hide & Preferences ---
    def reorder_tools(self, group: str, ordered_ids: list) -> dict:
        if group not in ('pass', 'external', 'custom') or not isinstance(ordered_ids, list):
            return {'error': '无效排序参数'}
        clean = [str(x) for x in ordered_ids if isinstance(x, str)]
        self._studio_cfg.setdefault('toolOrder', {'pass': [], 'external': [], 'custom': []})[group] = clean
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def reset_tool_order(self) -> dict:
        self._studio_cfg['toolOrder'] = {'pass': [], 'external': [], 'custom': []}
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def set_tool_hidden(self, tool_id: str, hidden: bool) -> dict:
        if not self._find_spec(tool_id):
            return {'error': f'未知工具：{tool_id}'}
        cur = list(self._studio_cfg.get('hiddenTools', []))
        if hidden and tool_id not in cur:
            cur.append(tool_id)
        elif not hidden and tool_id in cur:
            cur.remove(tool_id)
        self._studio_cfg['hiddenTools'] = cur
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def restore_all_hidden_tools(self) -> dict:
        self._studio_cfg['hiddenTools'] = []
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def set_preferences(self, patch: dict) -> dict:
        if not isinstance(patch, dict):
            return {'error': '无效偏好参数'}
        if isinstance(patch.get('autoCheckUpdates'), bool):
            self._studio_cfg['autoCheckUpdates'] = patch['autoCheckUpdates']
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    # --- Unified Shared Portable Python 3.12 Runtime ---
    def install_shared_runtime(self) -> dict:
        if self._occupied():
            return {'error': '一键更新正在运行'}
        if self._runtime_busy():
            return {'error': '请先关闭使用共享环境的插件'}
        if self._runtime_task and self._runtime_task.get('state') == 'installing':
            return {'error': '共享便携 Python 3.12 正在部署中，请稍候。'}
        self._runtime_task = {'state': 'installing', 'percent': 2, 'message': '正在准备部署统一便携 Python 3.12…', 'error': ''}

        def _worker():
            def _progress(st, pct, msg):
                self._runtime_task = {'state': 'installing', 'percent': pct, 'message': msg, 'error': ''}
            try:
                remote = self._release_cache.get('pass-runtime') or fetch_module_releases(self._config_dir, RUNTIME_SPEC)
                if not remote.get('releases'):
                    raise ValueError(remote.get('error') or '未找到共享环境正式包')
                info = install_runtime(self._config_dir, self._suite_root, remote['releases'][0], _progress)
                self._runtime_task = {
                    'state': 'done',
                    'percent': 100,
                    'message': info['detail'],
                    'error': '',
                }
            except Exception as exc:
                self._runtime_task = {'state': 'error', 'percent': 0, 'message': '', 'error': str(exc)}

        threading.Thread(target=_worker, daemon=True).start()
        return self.studio_state()

    # --- Engines & GitHub Updater (Plugins + Self-Update) ---
    def save_engine(self, engine_id: str, path_value: str) -> dict:
        if engine_id not in self._studio_cfg['engines']:
            return {'error': f'未知引擎：{engine_id}'}
        self._studio_cfg['engines'][engine_id] = (path_value or '').strip()
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return {'engines': inspect_all_engines(self._studio_cfg['engines'])}

    def rescan_engines(self) -> dict:
        detected = auto_detect_engines()
        for k, v in detected.items():
            if v:
                self._studio_cfg['engines'][k] = v
        for spec in BUILTIN_TOOLS:
            if spec['kind'] == 'external' and callable(spec.get('detectExe')):
                found = spec['detectExe']()
                if found:
                    self._studio_cfg['tools'][spec['id']]['exePath'] = found
        try:
            self._save_studio_config()
        except OSError as exc:
            return {'error': str(exc)}
        return self.studio_state()

    def github_auth_status(self) -> dict:
        return get_auth_status(self._config_dir)

    def save_github_pat(self, token: str) -> dict:
        try:
            save_pat(self._config_dir, token)
        except OSError as exc:
            return {'error': str(exc)}
        return get_auth_status(self._config_dir)

    def _occupied(self):
        return self._batch_lock.locked() and threading.current_thread() is not self._batch_worker

    def _runtime_busy(self):
        states = self._launcher.status_all()
        return any((states.get(s['id']) or {}).get('running') for s in BUILTIN_TOOLS if s.get('usesSharedPython'))

    def check_updates(self, tool_id: str = '', preview: bool = False) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行'}
        pages = {}
        for spec in [SELF_SPEC, RUNTIME_SPEC, *BUILTIN_TOOLS]:
            if not spec.get('repo') or (tool_id and spec['id'] != tool_id):
                continue
            result = fetch_module_releases(self._config_dir, spec, pages=pages, preview=preview and spec is not RUNTIME_SPEC)
            if spec is SELF_SPEC:
                self._self_release_cache = result
            else:
                self._release_cache[spec['id']] = result
        if not tool_id and not preview and self._self_release_cache.get('ok'):
            self._studio_cfg['lastUpdateCheck'] = datetime.now().astimezone().isoformat()
            self._save_studio_config()
        return self.studio_state()

    def update_all(self):
        if not self._batch_lock.acquire(False):
            return {'error': '正在执行一键更新'}
        busy = ('downloading','verifying','installing')
        if any((task or {}).get('state') in busy for task in
               [*self._install_tasks.values(), self._self_install_task, self._runtime_task]):
            self._batch_lock.release()
            return {'error': '请等待当前安装完成'}
        self._batch = {'state':'running','message':'正在检查正式版…'}

        def worker():
            done, errors = [], []
            try:
                snapshot = self.check_updates()
                def newer(remote, version):
                    if not remote or not remote.get('ok'):
                        raise ValueError((remote or {}).get('error') or '获取版本失败')
                    key = lambda v: tuple(int(n) for n in v.lstrip('v').split('.'))
                    return next((r['tag'] for r in remote['releases'] if key(r['tag']) > key(version)), '')
                plan = []
                tools = [x for x in snapshot['tools'] if x.get('repo') and x.get('source')=='managed'
                         and x['managed']['current']]
                rt = snapshot['runtime']
                if rt['kind']=='portable' or any(SPEC_BY_ID[x['id']].get('usesSharedPython') for x in tools):
                    tag = newer(snapshot['runtimeRemote'], (rt.get('release') or '0') if rt['portableReady'] else '0')
                    if tag:
                        plan.append(('pass-runtime','共享环境',tag))
                for x in tools:
                    tag = newer(x['remote'], x['managed']['current'])
                    if not tag and len(x['managed']['versions'])>1:
                        # Reinstall the same verified version if an older Studio retained previous builds.
                        tag = next((r['tag'] for r in x['remote']['releases']
                                    if r['tag']==x['managed']['current']), '')
                    if tag:
                        plan.append((x['id'], x['name'], tag))
                tag = newer(self._self_release_cache, VERSION)
                if tag and snapshot['selfUpdate']['frozen']:
                    plan.append(('pass-studio','PASS Studio',tag))
                for i,(tid,name,tag) in enumerate(plan,1):
                    self._batch = {'state':'running','message':f'{i}/{len(plan)} · {name} {tag}'}
                    try:
                        if tid=='pass-runtime':
                            start, poll = self.install_shared_runtime, lambda: self._runtime_task
                        elif tid=='pass-studio':
                            start, poll = lambda: self.install_self_update(tag), lambda: self._self_install_task
                        else:
                            if 'pass-runtime' in failed and SPEC_BY_ID[tid].get('usesSharedPython'):
                                raise ValueError('共享环境未能更新')
                            start, poll = lambda: self.install_release(tid, tag), lambda: self._install_tasks.get(tid)
                        result = start()
                        if result.get('error'):
                            raise ValueError(result['error'])
                        while (poll() or {}).get('state') in busy:
                            threading.Event().wait(.4)
                        task = poll() or {}
                        if task.get('state') not in ('done','ready'):
                            raise ValueError(task.get('error') or '未完成')
                        done.append(name + ('（待重启）' if tid=='pass-studio' else ''))
                    except Exception as exc:
                        failed.add(tid)
                        errors.append(f'{name} · {exc}')
            except Exception as exc:
                errors.append(str(exc))
            finally:
                msg = ('已完成 ' + '、'.join(done)) if done else ('已是最新正式版' if not errors else '')
                self._batch = {'state':'error' if errors else 'done','message':' ｜ '.join(filter(None,[msg,*errors]))}
                self._batch_lock.release()

        failed = set()
        self._batch_worker = threading.Thread(target=worker,daemon=True)
        self._batch_worker.start()
        return self.studio_state()

    def install_latest_tool(self, tool_id: str) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行，请稍候'}
        """One-click install for uninstalled PASS plugin tiles (auto-provisions shared Python if needed)."""
        spec = SPEC_BY_ID.get(tool_id)
        if not spec or not spec.get('repo'):
            return {'error': f'该工具未绑定 GitHub 仓库：{tool_id}'}
        cached = self._release_cache.get(tool_id)
        if not cached or not cached.get('ok'):
            cached = fetch_module_releases(self._config_dir, spec)
            self._release_cache[tool_id] = cached
        if not cached.get('ok'):
            return {'error': cached.get('error') or '无法连接 GitHub 获取安装包（私有仓库请先在设置中配置 GitHub Token）'}
        latest = next((r for r in cached.get('releases', []) if r.get('asset') and not r.get('prerelease')), None)
        if not latest:
            return {'error': f'{spec["name"]} 暂无可下载的 Windows 成品 Release。'}

        return self.install_release(tool_id, latest['tag'])

    def install_self_update(self, tag: str) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行，请稍候'}
        cached = self._self_release_cache or fetch_module_releases(self._config_dir, SELF_SPEC)
        self._self_release_cache = cached
        if not cached.get('ok'):
            return {'error': cached.get('error') or '无法获取 PASS Studio Release 列表'}
        rel = next((r for r in cached['releases'] if r['tag'] == tag), None)
        if not rel or not rel.get('asset'):
            return {'error': f'PASS Studio {tag} 未附带可下载的 Windows 程序。'}

        existing = self._self_install_task
        if existing and existing.get('state') in ('downloading', 'verifying', 'installing'):
            return {'error': 'PASS Studio 升级包正在下载中，请稍候。'}

        self._self_install_task = {
            'state': 'downloading',
            'percent': 0,
            'message': '正在启动自更新下载…',
            'tag': tag,
            'stagedPath': '',
            'error': '',
        }

        def _worker():
            def _progress(state_name, pct, msg):
                self._self_install_task = {
                    'state': state_name,
                    'percent': pct,
                    'message': msg,
                    'tag': tag,
                    'stagedPath': '',
                    'error': '',
                }
            try:
                res = download_self_update(self._config_dir, rel, on_progress=_progress)
                self._self_install_task = {
                    'state': 'ready',
                    'percent': 100,
                    'message': f'已校验 {res["tag"]}（SHA-256: {res["sha256"][:10]}…），点击「立即重启升级」完成更新',
                    'tag': res['tag'],
                    'stagedPath': res['path'], 'sha256': res['sha256'],
                    'error': '',
                }
            except Exception as exc:
                self._self_install_task = {
                    'state': 'error',
                    'percent': 0,
                    'message': '',
                    'tag': tag,
                    'stagedPath': '',
                    'error': str(exc),
                }

        threading.Thread(target=_worker, daemon=True).start()
        return self.studio_state()

    def apply_self_update(self) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行，请稍候'}
        task = self._self_install_task
        if not task or task.get('state') != 'ready' or not task.get('stagedPath'):
            return {'error': '尚未准备好可安装的 PASS Studio 升级包。'}
        try:
            res = apply_self_update_and_restart(self._config_dir, task['stagedPath'], task['tag'], task['sha256'])
        except Exception as exc:
            return {'error': str(exc)}
        if res.get('restarting') and self._window is not None:
            threading.Timer(0.35, self._window.destroy).start()
        return res

    def install_release(self, tool_id: str, tag: str) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行，请稍候'}
        spec = SPEC_BY_ID.get(tool_id)
        if not spec or not spec.get('repo'):
            return {'error': f'该工具未绑定 GitHub 仓库：{tool_id}'}
        cached = self._release_cache.get(tool_id) or fetch_module_releases(self._config_dir, spec)
        self._release_cache[tool_id] = cached
        if not cached.get('ok'):
            return {'error': cached.get('error') or '无法获取 GitHub Release 列表'}
        rel = next((r for r in cached['releases'] if r['tag'] == tag), None)
        if not rel or not rel.get('asset'):
            return {'error': f'{tag} 未附带可下载的 Windows 安装包。'}

        if spec.get('usesSharedPython') and not inspect_shared_python(self._suite_root)['ready']:
            if (self._runtime_task or {}).get('state')!='installing':
                error = self.install_shared_runtime().get('error')
                if error:
                    return {'error':error}
        if (self._launcher.status_all().get(tool_id) or {}).get('running'):
            return {'error': '请先关闭正在运行的插件'}
        existing = self._install_tasks.get(tool_id)
        if existing and existing.get('state') in ('downloading', 'verifying', 'installing'):
            return {'error': f'{spec["name"]} 正在安装中，请稍候。'}

        self._install_tasks[tool_id] = {'state': 'downloading', 'percent': 0, 'message': '正在启动下载…', 'tag': tag, 'error': ''}

        def _worker():
            def _progress(state_name, pct, msg):
                self._install_tasks[tool_id] = {'state': state_name, 'percent': pct, 'message': msg, 'tag': tag, 'error': ''}
            try:
                if spec.get('usesSharedPython'):
                    while (self._runtime_task or {}).get('state')=='installing':
                        threading.Event().wait(.4)
                    if not inspect_shared_python(self._suite_root)['ready']:
                        raise RuntimeError((self._runtime_task or {}).get('error') or '共享环境未就绪')
                res = install_module_release(self._config_dir, self._plugins_dir, spec, rel, on_progress=_progress)
                self._studio_cfg['tools'][tool_id]['source'] = 'managed'
                self._save_studio_config()
                self._install_tasks[tool_id] = {
                    'state': 'done',
                    'percent': 100,
                    'message': f'已安装并切换至 {res["version"]}（SHA-256: {res["sha256"][:10]}…）',
                    'tag': tag,
                    'error': '',
                }
            except Exception as exc:
                self._install_tasks[tool_id] = {'state': 'error', 'percent': 0, 'message': '', 'tag': tag, 'error': str(exc)}

        threading.Thread(target=_worker, daemon=True).start()
        return self.studio_state()

    def switch_tool_version(self, tool_id: str, scope: str, version: str) -> dict:
        if self._occupied():
            return {'error':'一键更新正在运行，请稍候'}
        spec = SPEC_BY_ID.get(tool_id)
        if not spec:
            return {'error': f'未知工具：{tool_id}'}
        try:
            if scope == 'managed':
                switch_managed_version(self._plugins_dir, tool_id, version)
            elif scope == 'local':
                local_dir = self._tool_cfg(tool_id).get('localDir') or spec.get('defaultLocalDir', '')
                switch_local_version(local_dir, version)
            else:
                return {'error': f'不支持的切换域：{scope}'}
        except Exception as exc:
            return {'error': str(exc)}
        return self.studio_state()

    # --- Appearance & OS Helpers ---
    def save_appearance(self, appearance: dict) -> dict:
        if not isinstance(appearance, dict):
            return {'error': '无效外观配置'}
        try:
            write_json(self._config_dir / 'appearance.json', appearance)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def apply_appearance(self, payload: dict) -> dict:
        if isinstance(payload, dict):
            self._last_chrome = dict(payload)
            self._theme_variant = payload.get('variant', 'light')
            _apply_dwm_chrome(self._window, payload)
        return {}

    def _on_shown(self, *_):
        ready = os.environ.pop('PASS_READY_FILE', '')
        if ready and Path(ready).parent == (self._config_dir/'self-updates'/('v'+VERSION)).resolve() and Path(ready).name.startswith('ready-'):
            Path(ready).touch()
        if self._last_chrome:
            _apply_dwm_chrome(self._window, self._last_chrome)

    def _before_show(self):
        if sys.platform == 'win32':
            native = self._window.native
            # Studio follows its own appearance setting. The WinForms backend otherwise
            # reapplies the Windows shell theme, which can differ from the app theme.
            from Microsoft.Win32 import SystemEvents
            SystemEvents.UserPreferenceChanged -= native.on_system_theme_changed
            native.Activated += self._on_shown
            native.Deactivate += self._on_shown
        self._on_shown()

    def browse_studio_path(self, kind: str, initial: str = '', file_types=None) -> dict:
        import webview

        cand = Path(initial).expanduser() if initial else None
        directory = (cand if cand.is_dir() else cand.parent) if cand else None
        opts = {}
        if directory and directory.is_dir():
            opts['directory'] = str(directory)
        if kind == 'file':
            if file_types:
                opts['file_types'] = (*tuple(file_types), '所有文件 (*.*)')
            else:
                opts['file_types'] = ('可执行程序 (*.exe;*.lnk;*.bat;*.cmd)', '所有文件 (*.*)')
            chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, **opts) or ()
        elif kind == 'image':
            opts['file_types'] = ('图标与图片 (*.png;*.ico;*.exe)', '所有文件 (*.*)')
            chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, **opts) or ()
        else:
            chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER, **opts) or ()
        if isinstance(chosen, str):
            chosen = (chosen,)
        return {'value': chosen[0] if chosen else ''}

    def open_folder(self, path_str: str) -> dict:
        try:
            p = Path(path_str).expanduser()
            target = p.parent if p.is_file() else p
            if not target.exists():
                target.mkdir(parents=True, exist_ok=True)
            os.startfile(target)
        except OSError as exc:
            return {'error': str(exc)}
        return {}

    def open_url(self, url: str) -> dict:
        if not isinstance(url, str) or not url.startswith(('https://', 'http://')):
            return {'error': '仅允许打开 HTTP/HTTPS 链接'}
        try:
            os.startfile(url)
        except OSError as exc:
            return {'error': str(exc)}
        return {}


def _logo_data_uri() -> str:
    for cand in (FRONTEND / 'logo.png', ROOT / 'assets' / 'pass-studio.png'):
        if cand.is_file():
            return 'data:image/png;base64,' + base64.b64encode(cand.read_bytes()).decode('ascii')
    return ''


def _icons_map_json() -> str:
    icons: dict[str, str] = {}
    if ICONS_DIR.is_dir():
        for png in sorted(ICONS_DIR.glob('*.png')):
            icons[png.stem] = 'data:image/png;base64,' + base64.b64encode(png.read_bytes()).decode('ascii')
    return json.dumps(icons, ensure_ascii=False)


def frontend_html() -> str:
    page = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    style = (FRONTEND / 'style.css').read_text(encoding='utf-8')
    theme_js = (FRONTEND / 'theme.js').read_text(encoding='utf-8')
    studio_js = (FRONTEND / 'studio.js').read_text(encoding='utf-8')
    style += (FRONTEND / 'assistant.css').read_text(encoding='utf-8')
    studio_js = (FRONTEND / 'assistant.js').read_text(encoding='utf-8') + '\n' + studio_js
    logo = _logo_data_uri()
    icons_script = f'<script>window.__TOOL_ICONS__ = {_icons_map_json()};</script>'
    html = (
        page.replace('<link rel="stylesheet" href="style.css">', f'<style>{style}</style>')
        .replace('<script src="theme.js" defer></script>', f'{icons_script}\n<script>{theme_js}</script>')
        .replace('<script src="studio.js" defer></script>', f'<script>{studio_js}</script>')
    )
    if logo:
        html = html.replace('src="logo.png"', f'src="{logo}"')
    return html


def main() -> int:
    parser = argparse.ArgumentParser(description='PASS Studio omics desktop toolbox')
    parser.add_argument('--data', type=Path)
    parser.add_argument('--portable', action='store_true')
    parser.add_argument('--clean-workstation', action='store_true')
    parser.add_argument('--test-port', type=int, default=0)
    parser.add_argument('--test-update', choices=('tls', 'github'))
    args = parser.parse_args()
    if args.test_update:
        import ssl
        try:
            ssl.create_default_context()
            if args.test_update == 'github':
                from core.github_updater import _api_request
                url = f'https://api.github.com/repos/{SELF_SPEC["repo"]}/releases?per_page=100&page=1'
                with _api_request(url) as response:
                    if not any(item.get('tag_name') for item in json.load(response)):
                        return 2
        except Exception:
            if sys.stderr is not None:
                raise
            return 1
        return 0
    import webview

    suite_root, config_dir, plugins_dir, is_portable = resolve_suite_paths(args.data, force_portable=args.portable)
    config_dir.mkdir(parents=True, exist_ok=True)
    plugins_dir.mkdir(parents=True, exist_ok=True)
    preview = bool(args.test_port)
    if preview:
        webview.settings['REMOTE_DEBUGGING_PORT'] = args.test_port
    api = StudioApi(
        suite_root,
        config_dir,
        plugins_dir,
        is_portable=is_portable,
        preview_mode=preview,
        ignore_dev_defaults=bool(args.clean_workstation),
    )
    api._window = webview.create_window(
        f'{APP_NAME} v{VERSION}',
        html=frontend_html(),
        js_api=api,
        width=1180,
        height=780,
        min_size=(820, 560),
        text_select=True,
        background_color=api._last_chrome['background'],
        shadow=sys.platform != 'win32',
    )
    api._window.events.before_show += api._before_show
    api._window.events.shown += api._on_shown
    webview.start(
        gui='edgechromium',
        private_mode=False,
        storage_path=str(config_dir / ('webview-test' if preview else 'webview2')),
    )
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        if sys.stderr is not None:
            raise
        ctypes.windll.user32.MessageBoxW(None, str(exc), APP_NAME, 0x10)
        sys.exit(1)
