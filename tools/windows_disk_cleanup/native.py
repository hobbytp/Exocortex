"""Read-only Windows discovery and handle metadata shared with local cleanup."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import Path
import stat
import struct
import sys
import uuid

C_ROOT = "C:\\"
READ_ATTRIBUTES = 0x80
SHARE_READ_WRITE = 3
INVALID_HANDLE = w.HANDLE(-1).value
OPEN_REPARSE_POINT = 0x00200000
BACKUP_SEMANTICS = 0x02000000
REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT
OFFLINE = stat.FILE_ATTRIBUTE_OFFLINE
# FILE_ATTRIBUTE_RECALL_ON_OPEN and FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS.
NONLOCAL = OFFLINE | REPARSE | 0x40000 | 0x400000
PROTECTED = stat.FILE_ATTRIBUTE_READONLY | stat.FILE_ATTRIBUTE_SYSTEM | NONLOCAL


class UnsafePath(OSError):
    """Cannot prove that this entry is an ordinary object in the permitted tree."""


def function(library, name, result, *args):
    fn = getattr(library, name)
    fn.restype = result
    fn.argtypes = args
    return fn


if os.name == "nt":
    kernel = c.WinDLL("kernel32", use_last_error=True)
    shell = c.WinDLL("shell32", use_last_error=True)
    _open = function(kernel, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                     w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    close = function(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    _final = function(kernel, "GetFinalPathNameByHandleW", w.DWORD, w.HANDLE,
                      w.LPWSTR, w.DWORD, w.DWORD)
    _info = function(kernel, "GetFileInformationByHandle", w.BOOL, w.HANDLE, w.LPVOID)
    _basic = function(kernel, "GetFileInformationByHandleEx", w.BOOL, w.HANDLE,
                      c.c_int, w.LPVOID, w.DWORD)


def require_windows():
    if (os.name != "nt" or sys.getwindowsversion().build < 22000
            or sys.getwindowsversion().product_type != 1 or c.sizeof(c.c_void_p) != 8):
        raise OSError("需要 Windows 11 和 64 位 Python")
    if function(kernel, "GetDriveTypeW", w.UINT, w.LPCWSTR)(C_ROOT) != 3:
        raise UnsafePath("C 盘并非本地固定磁盘")


def _known_folder(identifier):
    get = function(shell, "SHGetKnownFolderPath", c.c_long, w.LPCVOID, w.DWORD,
                   w.HANDLE, c.POINTER(w.LPWSTR))
    free = function(c.WinDLL("ole32"), "CoTaskMemFree", None, w.LPVOID)
    value = w.LPWSTR()
    try:
        # KF_FLAG_DONT_VERIFY. We validate the path ourselves, without creating it.
        hr = get(uuid.UUID(identifier).bytes_le, 0x4000, None, c.byref(value))
        if hr != 0 or not value.value:
            raise UnsafePath("无法确定当前用户目录")
        return Path(value.value)
    finally:
        free(value)


def validate_locations(profile, local):
    if (profile.parent != Path("C:/Users") or local != profile / "AppData/Local"
            or profile.name in {".", ".."} or profile.name.endswith((" ", "."))
            or ":" in profile.name):
        raise UnsafePath("仅支持 C 盘标准用户目录")
    return local


def local_directory():
    require_windows()
    profile = _known_folder("5e6c858f-0e22-4760-9afe-ea3317b67173")
    local = _known_folder("f1b32785-6fba-4fcf-9d55-7b8e7f157091")
    validate_locations(profile, local)
    for path in (*reversed(local.parents), local):
        check_directory(path)
    return local


def program_data_directory():
    require_windows()
    path = _known_folder("62ab5d82-fdc1-4dc3-a9dd-070d1d495d97")
    if path != Path("C:/ProgramData"):
        raise UnsafePath("无法核实 C 盘共享数据目录")
    return path


def safe_component(name):
    return name not in (".", "..") and ":" not in name and not name.endswith((" ", "."))


def extended_path(path):
    """Use one Win32 spelling for enumeration, handle opens and verification."""
    if (not path.is_absolute() or path.drive.startswith("\\")
            or not all(safe_component(part) for part in path.parts[1:])):
        raise UnsafePath()
    return "\\\\?\\" + str(path)


def check_directory(path):
    info = os.lstat(extended_path(path))
    if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & NONLOCAL:
        raise UnsafePath("目录不是普通本地目录")


class _Process(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", c.c_size_t),
        ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD),
        ("priority", w.LONG), ("flags", w.DWORD), ("name", w.WCHAR * 260),
    ]


def processes():
    """A failed or truncated enumeration cannot establish that an app is closed."""
    snapshot = function(kernel, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
    first = function(kernel, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(_Process))
    advance = function(kernel, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(_Process))
    handle = snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle == INVALID_HANDLE:
        raise c.WinError(c.get_last_error())
    try:
        entry = _Process(c.sizeof(_Process))
        if not first(handle, c.byref(entry)):
            raise c.WinError(c.get_last_error())
        found = {entry.name.lower()}
        while advance(handle, c.byref(entry)):
            found.add(entry.name.lower())
        error = c.get_last_error()
        if error != 18:  # ERROR_NO_MORE_FILES
            raise c.WinError(error)
        return found
    finally:
        close(handle)


class _FileInfo(c.Structure):
    _fields_ = [
        ("attributes", w.DWORD), ("created", w.FILETIME), ("accessed", w.FILETIME),
        ("modified", w.FILETIME), ("volume", w.DWORD), ("size_high", w.DWORD),
        ("size_low", w.DWORD), ("links", w.DWORD), ("index_high", w.DWORD),
        ("index_low", w.DWORD),
    ]


class _BasicInfo(c.Structure):
    _fields_ = [(name, c.c_int64) for name in ("created", "accessed", "modified", "changed")] + [
        ("attributes", w.DWORD)]


@dataclass(frozen=True, slots=True)
class FileState:
    volume: int
    index: int
    size: int
    attributes: int
    created: int
    modified: int
    changed: int


@contextmanager
def opened(path, *, access=READ_ATTRIBUTES, sharing=7, directory=False):
    """Open an existing entry without dereferencing the final component."""
    flags = OPEN_REPARSE_POINT | (BACKUP_SEMANTICS if directory else 0)
    raw = extended_path(path)
    handle = _open(raw, access, sharing, None, 3, flags, None)
    if handle == INVALID_HANDLE:
        raise c.WinError(c.get_last_error())
    try:
        # Reject redirected ancestors as well, before enumerating or changing anything.
        # Size in Windows WCHARs, including surrogate pairs and the terminator.
        buf = c.create_unicode_buffer(raw)
        length = _final(handle, buf, len(buf), 0)
        if not length:
            raise c.WinError(c.get_last_error())
        if length >= len(buf) or os.path.normcase(buf.value) != os.path.normcase(raw):
            raise UnsafePath()
        yield handle
    finally:
        if not close(handle):
            raise c.WinError(c.get_last_error())


def information(handle):
    info = _FileInfo()
    if not _info(handle, c.byref(info)):
        raise c.WinError(c.get_last_error())
    return info


class DirectoryReader:
    """Sequential FILE_ID_BOTH_DIR_INFO enumeration, one buffer per scan.

    On 64-bit Windows the header has NextEntryOffset at 0, AllocationSize at 48,
    FileAttributes at 56, FileNameLength at 60, FileId at 96 and FileName at 104.
    Reading these together avoids opening every file, including cloud placeholders.
    """

    _header = struct.Struct("<I44xqII32xQ")

    def __init__(self, drive):
        with opened(drive, directory=True) as handle:
            self.volume = information(handle).volume
        self.buffer = c.create_string_buffer(65536)

    def entries(self, path, expected_id=None):
        with opened(path, access=READ_ATTRIBUTES | 1, directory=True) as handle:  # FILE_LIST_DIRECTORY
            info = information(handle)
            index = info.index_high << 32 | info.index_low
            if (info.volume != self.volume or not index or info.attributes & NONLOCAL
                    or not info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY
                    or (expected_id is not None and expected_id != index)):
                raise UnsafePath()
            buffer = self.buffer
            while _basic(handle, 10, buffer, len(buffer)):  # FileIdBothDirectoryInfo
                offset = 0
                while True:
                    step, allocated, attrs, length, file_id = self._header.unpack_from(buffer, offset)
                    start = offset + self._header.size
                    if (not length or length % 2 or start + length > len(buffer)
                            or (step and (step < self._header.size + length or start + step > len(buffer)))):
                        raise UnsafePath()
                    name = c.wstring_at(c.addressof(buffer) + start, length // 2)
                    if name not in (".", ".."):
                        yield name, allocated, attrs, file_id
                    if not step:
                        break
                    offset += step
            code = c.get_last_error()
            if code != 18:  # ERROR_NO_MORE_FILES
                raise c.WinError(code)


@contextmanager
def directory(path):
    """Deny sharing for rename/delete while inspecting this directory."""
    with opened(path, directory=True, sharing=SHARE_READ_WRITE) as handle:
        info = information(handle)
        if not info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY or info.attributes & NONLOCAL:
            raise UnsafePath()
        yield info


def file_state(handle):
    info = information(handle)
    basic = _BasicInfo()
    if not _basic(handle, 0, c.byref(basic), c.sizeof(basic)):  # FileBasicInfo
        raise c.WinError(c.get_last_error())
    index = info.index_high << 32 | info.index_low
    if (info.links != 1 or not index or info.attributes != basic.attributes
            or info.attributes & (PROTECTED | stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_DEVICE)):
        raise UnsafePath()

    def ns(ticks):
        return (ticks - 116444736000000000) * 100

    return FileState(info.volume, index, info.size_high << 32 | info.size_low, info.attributes,
                     ns(basic.created), ns(basic.modified), ns(basic.changed))
