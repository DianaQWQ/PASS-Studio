"""Send verified local paths to the Windows Recycle Bin."""
import ctypes
from ctypes import wintypes
from uuid import UUID

FILE_OPERATION = "3ad05575-8857-4850-9277-11b85bdb8e09"
IID_FILE_OPERATION = "947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8"
IID_SHELL_ITEM = "43826d1e-e718-42ee-bc55-a1e261c37bfe"


def _guid(value):
    return (ctypes.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)


def _check(hr):
    if hr < 0:
        raise OSError(f"Windows 回收站操作失败（0x{hr & 0xffffffff:08X}）")


def _method(pointer, slot, returns, *arguments):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(returns, ctypes.c_void_p, *arguments)(table[slot])


def recycle(path):
    ole = ctypes.OleDLL("ole32")
    shell = ctypes.OleDLL("shell32")
    initialized = ole.CoInitializeEx(None, 2)
    operation, item = ctypes.c_void_p(), ctypes.c_void_p()
    ptr = ctypes.c_void_p
    hresult = ctypes.c_long
    try:
        ole.CoCreateInstance(ctypes.byref(_guid(FILE_OPERATION)), None, 1,
                             ctypes.byref(_guid(IID_FILE_OPERATION)), ctypes.byref(operation))
        shell.SHCreateItemFromParsingName(ctypes.c_wchar_p(str(path)), None,
                                          ctypes.byref(_guid(IID_SHELL_ITEM)), ctypes.byref(item))
        # IFileOperation::SetOperationFlags / DeleteItem / PerformOperations / GetAnyOperationsAborted.
        recycle_on_delete = 0x00080000
        # Ask the Shell to warn if recycling is unavailable for this location.
        silent = 0x0004 | 0x0010 | 0x0400 | 0x4000
        _check(_method(operation, 5, hresult, wintypes.DWORD)(operation, recycle_on_delete | silent))
        _check(_method(operation, 18, hresult, ptr, ptr)(operation, item, None))
        _check(_method(operation, 21, hresult)(operation))
        aborted = wintypes.BOOL()
        _check(_method(operation, 22, hresult, ctypes.POINTER(wintypes.BOOL))(operation, ctypes.byref(aborted)))
        if aborted.value or path.exists():
            raise OSError("Windows 未能将目录移入回收站")
    finally:
        for pointer in (item, operation):
            if pointer:
                _method(pointer, 2, wintypes.ULONG)(pointer)
        if initialized >= 0:
            ole.CoUninitialize()
