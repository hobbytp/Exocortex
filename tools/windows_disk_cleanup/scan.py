"""One allowlist for local and skill previews. Never read file contents."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import stat
from time import time_ns

from . import native

AGE_NS = 7 * 24 * 60 * 60 * 1_000_000_000
LABELS = {"temp": "临时文件", "edge": "Edge 缓存", "chrome": "Chrome 缓存"}
BROWSERS = {
    "edge": (Path("Microsoft/Edge/User Data"), "msedge.exe"),
    "chrome": (Path("Google/Chrome/User Data"), "chrome.exe"),
}
PROFILE = re.compile(r"Default|Profile [0-9]+")
CACHES = (Path("Cache/Cache_Data"), Path("Code Cache"))
REASONS = {
    "protected": "只读或系统文件",
    "recent": "未满 7 天",
    "unsafe": "链接或无法确认安全的目标",
    "unavailable": "无法访问或已变化",
    "running": "浏览器正在运行",
    "process_unknown": "无法判断浏览器状态",
}
LIMITS = {"unsafe", "unavailable", "running", "process_unknown"}
PARTIAL = "部分范围已跳过，估算仅包含本次可核实的候选文件。"
FAILED = "无法确认 Windows 11 当前账户或 C 盘标准目录，请在本机用普通账户运行。"


@dataclass(frozen=True, slots=True)
class Candidate:
    category: str
    path: Path
    state: native.FileState


@dataclass
class Plan:
    local: Path
    threshold: int
    items: list[Candidate] = field(default_factory=list)
    skipped: dict[str, Counter] = field(default_factory=lambda: {k: Counter() for k in LABELS})

    def summary(self):
        groups = {k: dict(files=0, bytes=0, skipped=dict(self.skipped[k])) for k in LABELS}
        for item in self.items:
            groups[item.category]["files"] += 1
            groups[item.category]["bytes"] += item.state.size
        return dict(read_only=True, deleted=0, categories=groups, files=len(self.items),
                    bytes=sum(row["bytes"] for row in groups.values()))

    @property
    def limited(self):
        return any(LIMITS.intersection(reasons) for reasons in self.skipped.values())


@contextmanager
def _optional_directory(parent, relative, skipped):
    """Missing cache roots are normal. Never follow a link to find a child."""
    with ExitStack() as stack:
        path = parent
        try:
            for part in relative.parts:
                path = path / part
                stack.enter_context(native.directory(path))
        except FileNotFoundError:
            path = None
        except native.UnsafePath:
            skipped["unsafe"] += 1
            path = None
        except OSError:
            skipped["unavailable"] += 1
            path = None
        yield path


def _inspect(plan, category, folder, entry, todo):
    skipped = plan.skipped[category]
    attrs = entry.stat(follow_symlinks=False).st_file_attributes
    if attrs & (native.REPARSE | native.OFFLINE) or not native.safe_component(entry.name):
        skipped["unsafe"] += 1
        return
    # Keep normal drive paths in the plan even when scandir uses an extended path.
    path = folder / entry.name
    if attrs & stat.FILE_ATTRIBUTE_DIRECTORY:
        todo.append(path)
        return
    if category == "temp" and path.suffix.lower() not in (".tmp", ".temp"):
        return
    if attrs & native.PROTECTED:
        skipped["protected"] += 1
        return
    with native.opened(path) as handle:
        state = native.file_state(handle)
    if category == "temp" and max(state.created, state.modified) > plan.threshold:
        skipped["recent"] += 1
        return
    plan.items.append(Candidate(category, path, state))


def _walk(plan, category, root):
    skipped = plan.skipped[category]
    todo = [root]
    while todo:
        folder = todo.pop()
        try:
            with native.directory(folder), os.scandir(native.extended_path(folder)) as entries:
                for entry in entries:
                    try:
                        _inspect(plan, category, folder, entry, todo)
                    except native.UnsafePath:
                        skipped["unsafe"] += 1
                    except OSError:
                        skipped["unavailable"] += 1
        except FileNotFoundError:
            if folder != root:
                skipped["unavailable"] += 1
        except native.UnsafePath:
            skipped["unsafe"] += 1
        except OSError:
            skipped["unavailable"] += 1


def _browser(plan, category):
    base, _ = BROWSERS[category]
    skipped = plan.skipped[category]
    with _optional_directory(plan.local, base, skipped) as data:
        if data is None:
            return
        try:
            with os.scandir(native.extended_path(data)) as entries:
                names = [entry.name for entry in entries if PROFILE.fullmatch(entry.name)]
        except OSError:
            skipped["unavailable"] += 1
            return
        for name in names:
            with _optional_directory(data, Path(name), skipped) as profile:
                if profile is None:
                    continue
                for cache in CACHES:
                    with _optional_directory(profile, cache.parent, skipped) as parent:
                        if parent:
                            _walk(plan, category, parent / cache.name)


def browser_blocks():
    try:
        processes = native.processes()
    except OSError:
        return dict.fromkeys(BROWSERS, "process_unknown")
    return {k: "running" for k, (_, exe) in BROWSERS.items() if exe in processes}


def collect():
    plan = Plan(native.local_directory(), time_ns() - AGE_NS)
    with native.directory(plan.local):
        _walk(plan, "temp", plan.local / "Temp")
        blocks = browser_blocks()
        for category in BROWSERS:
            if category in blocks:
                plan.skipped[category][blocks[category]] += 1
            else:
                _browser(plan, category)
        # A browser may have restarted while a large cache was being enumerated.
        # Do not offer those files or mix a partial count into the estimate.
        if any(item.category in BROWSERS for item in plan.items):
            changed = {key: reason for key, reason in browser_blocks().items() if key not in blocks}
            if changed:
                plan.items = [item for item in plan.items if item.category not in changed]
                for key, reason in changed.items():
                    plan.skipped[key] = Counter({reason: 1})
    return plan
