"""Separate, opt-in Windows operations. Never launch an elevated script or shell."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import stat
import subprocess

from . import confirm, native

DISM_ARGS = "/Online /Cleanup-Image /StartComponentCleanup /NoRestart"


class _RecycleInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("bytes", c.c_int64), ("count", c.c_int64)]


def _bin_count():
    query = native.function(native.shell, "SHQueryRecycleBinW", c.c_long, w.LPCWSTR, c.POINTER(_RecycleInfo))
    info = _RecycleInfo(c.sizeof(_RecycleInfo))
    hr = query(native.C_ROOT, c.byref(info))
    if hr or info.count < 0:
        raise OSError(f"无法查询 C 盘回收站，HRESULT 0x{hr & 0xffffffff:08X}")
    return info.count


def _empty_bin():
    empty = native.function(native.shell, "SHEmptyRecycleBinW", c.c_long, w.HWND, w.LPCWSTR, w.DWORD)
    # The console has already obtained a separate, explicit confirmation.
    hr = empty(None, native.C_ROOT, 1)  # SHERB_NOCONFIRMATION
    if hr:
        raise OSError(f"回收站操作未确认成功，HRESULT 0x{hr & 0xffffffff:08X}")


def _bin():
    count = _bin_count()
    if not count:
        print("C 盘回收站已经为空。")
        return 0
    message = (f"当前用户的 C 盘回收站在查询时有 {count:,} 项。\n"
               "将永久清空执行时其中的全部内容，包括刚放入的文件。请先检查回收站。")
    if not confirm.request("EMPTY C", message):
        print("已取消。")
        return 0
    if not _bin_count():
        print("确认期间 C 盘回收站已变空，未发出清空请求。")
        return 0
    _empty_bin()
    try:
        if _bin_count() == 0:
            print("已清空当前用户的 C 盘回收站。")
            return 0
    except OSError:
        pass
    print("已发出操作请求，无法核实回收站已空。请检查，勿直接重试。")
    return 3


def _system_executable(name):
    def directory(api):
        buffer = c.create_unicode_buffer(32768)
        get = native.function(native.kernel, api, w.UINT, w.LPWSTR, w.UINT)
        length = get(buffer, len(buffer))
        if not 0 < length < len(buffer):
            raise OSError("无法识别 Windows 系统目录。")
        return Path(buffer.value)

    windows = directory("GetSystemWindowsDirectoryW")
    system = directory("GetSystemDirectoryW")
    if (not windows.is_absolute() or windows.drive.startswith("\\")
            or system != windows / "System32" or name not in ("cleanmgr.exe", "Dism.exe")):
        raise native.UnsafePath("系统路径无法核实。")
    for part in (*reversed(system.parents), system):
        native.check_directory(part)
    exe = system / name
    info = exe.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & native.REPARSE:
        raise native.UnsafePath("无法核实系统程序。")
    return exe


class _ExecuteInfo(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("fMask", w.DWORD), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
        ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
        ("nShow", c.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", w.LPVOID),
        ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
        ("hIcon", w.HANDLE), ("hProcess", w.HANDLE),
    ]


def _elevate(exe, args):
    ole = c.WinDLL("ole32", use_last_error=True)
    init = native.function(ole, "CoInitializeEx", c.c_long, w.LPVOID, w.DWORD)
    uninit = native.function(ole, "CoUninitialize", None)
    execute = native.function(native.shell, "ShellExecuteExW", w.BOOL, c.POINTER(_ExecuteInfo))
    wait = native.function(native.kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    result = native.function(native.kernel, "GetExitCodeProcess", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
    request = _ExecuteInfo()
    request.cbSize = c.sizeof(request)
    request.fMask = 0x40 | 0x100  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
    request.lpVerb = "runas"
    request.lpFile = str(exe)
    request.lpParameters = args
    request.lpDirectory = str(exe.parent)
    request.nShow = 1
    if init(None, 6) < 0:  # COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE
        raise OSError("系统维护初始化失败。")
    try:
        if not execute(c.byref(request)):
            raise c.WinError(c.get_last_error())
        if not request.hProcess:
            raise OSError("无法核实 DISM 进程，请检查系统状态。")
        try:
            code = w.DWORD()
            if wait(request.hProcess, 0xFFFFFFFF) != 0 or not result(request.hProcess, c.byref(code)):
                raise OSError("无法核实 DISM 退出状态，请检查系统状态。")
            return code.value
        finally:
            native.close(request.hProcess)
    finally:
        uninit()


def _components():
    exe = _system_executable("Dism.exe")
    if not exe.is_absolute() or exe.drive.upper() != "C:":
        print("Windows 未确认位于 C 盘，未启动组件维护。")
        return 1
    message = ("DISM 会立即清理 C 盘已被取代的 Windows 旧组件，不等待常规保留期。可能耗时较长。\n"
               f"将单独请求管理员权限运行 {exe} {DISM_ARGS}")
    if not confirm.request("DISM", message):
        print("已取消。")
        return 0
    print("正在等待系统维护结果，请勿关闭窗口。")
    code = _elevate(exe, DISM_ARGS)
    if code == 0:
        print("DISM 成功，退出码 0。")
        return 0
    if code == 3010:
        print("DISM 成功，退出码 3010。请保存工作后手动重启。")
        return 0
    print(f"DISM 失败，退出码 {code}。请检查 Windows 的 Logs\\DISM\\dism.log。")
    return 1


def choose(choice):
    try:
        if choice == "B":
            return _bin()
        if choice == "D":
            return _components()
        if choice != "S":
            return 1
        print("将在 Windows 磁盘清理中选择系统临时文件、更新清理或缩略图等可用项目。")
        print("请自行核对每个勾选项，特别是回收站和个人文件。")
        if input("输入 OPEN 打开 C 盘磁盘清理，其他输入取消  ").strip() != "OPEN":
            print("已取消。")
            return 0
        exe = _system_executable("cleanmgr.exe")
        subprocess.Popen([str(exe), "/d", "C"], cwd=exe.parent)
        print("已打开磁盘清理。选择与执行结果请在系统界面中核对。")
        return 0
    except confirm.DesktopError as exc:
        print(exc)
        return 1
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1223:
            print("已取消系统授权。")
            return 0
        print(f"操作未确认成功，请检查系统状态。{exc}")
        return 1
