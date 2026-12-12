"""Handle-based removal for the interactive console only."""
from collections import Counter
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w
from itertools import groupby
import os
from pathlib import Path
import shutil

from . import native, nvidia, scan
from .preview import size

DELETE = 0x10000
FILE_DISPOSITION_INFO = 4
MESSAGES = {
    "changed": "已变化、消失或超出确认范围",
    "busy": "文件被占用",
    "denied": "拒绝访问",
    "unverified": "无法核实删除结果",
    "failed": "操作失败",
    **scan.REASONS,
}


def free_space():
    try:
        return shutil.disk_usage(native.C_ROOT).free
    except OSError:
        return None


def _permitted(item, plan):
    """Derive the allowlist again. Never take a caller's path as a new scan root."""
    try:
        relative = item.path.relative_to(plan.local)
    except ValueError:
        return False
    if not all(native.safe_component(part) for part in relative.parts):
        return False
    if item.category == "temp":
        return (len(relative.parts) >= 2 and relative.parts[0] == "Temp"
                and relative.suffix.lower() in (".tmp", ".temp")
                and max(item.state.created, item.state.modified) <= min(plan.threshold, scan.time_ns() - scan.AGE_NS))
    base, _ = scan.BROWSERS[item.category]
    if not relative.is_relative_to(base):
        return False
    parts = relative.relative_to(base).parts
    return (len(parts) >= 3 and scan.PROFILE.fullmatch(parts[0]) is not None
            and any(Path(*parts[1:-1]).is_relative_to(prefix) for prefix in scan.CACHES))


def _mark_delete(handle):
    setter = native.function(native.kernel, "SetFileInformationByHandle", w.BOOL,
                             w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
    disposition = c.c_ubyte(1)
    if not setter(handle, FILE_DISPOSITION_INFO, c.byref(disposition), c.sizeof(disposition)):
        raise c.WinError(c.get_last_error())


def _error(exc):
    if isinstance(exc, (FileNotFoundError, native.UnsafePath)):
        return "changed"
    if getattr(exc, "winerror", None) in (32, 33):
        return "busy"
    if isinstance(exc, PermissionError):
        return "denied"
    return "failed"


def _remove_one(item, *, recheck=None):
    try:
        with native.opened(item.path, access=DELETE | native.READ_ATTRIBUTES, sharing=0) as handle:
            if native.file_state(handle) != item.state:
                return "changed"
            if recheck is not None:
                reason = recheck(item)
                if reason:
                    return reason
            _mark_delete(handle)
    except OSError as exc:
        return _error(exc)
    try:
        os.lstat(native.extended_path(item.path))
    except OSError as exc:
        # Python also maps missing parents and overly long names to FileNotFoundError.
        if getattr(exc, "winerror", None) == 2:  # ERROR_FILE_NOT_FOUND
            return "deleted"
    return "unverified"


def _batch(plan, category, items):
    """Keep the entire parent chain open against rename while deleting a group."""
    result = Counter()
    remaining = len(items)
    try:
        with ExitStack() as pins:
            parent = None
            attempted = 0
            for item in items:
                if not _permitted(item, plan):
                    result["changed"] += 1
                    remaining -= 1
                    continue
                # Never open a parent derived from a rejected entry.
                if parent is None:
                    parent = plan.local
                    pins.enter_context(native.directory(parent))
                    for part in item.path.parent.relative_to(parent).parts:
                        parent = parent / part
                        pins.enter_context(native.directory(parent))
                if category in scan.BROWSERS and attempted % 64 == 0:
                    reason = scan.browser_blocks().get(category)
                    if reason:
                        result[reason] += remaining
                        remaining = 0
                        break
                outcome = _remove_one(item)
                attempted += 1
                result[outcome] += 1
                remaining -= 1
                if outcome == "deleted":
                    result["bytes"] += item.state.size
    except OSError as exc:
        result[_error(exc)] += remaining
    return result


def clean(plan, categories):
    try:
        if native.local_directory() != plan.local:
            raise native.UnsafePath()
    except OSError:
        print("用户目录无法复核，未执行删除。")
        return 1
    before = free_space()
    total = Counter()
    incomplete = False
    for category in categories:
        counts = Counter()
        items = [item for item in plan.items if item.category == category]
        for _, group in groupby(items, key=lambda item: str(item.path.parent)):
            # Detection invalidates this browser's entire remaining confirmation,
            # even if the browser exits again before the next directory.
            blocked = next((key for key in ("running", "process_unknown") if counts[key]), None)
            if blocked:
                counts[blocked] += sum(1 for _ in group)
            else:
                counts.update(_batch(plan, category, list(group)))
        print(f"\n{scan.LABELS[category]}  已删除 {counts['deleted']:,} 个，共 {size(counts['bytes'])}。")
        for reason, count in counts.items():
            if reason in MESSAGES and count:
                print(f"  {MESSAGES[reason]} × {count:,}")
        total.update(counts)
        if counts["deleted"] != len(items) or scan.LIMITS.intersection(plan.skipped[category]):
            incomplete = True
    return _report(total, before, incomplete)


def _report(total, before, incomplete):
    print(f"\n合计已删除 {total['deleted']:,} 个，文件逻辑大小 {size(total['bytes'])}。")
    after = free_space()
    if before is not None and after is not None:
        print(f"C 盘可用空间变化 {size(after - before)}（包含其他程序的读写影响）。")
    else:
        print("无法读取 C 盘可用空间变化。")
    if incomplete:
        print("有项目未能核实或处理，请查看上方原因。")
        return 3
    return 0


def _remove_installer(item):
    try:
        with nvidia.downloads() as root:
            if root is None or item.path.parent.parent != root:
                return "changed"
            with nvidia.inspect_group(root, item.path.parent.name) as current:
                if current != item:
                    return "changed"
                return _remove_one(current, recheck=nvidia.recheck)
    except OSError as exc:
        return _error(exc)


def clean_installers(plan):
    """Never extend local consent to newly eligible groups or other shared data."""
    if native.shell.IsUserAnAdmin():
        print("NVIDIA 专项只允许普通权限运行，未执行删除。")
        return 1
    if plan.blocked:
        print(f"暂停专项清理。{nvidia.BLOCKS[plan.blocked]}")
        return 3
    before = free_space()
    counts = Counter()
    for index, item in enumerate(plan.items):
        outcome = nvidia.process_block() or _remove_installer(item)
        if outcome in nvidia.BLOCKS:
            print(f"暂停专项清理。{nvidia.BLOCKS[outcome]} 剩余 {len(plan.items) - index} 个未处理。")
            break
        counts[outcome] += 1
        if outcome == "deleted":
            counts["bytes"] += item.state.size
    for reason, count in counts.items():
        if reason in MESSAGES and count:
            print(f"  {MESSAGES[reason]} × {count:,}")
    return _report(counts, before, plan.limited or counts["deleted"] != len(plan.items))
