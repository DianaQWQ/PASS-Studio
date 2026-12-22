"""Move one verified result folder to the Windows Recycle Bin."""
import ctypes
import sys
from ctypes import wintypes
from uuid import UUID


def _guid(value):
    return (ctypes.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)


def _check(result):
    if result < 0:
        raise OSError(f'Windows 回收站操作失败（0x{result & 0xFFFFFFFF:08X}）。')


def _method(interface, slot, result_type, *parameters):
    table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(result_type, ctypes.c_void_p, *parameters)(table[slot])


def recycle(folder):
    if sys.platform != 'win32':
        raise OSError('移入回收站需要 Windows。')
    ole = ctypes.OleDLL('ole32')
    shell = ctypes.OleDLL('shell32')
    # IFileOperation runs in an STA. OleDLL checks the HRESULT of its functions.
    ole.CoInitializeEx(None, 2)
    operation = ctypes.c_void_p()
    item = ctypes.c_void_p()
    hresult = ctypes.c_long
    pointer = ctypes.c_void_p
    try:
        ole.CoCreateInstance(
            ctypes.byref(_guid('3ad05575-8857-4850-9277-11b85bdb8e09')), None, 1,
            ctypes.byref(_guid('947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8')), ctypes.byref(operation),
        )
        shell.SHCreateItemFromParsingName(
            ctypes.c_wchar_p(str(folder)), None,
            ctypes.byref(_guid('43826d1e-e718-42ee-bc55-a1e261c37bfe')), ctypes.byref(item),
        )
        recycle_on_delete = 0x00080000
        warn_on_permanent_delete = 0x4000
        silent = 0x0004 | 0x0010 | 0x0400  # Hide progress, ordinary confirmation and error UI.
        # Use the same Windows Shell operation as PrmWorkbench. Retain the Shell's
        # explicit warning if the volume cannot recycle the item.
        flags = recycle_on_delete | warn_on_permanent_delete | silent
        _check(_method(operation, 5, hresult, wintypes.DWORD)(operation, flags))  # SetOperationFlags
        _check(_method(operation, 18, hresult, pointer, pointer)(operation, item, None))  # DeleteItem
        _check(_method(operation, 21, hresult)(operation))  # PerformOperations
        aborted = wintypes.BOOL()
        _check(_method(operation, 22, hresult, ctypes.POINTER(wintypes.BOOL))(operation, ctypes.byref(aborted)))
        if aborted.value or folder.exists():
            raise OSError('Windows 未能将结果目录移入回收站。')
    finally:
        for interface in (item, operation):
            if interface:
                _method(interface, 2, wintypes.ULONG)(interface)  # Release
        ole.CoUninitialize()
