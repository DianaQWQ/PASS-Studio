from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from .catalog import detect_dev_installation, scan_local_installation, scan_managed_versions
from .runtime import resolve_python312


def _process_tree_pids(root_pid: int) -> set[int]:
    """Return root_pid plus all descendant PIDs on Windows using Toolhelp32."""
    pids = {root_pid}
    if sys.platform != 'win32' or not root_pid:
        return pids
    try:
        TH32CS_SNAPPROCESS = 0x00000002

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ('dwSize', ctypes.wintypes.DWORD),
                ('cntUsage', ctypes.wintypes.DWORD),
                ('th32ProcessID', ctypes.wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', ctypes.wintypes.DWORD),
                ('cntThreads', ctypes.wintypes.DWORD),
                ('th32ParentProcessID', ctypes.wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', ctypes.wintypes.DWORD),
                ('szExeFile', ctypes.c_wchar * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == ctypes.wintypes.HANDLE(-1).value:
            return pids
        children: dict[int, list[int]] = {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                children.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
        stack = [root_pid]
        while stack:
            cur = stack.pop()
            for child in children.get(cur, ()):
                if child not in pids:
                    pids.add(child)
                    stack.append(child)
    except Exception:
        pass
    return pids


def _visible_windows_for_pid(pid: int) -> list[int]:
    """Find titled top-level windows, including those owned by a packaged app's child process."""
    if sys.platform != 'win32' or not pid:
        return []
    user32 = ctypes.windll.user32
    target_pids = _process_tree_pids(pid)
    found: list[int] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindowTextLengthW(hwnd) <= 0:
            return True
        proc_id = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if proc_id.value in target_pids:
            found.append(hwnd)
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        return found
    except OSError:
        return []


def _focus_windows_for_pid(pid: int) -> bool:
    """Bring the top-level visible window of a running process or its child to the foreground."""
    try:
        found = _visible_windows_for_pid(pid)
        if not found:
            return False
        user32 = ctypes.windll.user32
        hwnd = found[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _correct_light_title_bars(proc: subprocess.Popen) -> None:
    """Correct top-level Windows captions while the launched application is starting."""
    try:
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = [
            ctypes.wintypes.HWND, ctypes.wintypes.DWORD, ctypes.c_void_p, ctypes.wintypes.DWORD,
        ]
    except (OSError, AttributeError):
        return

    light = ctypes.wintypes.BOOL(False)
    deadline = time.monotonic() + 40
    first_seen: dict[int, float] = {}
    while (now := time.monotonic()) < deadline:
        windows = _visible_windows_for_pid(proc.pid)
        if not windows and proc.poll() is not None:
            return
        for hwnd in windows:
            if now - first_seen.setdefault(hwnd, now) > 2:
                continue
            # Some WebView2 hosts opt into a dark caption after showing their window.
            if set_attribute(hwnd, 20, ctypes.byref(light), ctypes.sizeof(light)) != 0:
                set_attribute(hwnd, 19, ctypes.byref(light), ctypes.sizeof(light))
        time.sleep(0.2 if now < deadline - 33 else 0.5)


class ToolboxLauncher:
    """Launches any PASS plugin, external omics app, or custom app in its own independent window."""

    def __init__(self, suite_root: Path, config_dir: Path, plugins_root: Path):
        self._suite_root = suite_root
        self._config_dir = config_dir
        self._plugins_root = plugins_root
        self._lock = threading.Lock()
        self._procs: dict[str, dict] = {}

    def _build_env(self, shared_engines: dict[str, str], theme_variant: str) -> dict[str, str]:
        env = os.environ.copy()
        env['PASS_SUITE_ROOT'] = str(self._suite_root)
        env['PASS_STUDIO_HOME'] = str(self._config_dir)
        env['PASS_PLUGINS_DIR'] = str(self._plugins_root)
        env['PASS_THEME'] = theme_variant or 'light'
        env['PASS_APPEARANCE_FILE'] = str((self._config_dir / 'appearance.json').resolve())
        py_dir, _ = resolve_python312(self._suite_root)
        if py_dir is not None:
            env['PASS_PYTHON_DIR'] = str(py_dir)
            env['PRM_PASS_PYTHON'] = str(py_dir)
        mapping = {
            'fragpipe': 'PASS_FRAGPIPE_DIR',
            'maxquant': 'PASS_MAXQUANT_DIR',
            'skyline': 'PASS_SKYLINE_EXE',
            'fasta': 'PASS_FASTA_DIR',
            'rscript': 'PASS_R_EXE',
        }
        for key, var in mapping.items():
            val = (shared_engines.get(key) or '').strip()
            if val:
                env[var] = val
        return env

    def _shared_python_launch(self, plugin_dir: Path, label_prefix: str) -> tuple[list[str], Path, str, bool] | None:
        desktop_py = plugin_dir / 'desktop.py'
        if not desktop_py.is_file():
            return None
        py_dir, kind = resolve_python312(self._suite_root)
        if py_dir is None:
            raise ValueError(
                '尚未部署统一共享 Python 3.12 运行时，请在「共享引擎与运行时」点击「一键部署便携 Python 3.12」。'
            )
        pyw = py_dir / 'pythonw.exe'
        py_exe = pyw if pyw.is_file() else (py_dir / 'python.exe')
        rt_tag = '共享便携 Python 3.12' if kind == 'portable' else '系统 Python 3.12'
        return [str(py_exe), str(desktop_py)], plugin_dir, f'{label_prefix} · {rt_tag}', False

    def resolve_plan(self, spec: dict, cfg: dict) -> tuple[list[str], Path, str, bool]:
        """Return (cmd, cwd, label, use_shell_open)."""
        if spec.get('kind') in ('external', 'custom'):
            exe_str = (cfg.get('exePath') or '').strip()
            if not exe_str:
                raise ValueError(f'尚未找到 {spec["name"]} 的启动程序，请点击右上角 ⚙ 指定路径。')
            p = Path(exe_str).expanduser()
            if not p.exists():
                raise ValueError(f'启动路径不存在：{p}')
            if p.suffix.lower() == '.lnk':
                return [str(p)], p.parent, p.stem, True
            if p.suffix.lower() in ('.bat', '.cmd'):
                return ['cmd.exe', '/c', str(p)], p.parent, p.name, False
            return [str(p)], p.parent, p.name, False

        source = cfg.get('source', 'managed')
        if source == 'managed':
            info = scan_managed_versions(self._plugins_root, spec)
            active = next((v for v in info['versions'] if v['active']), None)
            if not active or not active.get('entry'):
                raise ValueError(f'{spec["name"]} 尚未安装托管插件，请点击卡片直接下载安装或前往「更新与版本中心」。')
            exe = Path(active['entry'])
            if spec.get('usesSharedPython'):
                plan = self._shared_python_launch(exe.parent, f'托管插件 {active["version"]}')
                if plan:
                    return plan
            if exe.suffix.lower() in ('.bat', '.cmd'):
                return ['cmd.exe', '/c', str(exe)], exe.parent, f'托管插件 {active["version"]}', False
            return [str(exe)], exe.parent, f'托管插件 {active["version"]}', False

        if source == 'dev':
            dev_dir = cfg.get('devDir') or spec.get('defaultDevDir', '')
            info = detect_dev_installation(spec, dev_dir)
            if not info['found']:
                raise ValueError(f'{spec["name"]} 源码开发目录不可用：{info["detail"]}')
            root = Path(dev_dir).expanduser().resolve()
            py = info['python']
            if not py:
                py_dir, _ = resolve_python312(self._suite_root)
                if py_dir is not None:
                    py = str(py_dir / 'pythonw.exe')
            py = py or sys.executable
            if spec.get('devModule'):
                return [py, '-m', spec['devModule']], root, f'源码模式 ({root.name})', False
            return [py, str(root / spec['devEntry'])], root, f'源码模式 ({root.name})', False

        # Local install dir
        local_dir = cfg.get('localDir') or spec.get('defaultLocalDir', '')
        info = scan_local_installation(spec, local_dir)
        if not info['found'] or not info.get('entry'):
            raise ValueError(f'在 {local_dir or "本机目录"} 未找到 {spec["name"]} 可执行程序。请点击 ⚙ 配置路径或切换到托管插件。')
        exe = Path(info['entry'])
        if spec.get('usesSharedPython'):
            plan = self._shared_python_launch(exe.parent, f'本机版 {info["current"]}')
            if plan:
                return plan
        if exe.suffix.lower() in ('.bat', '.cmd'):
            return ['cmd.exe', '/c', str(exe)], exe.parent, f'本机版 {info["current"]}', False
        return [str(exe)], exe.parent, f'本机版 {info["current"]}', False

    def focus(self, tool_id: str) -> bool:
        with self._lock:
            rec = self._procs.get(tool_id)
        if not rec or rec['proc'] is None or rec['proc'].poll() is not None:
            return False
        return _focus_windows_for_pid(rec['proc'].pid)

    def launch(self, spec: dict, cfg: dict, shared_engines: dict[str, str], theme_variant: str, force_new: bool = False) -> dict:
        tid = spec['id']
        if not force_new:
            with self._lock:
                existing = self._procs.get(tid)
            if existing and existing['proc'] is not None and existing['proc'].poll() is None:
                focused = _focus_windows_for_pid(existing['proc'].pid)
                return {'alreadyRunning': True, 'focused': focused, 'pid': existing['proc'].pid, 'label': existing['label']}

        cmd, cwd, label, use_shell_open = self.resolve_plan(spec, cfg)
        env = self._build_env(shared_engines, theme_variant)
        if use_shell_open:
            os.startfile(cmd[0])
            return {'alreadyRunning': False, 'pid': None, 'label': label}

        exe_low = Path(cmd[0]).name.lower()
        hide_console = sys.platform == 'win32' and exe_low in ('cmd.exe', 'python.exe')
        flags = subprocess.CREATE_NO_WINDOW if hide_console else 0
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            creationflags=flags,
        )
        lines: deque[str] = deque(maxlen=400)
        lines.append(f'[PASS Studio] 启动独立窗口：{spec["name"]}（{label}）')
        lines.append(f'[PASS Studio] 命令：{" ".join(cmd)}')
        rec = {
            'proc': proc,
            'pid': proc.pid,
            'label': label,
            'cwd': str(cwd),
            'startedAt': datetime.now().astimezone().isoformat(),
            'exitCode': None,
            'lines': lines,
        }
        with self._lock:
            self._procs[tid] = rec

        def _pump():
            try:
                if proc.stdout:
                    for ln in proc.stdout:
                        lines.append(ln.rstrip())
            except OSError:
                pass
            code = proc.wait()
            with self._lock:
                rec['exitCode'] = code
                lines.append(f'[PASS Studio] 窗口进程已退出（退出码 {code}）')

        threading.Thread(target=_pump, daemon=True).start()
        if (
            sys.platform == 'win32'
            and theme_variant == 'light'
            and (spec.get('group') == 'pass' or spec.get('kind') == 'external')
            and tid != 'prosearch-pass'  # ProSearch already manages its own title bar and theme override.
        ):
            threading.Thread(target=_correct_light_title_bars, args=(proc,), daemon=True).start()
        return {'alreadyRunning': False, 'pid': proc.pid, 'label': label}

    def stop(self, tool_id: str) -> dict:
        with self._lock:
            rec = self._procs.get(tool_id)
        if not rec or rec['proc'] is None:
            return {}
        proc = rec['proc']
        if proc.poll() is None:
            if sys.platform == 'win32':
                subprocess.run(
                    ['taskkill.exe', '/PID', str(proc.pid), '/T', '/F'],
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            else:
                proc.terminate()
        return {}

    def status_all(self) -> dict[str, dict]:
        out = {}
        with self._lock:
            for tid, rec in self._procs.items():
                proc = rec['proc']
                running = proc is not None and proc.poll() is None
                out[tid] = {
                    'running': running,
                    'pid': rec['pid'],
                    'label': rec['label'],
                    'cwd': rec['cwd'],
                    'startedAt': rec['startedAt'],
                    'exitCode': None if running else (proc.returncode if proc else None),
                    'logs': list(rec['lines'])[-120:],
                }
        return out
