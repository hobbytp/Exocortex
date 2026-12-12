"""Read-only discovery of narrowly scoped NVIDIA App GRD installer downloads."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import stat

from . import native, scan

GRD = Path("NVIDIA Corporation/NVIDIA app/UpdateFramework/ota-artifacts/grd")
DAYS = 180
KEEP = 2
AGE_NS = DAYS * 86_400_000_000_000
INCOMPLETE = stat.FILE_ATTRIBUTE_TEMPORARY | stat.FILE_ATTRIBUTE_SPARSE_FILE
GROUP = re.compile(r"[0-9a-fA-F]{32}")
INSTALLER = re.compile(
    r"([0-9]{3}\.[0-9]{2})-(?:notebook-)?win10-win11-64bit-international-dch-whql-g\.exe",
    re.ASCII | re.IGNORECASE,
)
APPS = {
    "nvidia app.exe", "nvidia overlay.exe", "nvidia share.exe", "nvidia geforce experience.exe",
    "nvidia web helper.exe", "nvbackend.exe", "nvsetup.exe", "nvidia installer.exe",
    "nvupdater.exe", "nvupdate.exe", "nvidia update.exe", "setup.exe",
}
REASONS = {
    "retained": "保留最新版本或最近下载",
    "recent": "未满 180 天",
    "unpaired": "不符合完整下载与解压配对规则",
    "unsafe": "链接、受保护或不可信的目标",
    "unavailable": "无法访问或已变化",
}
LIMITS = {"unsafe", "unavailable"}
BLOCKS = {
    "running": "检测到 NVIDIA 应用、覆盖层或安装程序，请等更新结束并自行退出相关应用后重查。",
    "process_unknown": "无法核实应用与安装进程状态，请稍后重查。",
    "unsafe_root": "无法确认 NVIDIA 共享目录的位置或安全性。",
    "unavailable_root": "无法读取 NVIDIA 共享目录。",
}


@dataclass(frozen=True, slots=True)
class Package:
    path: Path
    state: native.FileState
    version: str
    directories: tuple
    marker: native.FileState

    @property
    def timestamp(self):
        return max(self.state.created, self.state.modified)


@dataclass
class Plan:
    items: list[Package] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    blocked: str | None = None

    @property
    def limited(self):
        return bool(self.blocked or LIMITS.intersection(self.skipped))

    def summary(self):
        return dict(groups=len(self.items) + sum(self.skipped.values()),
                    files=len(self.items), bytes=sum(i.state.size for i in self.items),
                    skipped=dict(self.skipped), blocked=self.blocked)


def process_block():
    try:
        names = native.processes()
    except OSError:
        return "process_unknown"
    if names & APPS or any(INSTALLER.fullmatch(name) for name in names):
        return "running"
    return None


@contextmanager
def downloads():
    """Pin the known shared root and every fixed ancestor. Missing app is normal."""
    with ExitStack() as pins:
        root = native.program_data_directory()
        pins.enter_context(native.directory(root))
        try:
            for part in GRD.parts:
                root = root / part
                pins.enter_context(native.directory(root))
        except FileNotFoundError:
            root = None
        yield root


def _stamp(info):
    index = info.index_high << 32 | info.index_low
    if not index:
        raise native.UnsafePath()
    return info.volume, index, info.modified.dwHighDateTime, info.modified.dwLowDateTime


def _single_installer(group):
    with os.scandir(native.extended_path(group)) as entries:
        entry = next(entries, None)
        if entry is None or next(entries, None) is not None:
            return None
        match = INSTALLER.fullmatch(entry.name)
        if not match:
            return None
        attrs = entry.stat(follow_symlinks=False).st_file_attributes
        if attrs & (native.PROTECTED | INCOMPLETE | stat.FILE_ATTRIBUTE_DIRECTORY):
            raise native.UnsafePath()
        return group / entry.name, match[1]


@contextmanager
def inspect_group(root, name):
    """Keep both sides of a matched pair pinned until the caller finishes."""
    if not GROUP.fullmatch(name):
        raise native.UnsafePath()
    group = root / name
    with native.directory(group) as folder, ExitStack() as pins:
        found = _single_installer(group)
        if not found:
            yield None
            return
        path, version = found
        pair = root / "post-processing" / name
        display = pair / "Display.Driver"
        try:
            pins.enter_context(native.directory(pair.parent))
            extracted = pins.enter_context(native.directory(pair))
            driver = pins.enter_context(native.directory(display))
            # An arbitrary leftover file is not sufficient evidence of extraction.
            marker_handle = pins.enter_context(native.opened(display / "DisplayDriver.nvi", sharing=1))
        except FileNotFoundError:
            yield None
            return
        marker = native.file_state(marker_handle)
        if not marker.size or marker.attributes & INCOMPLETE:
            yield None
            return
        with native.opened(path) as handle:
            state = native.file_state(handle)
        stamps = tuple(_stamp(info) for info in (folder, extracted, driver))
        if (any(stamp[0] != state.volume for stamp in stamps) or marker.volume != state.volume
                or state.attributes & INCOMPLETE or min(state.created, state.modified) <= 0):
            raise native.UnsafePath()
        yield Package(path, state, version, stamps, marker) if state.size else None


def _select(plan, packages):
    # Equal-width version strings sort numerically. A later re-download of an
    # older version must not displace protection of a newer driver release.
    latest = {}
    for item in packages:
        latest[item.version] = max(item.timestamp, latest.get(item.version, item.timestamp))
    retained = set(sorted(latest, reverse=True)[:KEEP])
    retained.update(sorted(latest, key=lambda v: (latest[v], v), reverse=True)[:KEEP])
    threshold = scan.time_ns() - AGE_NS
    for item in sorted(packages, key=lambda i: (i.version, i.path.name)):
        if item.version in retained:
            plan.skipped["retained"] += 1
        elif item.timestamp > threshold:
            plan.skipped["recent"] += 1
        else:
            plan.items.append(item)
    if plan.items:
        plan.blocked = process_block()


def recheck(item):
    """Final checks while inspect_group pins both sides and the EXE is exclusive."""
    # If another group has become incomplete, the open installer may now be one
    # of the newest two. The second scan uses attributes only, never file data.
    current = collect()
    if current.blocked:
        return current.blocked
    if item not in current.items:
        return "changed"
    if (item.timestamp > scan.time_ns() - AGE_NS
            or _single_installer(item.path.parent) != (item.path, item.version)):
        return "changed"
    return process_block()


def collect():
    plan = Plan()
    packages = []
    try:
        with downloads() as root:
            if root is None:
                return plan
            with os.scandir(native.extended_path(root)) as entries:
                for entry in entries:
                    if not GROUP.fullmatch(entry.name):
                        continue
                    try:
                        with inspect_group(root, entry.name) as item:
                            if item is None:
                                plan.skipped["unpaired"] += 1
                            else:
                                packages.append(item)
                    except native.UnsafePath:
                        plan.skipped["unsafe"] += 1
                    except OSError:
                        plan.skipped["unavailable"] += 1
    except native.UnsafePath:
        return Plan(blocked="unsafe_root")
    except OSError:
        return Plan(blocked="unavailable_root")
    _select(plan, packages)
    return plan
