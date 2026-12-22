"""Read-only process sampling for the desktop; never changes runner lifetime."""
import os
import sys
import time


def windows_processes():
    if sys.platform != 'win32':
        return []
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.WinDLL('kernel32', use_last_error=True)
    psapi = c.WinDLL('psapi', use_last_error=True)

    class Entry(c.Structure):
        _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD),
                    ('heap', c.c_size_t), ('module', w.DWORD), ('threads', w.DWORD),
                    ('parent', w.DWORD), ('priority', w.LONG), ('flags', w.DWORD), ('exe', w.WCHAR * 260)]

    class Memory(c.Structure):
        _fields_ = [('size', w.DWORD), ('faults', w.DWORD)] + [(name, c.c_size_t) for name in
                    ('peak', 'working', 'pool_peak', 'pool', 'nonpool_peak', 'nonpool', 'page', 'page_peak')]

    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [w.HANDLE, c.POINTER(Entry)]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetProcessTimes.argtypes = [w.HANDLE] + [c.POINTER(w.FILETIME)] * 4
    psapi.GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(Memory), w.DWORD]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == c.c_void_p(-1).value:
        return []
    entries = []
    try:
        entry = Entry(); entry.size = c.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, c.byref(entry))
        while more:
            entries.append((entry.pid, entry.parent, entry.exe))
            more = kernel.Process32NextW(snapshot, c.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    descendants = {os.getpid()}
    while True:
        expanded = descendants | {pid for pid, parent, _ in entries if parent in descendants}
        if expanded == descendants:
            break
        descendants = expanded
    result = []
    for pid, parent, name in entries:
        if pid not in descendants or (pid != os.getpid() and name.casefold() not in {'rscript.exe', 'rterm.exe', 'r.exe'}):
            continue
        handle = kernel.OpenProcess(0x410, False, pid)
        if not handle:
            continue
        try:
            created, exited, system, user = (w.FILETIME() for _ in range(4))
            if not kernel.GetProcessTimes(handle, c.byref(created), c.byref(exited), c.byref(system), c.byref(user)):
                continue
            ticks = lambda ft: (ft.dwHighDateTime << 32) + ft.dwLowDateTime
            memory = Memory(); memory.size = c.sizeof(memory)
            rss = memory.working if psapi.GetProcessMemoryInfo(handle, c.byref(memory), c.sizeof(memory)) else None
            result.append(dict(pid=pid, created=ticks(created), group='python' if pid == os.getpid() else 'r',
                               cpu=(ticks(system) + ticks(user)) / 1e7, rss=rss))
        finally:
            kernel.CloseHandle(handle)
    return result


class ResourceSampler:
    def __init__(self, reader=windows_processes, clock=time.monotonic):
        self.reader, self.clock = reader, clock
        self.job = None
        self.previous = {}
        self.peaks = {}
        self.last_time = None
        self.value = None
        self.finalized = False

    def sample(self, job_id, running):
        if self.job == job_id and not running and self.finalized and self.value is not None:
            return self.value
        if self.job != job_id:
            self.previous = {}; self.peaks = {}; self.last_time = None
            self.job = job_id
            self.finalized = False
        now = self.clock()
        elapsed = now - self.last_time if self.last_time is not None else None
        try:
            rows = {r['pid']: r for r in self.reader()}
        except (OSError, ValueError, AttributeError):
            rows = {}
        result = {}
        for group in ('python', 'r'):
            own = [r for r in rows.values() if r['group'] == group]
            rss = sum(r['rss'] for r in own) if own and all(r['rss'] is not None for r in own) else None
            comparable = [r for r in own if r['pid'] in self.previous and self.previous[r['pid']]['created'] == r['created']]
            cpu = sum(max(0, r['cpu'] - self.previous[r['pid']]['cpu']) for r in comparable) / elapsed * 100 if elapsed and comparable else None
            if rss is not None:
                self.peaks[group] = max(rss, self.peaks.get(group, 0))
            result[group] = dict(processes=len(own), cpu_percent=cpu, rss_bytes=rss, peak_rss_bytes=self.peaks.get(group))
        self.previous, self.last_time = rows, now
        self.finalized = not running
        self.value = {**result, 'scope': 'Python 主进程 + R 后代进程；按唯一 PID 采样；内存为进程 RSS，含共享页，非任务独占；峰值为本任务期间采样峰值。CPU 100% 表示占满一个逻辑核。未捕获的短进程无指标；任务结束后保留末次采样。'}
        return self.value
