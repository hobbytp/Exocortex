"""Interactive entry point for the person at the Windows console."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_disk_cleanup import confirm, native, preview, scan


def details(plan):
    print("\n以下路径相对于当前用户的 AppData\\Local。")
    for number, item in enumerate(plan.items, 1):
        if number > 1 and (number - 1) % 20 == 0:
            if input("输入 N 继续查看，直接回车返回菜单  ").strip().upper() != "N":
                return
        relative = str(item.path.relative_to(plan.local))
        print(f"{number:>4}   {preview.size(item.state.size):>12}   {relative if relative.isprintable() else repr(relative)}")
    if not plan.items:
        print("没有可查看的候选文件。")


def _choose():
    print("\n普通清理    1 临时文件    2 Edge    3 Chrome    A 全部普通项")
    print("查看        L 候选明细    R 重新扫描    I 只读分析大目录占用")
    print("共享下载    N 单独核对 NVIDIA 旧安装包（不含解压数据和日志）")
    print("单独操作    B 清空 C 盘回收站    S 打开磁盘清理    D 维护系统组件")
    return input("\n请选择一项，直接回车退出  ").strip().upper()


def _installers():
    from windows_disk_cleanup import nvidia, remove

    plan = nvidia.collect()
    preview.display_installers(plan)
    if plan.blocked or not plan.items:
        print("本轮未执行 NVIDIA 专项删除。")
        return 3 if plan.limited else 0
    print(f"\n本次候选相对于 C:\\ProgramData\\{nvidia.GRD}。")
    for item in plan.items:
        print(f"  {preview.size(item.state.size):>12}  {item.path.parent.name}\\{item.path.name}")
    message = (f"将永久删除全机用户共享的 {len(plan.items)} 个 NVIDIA 旧驱动安装包，"
               f"逻辑大小 {preview.size(plan.summary()['bytes'])}。\n"
               "文件不进回收站。离线重装这些版本时可能需要重新下载。\n"
               "请确认下载和安装已结束，其他用户也不再需要这些安装包。保留解压数据和日志。")
    if not confirm.request("NVIDIA", message):
        print("已取消，未执行清理。")
        return 0
    return remove.clean_installers(plan)


def session(ordinary, system):
    """One explicit action per session. A rescan always discards the previous plan."""
    try:
        while True:
            print("\n正在检查 C 盘当前用户的临时文件与浏览器缓存…")
            plan = scan.collect()
            preview.display(plan)
            choice = _choose()
            while choice == "L":
                details(plan)
                choice = _choose()
            if choice == "I":
                preview.analyze()
                continue
            if choice != "R":
                break
        if choice in ("B", "S", "D"):
            return system(choice)
        if choice == "N":
            return _installers()
        categories = {"1": ("temp",), "2": ("edge",), "3": ("chrome",), "A": tuple(scan.LABELS)}.get(choice)
        if not categories:
            print("已退出，未执行清理。")
            return 0
        selected = [i for i in plan.items if i.category in categories]
        if not selected:
            print("所选范围没有可处理的文件。")
            return 3 if any(scan.LIMITS.intersection(plan.skipped[k]) for k in categories) else 0
        names = "、".join(scan.LABELS[k] for k in categories)
        total = preview.size(sum(item.state.size for item in selected))
        message = (f"将永久删除 C 盘{names}中本轮列出的 {len(selected):,} 个文件，估算 {total}。\n"
                   "文件不会进入回收站。请确认没有需要保留的内容。")
        if not confirm.request("CLEAN", message):
            print("已取消，未执行清理。")
            return 0
        return ordinary(plan, categories)
    except (EOFError, KeyboardInterrupt):
        print("\n已中止，不会继续处理。已执行的操作无法撤销。")
        return 1
    except confirm.DesktopError as exc:
        print(exc)
        return 1
    except OSError:
        print(scan.FAILED)
        return 1


def _console():
    if sys.platform != "win32" or not sys.stdin.isatty() or not sys.stdout.isatty():
        return False
    import ctypes
    from ctypes import wintypes
    import msvcrt

    mode = wintypes.DWORD()
    get_mode = native.function(native.kernel, "GetConsoleMode", wintypes.BOOL,
                               wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    return all(get_mode(msvcrt.get_osfhandle(stream.fileno()), ctypes.byref(mode))
               for stream in (sys.stdin, sys.stdout))


def main():
    if len(sys.argv) != 1:
        sys.exit("本地清理不接受命令行参数。")
    if not _console():
        sys.exit("需要本地交互控制台，请直接双击 cleanup.bat。")
    try:
        native.require_windows()
    except OSError:
        sys.exit(scan.FAILED)
    if native.shell.IsUserAnAdmin():
        sys.exit("请使用普通权限启动。组件维护会单独请求管理员权限。")
    from windows_disk_cleanup.maintenance import choose
    from windows_disk_cleanup.remove import clean
    return session(clean, choose)


if __name__ == "__main__":
    sys.exit(main())
