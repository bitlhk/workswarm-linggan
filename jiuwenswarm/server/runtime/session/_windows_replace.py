"""Windows fallback for replacing session snapshots with competing readers."""

import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path


def try_replace_open_file(src: Path, dst: Path) -> bool:
    """Try an atomic replacement, returning False to resume normal retries."""
    # FileRenameInfoEx on supported Windows filesystems. Use the byte length
    # of the UTF-16 path, including both code units for non-BMP characters.
    path = os.path.abspath(dst)
    byte_count = len(path.encode("utf-16-le"))

    class RenameInfo(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("RootDirectory", wintypes.HANDLE),
            ("FileNameLength", wintypes.DWORD),
            ("FileName", wintypes.WCHAR * (byte_count // 2 + 1)),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    rename = kernel.SetFileInformationByHandle
    rename.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    rename.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    # DELETE access to our own staging file, share read/write/delete, OPEN_EXISTING.
    delete_access = 0x10000
    share_all = 7
    open_existing = 3
    file_rename_info_ex = 22
    handle = create(str(src), delete_access, share_all, None, open_existing, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return False
    try:
        # REPLACE_IF_EXISTS | POSIX_SEMANTICS. Do not override read-only attributes.
        info = RenameInfo(0x1 | 0x2, None, byte_count, path)
        # Reserve a gap between readers. A reader that does not share delete
        # cannot reopen the old snapshot between CreateFile and the rename.
        deadline = time.monotonic() + 0.5
        attempts = 0
        while time.monotonic() < deadline:
            target = create(str(dst), delete_access, share_all, None, open_existing, 0, None)
            if target != wintypes.HANDLE(-1).value:
                try:
                    return bool(rename(handle, file_rename_info_ex, ctypes.byref(info), ctypes.sizeof(info)))
                finally:
                    close(target)
            if ctypes.get_last_error() != 32:  # ERROR_SHARING_VIOLATION
                return False
            attempts += 1
            # Yield to short-lived readers and avoid spinning on long-lived handles.
            time.sleep(0.001 if attempts % 16 == 0 else 0)
        return False
    finally:
        close(handle)
