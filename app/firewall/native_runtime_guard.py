"""Verify the managed WinDivert pair before allowing Windows to consume it.

These code-owned pins identify the reviewed official 2.2.2 files. They are not
read from an adjacent mutable manifest. Updating either file requires an
explicit pin rotation and the provenance consistency test. This guard verifies
on-disk inputs; it does not attest a driver already loaded by Windows.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import stat
from typing import Iterator


WINDIVERT_VERSION = "2.2.2"
MANAGED_PINS = {
    "WinDivert.dll": (47616, "c1e060ee19444a259b2162f8af0f3fe8c4428a1c6f694dce20de194ac8d7d9a2"),
    "WinDivert64.sys": (94144, "8da085332782708d8767bcace5327a6ec7283c17cfb85e40b03cd2323a90ddc2"),
}
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800
_REPARSE_POINT = 0x400
_DIRECTORY = 0x10


class NativeRuntimeVerificationError(OSError):
    """The native runtime was not admitted through the managed-file boundary."""


class _FileInformation(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD),
        ("creation_time", wintypes.FILETIME),
        ("access_time", wintypes.FILETIME),
        ("write_time", wintypes.FILETIME),
        ("volume_serial", wintypes.DWORD),
        ("size_high", wintypes.DWORD),
        ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD),
        ("index_high", wintypes.DWORD),
        ("index_low", wintypes.DWORD),
    ]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise NativeRuntimeVerificationError(message)


def _managed_root() -> Path:
    # PyInstaller sets __file__ inside its private extraction root. Both native
    # files are collected next to this module's package, also in source mode.
    return Path(os.path.abspath(__file__)).parent


def _ordinary_file(path: Path, expected_size: int) -> None:
    for ancestor in reversed(path.parents):
        metadata = ancestor.lstat()
        _require(stat.S_ISDIR(metadata.st_mode)
                 and not getattr(metadata, "st_file_attributes", 0) & _REPARSE_POINT,
                 "Native runtime directory is redirected or not an ordinary directory")
    metadata = path.lstat()
    _require(stat.S_ISREG(metadata.st_mode)
             and not getattr(metadata, "st_file_attributes", 0) & _REPARSE_POINT
             and metadata.st_nlink == 1, "Native runtime file is redirected, linked or not regular")
    _require(metadata.st_size == expected_size, "Native runtime file size differs from its reviewed pin")


def _validated_paths(dll_path: str | os.PathLike[str]) -> tuple[Path, Path]:
    supplied = Path(dll_path)
    _require(supplied.is_absolute(), "Native runtime path must be absolute")
    root = _managed_root()
    paths = tuple(root / name for name in MANAGED_PINS)
    _require(os.path.normcase(os.path.abspath(supplied)) == os.path.normcase(str(paths[0])),
             "Native runtime must use the managed application directory")
    for path in paths:
        _ordinary_file(path, MANAGED_PINS[path.name][0])
    return paths


def _kernel32():
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32)
    specifications = {
        "CreateFileW": ([wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE], wintypes.HANDLE),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        "GetFileType": ([wintypes.HANDLE], wintypes.DWORD),
        "GetFileInformationByHandle": ([wintypes.HANDLE, ctypes.POINTER(_FileInformation)], wintypes.BOOL),
        "GetFinalPathNameByHandleW": ([wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD], wintypes.DWORD),
        "SetFilePointerEx": ([wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD], wintypes.BOOL),
        "ReadFile": ([wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p], wintypes.BOOL),
    }
    for name, (arguments, result) in specifications.items():
        function = getattr(kernel, name)
        function.argtypes, function.restype = arguments, result
    return kernel


def _identity(kernel, handle, path: Path, size: int) -> tuple[int, ...]:
    _require(kernel.GetFileType(handle) == 1, "Native input is not a disk file")
    information = _FileInformation()
    _require(bool(kernel.GetFileInformationByHandle(handle, ctypes.byref(information))),
             "Native input identity could not be read")
    _require(not information.attributes & (_REPARSE_POINT | _DIRECTORY) and information.links == 1,
             "Native input handle is redirected, linked or not regular")
    observed_size = (information.size_high << 32) | information.size_low
    _require(observed_size == size, "Locked native input has the wrong size")
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
    _require(0 < length < len(buffer), "Locked native input path is unavailable")
    final = buffer.value
    if final.startswith("\\\\?\\UNC\\"):
        final = "\\\\" + final[8:]
    elif final.startswith("\\\\?\\"):
        final = final[4:]
    _require(os.path.normcase(os.path.normpath(final)) == os.path.normcase(str(path)),
             "Locked native input resolved outside its managed path")
    return (information.volume_serial, information.index_high, information.index_low,
            information.write_time.dwHighDateTime, information.write_time.dwLowDateTime, observed_size)


def _verify_handle(kernel, handle, path: Path, expected: tuple[int, str]) -> tuple[int, ...]:
    size, expected_hash = expected
    before = _identity(kernel, handle, path, size)
    _require(bool(kernel.SetFilePointerEx(handle, 0, None, 0)), "Native input could not be rewound")
    buffer = ctypes.create_string_buffer(65536)
    count, total, digest = wintypes.DWORD(), 0, hashlib.sha256()
    while True:
        _require(bool(kernel.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None)),
                 "Locked native input could not be read")
        _require(count.value <= len(buffer), "Native input read exceeded its buffer")
        if not count.value:
            break
        total += count.value
        _require(total <= size, "Locked native input grew")
        digest.update(buffer.raw[:count.value])
    _require(total == size and digest.hexdigest() == expected_hash,
             "Native runtime bytes differ from the reviewed official release")
    _require(_identity(kernel, handle, path, size) == before, "Native input identity changed during verification")
    _ordinary_file(path, size)
    return before


@contextmanager
def locked_managed_windivert(dll_path: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold and hash both managed files through DLL or kernel-driver loading.

Only read sharing is allowed, so existing writers or replacement attempts fail.
Hashing reads the held Win32 handles, rather than reopening a pathname after
validation. No application DLL, driver, process or packet operation occurs here.
"""
    _require(os.name == "nt", "WinDivert verification requires Windows")
    paths = _validated_paths(dll_path)
    kernel, held = _kernel32(), []
    try:
        for path in paths:
            handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x80 | 0x00200000, None)
            _require(handle not in (None, 0, ctypes.c_void_p(-1).value),
                     "Native input cannot be locked against writes and replacement")
            held.append((path, handle))
        identities = [_verify_handle(kernel, handle, path, MANAGED_PINS[path.name]) for path, handle in held]
        yield paths[0]
        for (path, handle), identity in zip(held, identities):
            _require(_verify_handle(kernel, handle, path, MANAGED_PINS[path.name]) == identity,
                     "Native input identity changed while in use")
    finally:
        for _, handle in reversed(held):
            kernel.CloseHandle(handle)
