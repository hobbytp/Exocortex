"""Local consent for irreversible actions. Terminal input alone is insufficient."""
import ctypes as c
from ctypes import wintypes as w

from . import native

MB_OKCANCEL = 0x0001
MB_ICONWARNING = 0x0030
MB_DEFBUTTON2 = 0x0100
MB_SETFOREGROUND = 0x10000
IDOK, IDCANCEL = 1, 2


class DesktopError(OSError):
    """The desktop did not return a usable confirmation result."""


def request(word, message):
    print(message)
    if input(f"输入 {word} 继续到桌面确认，其他输入取消  ").strip() != word:
        return False

    # ConPTY can present genuine console handles. Require an independent choice.
    print("请在 Windows 桌面核对本次操作。默认取消。")
    flags = MB_OKCANCEL | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND
    try:
        show = native.function(c.WinDLL("user32", use_last_error=True), "MessageBoxW",
                               c.c_int, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT)
        result = show(None, message, "Exocortex · 确认本次 C 盘操作", flags)
    except (AttributeError, OSError) as exc:
        raise DesktopError("无法打开 Windows 桌面确认，未执行操作。") from exc
    if result == IDOK:
        return True
    if result == IDCANCEL:
        return False
    raise DesktopError("无法核实 Windows 桌面确认结果，未执行操作。")
