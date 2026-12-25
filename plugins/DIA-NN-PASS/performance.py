"""Read Windows processor-group, memory and DIA-NN process counters."""

import ctypes as ct
from ctypes import wintypes as wt
import time


class MemoryStatus(ct.Structure):
    _fields_ = [
        ('length', wt.DWORD), ('load', wt.DWORD),
        ('total', ct.c_uint64), ('available', ct.c_uint64),
        ('other', ct.c_uint64 * 5),
    ]


class ProcessMemory(ct.Structure):
    _fields_ = [
        ('length', wt.DWORD), ('faults', wt.DWORD),
        ('peakWorkingSet', ct.c_size_t), ('workingSet', ct.c_size_t),
        ('other', ct.c_size_t * 6),
    ]


class IoCounters(ct.Structure):
    _fields_ = [('operations', ct.c_uint64 * 3), ('bytes', ct.c_uint64 * 3)]


class CounterValue(ct.Structure):
    # PDH_FMT_COUNTERVALUE's union is eight bytes with eight-byte alignment.
    _fields_ = [('status', wt.DWORD), ('value', ct.c_double)]


def native(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


class PerformanceMonitor:
    def __init__(self):
        kernel = ct.WinDLL('kernel32')
        pdh = ct.WinDLL('pdh')
        handle = wt.HANDLE
        pointer = ct.POINTER
        filetime = pointer(wt.FILETIME)
        group_count = native(kernel, 'GetActiveProcessorGroupCount', wt.WORD)
        group_size = native(kernel, 'GetActiveProcessorCount', wt.DWORD, wt.WORD)
        self.groups = [group_size(group) for group in range(group_count())]
        self.memory = native(kernel, 'GlobalMemoryStatusEx', wt.BOOL, pointer(MemoryStatus))
        self.open_process = native(kernel, 'OpenProcess', handle, wt.DWORD, wt.BOOL, wt.DWORD)
        self.close_handle = native(kernel, 'CloseHandle', wt.BOOL, handle)
        self.process_times = native(kernel, 'GetProcessTimes', wt.BOOL, handle, *([filetime] * 4))
        self.process_memory = native(kernel, 'K32GetProcessMemoryInfo', wt.BOOL,
                                     handle, pointer(ProcessMemory), wt.DWORD)
        self.process_io = native(kernel, 'GetProcessIoCounters', wt.BOOL, handle, pointer(IoCounters))
        open_query = native(pdh, 'PdhOpenQueryW', wt.LONG, wt.LPCWSTR, ct.c_size_t, pointer(handle))
        add_counter = native(pdh, 'PdhAddEnglishCounterW', wt.LONG,
                             handle, wt.LPCWSTR, ct.c_size_t, pointer(handle))
        self.collect = native(pdh, 'PdhCollectQueryData', wt.LONG, handle)
        self.counter_value = native(pdh, 'PdhGetFormattedCounterValue', wt.LONG,
                                    handle, wt.DWORD, pointer(wt.DWORD), pointer(CounterValue))
        self.close_query = native(pdh, 'PdhCloseQuery', wt.LONG, handle)
        self.query = handle()
        self.counters = {}
        if open_query(None, 0, ct.byref(self.query)) == 0:
            for key, instance in enumerate(['_Total', *(f'{g},_Total' for g in range(len(self.groups)))]):
                counter = handle()
                if add_counter(self.query, rf'\Processor Information({instance})\% Processor Time',
                               0, ct.byref(counter)) == 0:
                    self.counters[key - 1] = counter
            self.collect(self.query)
        self.previous = {}
        self.last = None

    def close(self):
        if self.query:
            self.close_query(self.query)
            self.query = wt.HANDLE()

    def read_process(self, pid):
        handle = self.open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            born, exited, kernel, user = (wt.FILETIME() for _ in range(4))
            if not self.process_times(handle, ct.byref(born), ct.byref(exited),
                                      ct.byref(kernel), ct.byref(user)) or exited.dwHighDateTime:
                return None
            def ticks(value):
                return (value.dwHighDateTime << 32) | value.dwLowDateTime

            memory, io = ProcessMemory(length=ct.sizeof(ProcessMemory)), IoCounters()
            working_set = memory.workingSet if self.process_memory(handle, ct.byref(memory), memory.length) else None
            transfers = tuple(io.bytes[:2]) if self.process_io(handle, ct.byref(io)) else None
            return ticks(born), (ticks(kernel) + ticks(user)) / 10_000_000, working_set, transfers
        finally:
            self.close_handle(handle)

    def sample(self, tasks, threads):
        now = time.monotonic()
        interval = now - self.last if self.last is not None else 0
        valid_interval = 0.2 <= interval <= 7
        self.last = now
        cpu = {}
        if self.counters and self.collect(self.query) == 0 and valid_interval:
            for key, counter in self.counters.items():
                result = CounterValue()
                if self.counter_value(counter, 0x200, None, ct.byref(result)) == 0 and result.status in (0, 1):
                    cpu[key] = round(result.value, 1)
        memory = MemoryStatus(length=ct.sizeof(MemoryStatus))
        available = self.memory(ct.byref(memory))
        processes, previous = [], {}
        for task in tasks:
            pid = task['pid']
            current = self.read_process(pid)
            result = dict(pid=pid, name=task['name'], stage=task['stage'], threads=threads,
                          cpuEquivalent=None, memory=None, readRate=None, writeRate=None)
            if current is not None:
                born, seconds, result['memory'], transfers = current
                old = self.previous.get(pid)
                if valid_interval and old and old[0] == born:
                    result['cpuEquivalent'] = round((seconds - old[1]) / interval, 1)
                    if transfers is not None and old[3] is not None:
                        result['readRate'], result['writeRate'] = [
                            round((current_bytes - last_bytes) / interval)
                            for current_bytes, last_bytes in zip(transfers, old[3])
                        ]
                previous[pid] = current
            processes.append(result)
        self.previous = previous
        return dict(cpu=cpu.get(-1), logical=sum(self.groups),
                    groups=[dict(id=g, logical=size, cpu=cpu.get(g)) for g, size in enumerate(self.groups)],
                    memory=dict(used=memory.total - memory.available, total=memory.total) if available else None,
                    processes=processes)
