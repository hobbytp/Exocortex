"""Opt-in, metadata-only accounting for fixed C: subtrees. No execution imports."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import re
import shutil
import stat
from time import monotonic

from . import native, nvidia

LABELS = {
    "windows": "Windows",
    "programs": "Program Files（含 x86）",
    "program_data": "其他共享程序数据",
    "account": "当前账户其他文件",
    "local": "其他本地应用数据",
    "roaming": "其他漫游应用数据",
    "nvidia_grd": "NVIDIA GRD 下载与解压数据",
    "nvidia_logs": "NVIDIA MessageBus 历史日志",
    "uv": "uv 缓存",
    "pip": "pip 缓存",
    "playwright": "Playwright 浏览器",
    "vsix": "VS Code 与 Cursor 扩展安装缓存",
    "extensions": "VS Code 已安装扩展",
    "electron": "Electron 构建缓存",
}
REASONS = {"unsafe": "链接、离线项或身份异常", "unavailable": "无法访问或已变化"}
PARTIAL = "部分占用未能统计或 NVIDIA 专项受限，请查看各项原因。"
MESSAGE_BUS = re.compile(r"MessageBus_.+\.log\.0", re.IGNORECASE | re.ASCII)


@dataclass
class Group:
    files: int = 0
    allocated_bytes: int = 0
    skipped: Counter = field(default_factory=Counter)

    def summary(self):
        return dict(files=self.files, allocated_bytes=self.allocated_bytes, skipped=dict(self.skipped))


@dataclass
class Analysis:
    capacity_bytes: int
    free_bytes: int
    categories: dict[str, Group]
    duplicates: int
    installers: nvidia.Plan

    @property
    def limited(self):
        return self.installers.limited or any(row.skipped for row in self.categories.values())

    def summary(self):
        return dict(read_only=True, deleted=0,
                    capacity_bytes=self.capacity_bytes, free_bytes=self.free_bytes,
                    files=sum(row.files for row in self.categories.values()),
                    allocated_bytes=sum(row.allocated_bytes for row in self.categories.values()),
                    duplicates=self.duplicates, nvidia=self.installers.summary(),
                    categories={key: row.summary() for key, row in self.categories.items()})


def _special_folders(local, shared):
    roaming = local.parent / "Roaming"
    return {
        local: "local",
        roaming: "roaming",
        shared / nvidia.GRD: "nvidia_grd",
        local / "uv/cache": "uv",
        local / "pip/cache": "pip",
        local / "ms-playwright": "playwright",
        local / "electron/Cache": "electron",
        local / "electron-builder/Cache": "electron",
        roaming / "Code/CachedExtensionVSIXs": "vsix",
        roaming / "Cursor/CachedExtensionVSIXs": "vsix",
        local.parents[1] / ".vscode/extensions": "extensions",
    }


def collect(progress=None):
    local = native.local_directory()
    profile, drive = local.parents[1], local.parents[3]
    shared = drive / "ProgramData"
    roots = [(shared, "program_data"), (profile, "account"), (drive / "Windows", "windows"),
             (drive / "Program Files", "programs"), (drive / "Program Files (x86)", "programs")]
    special = _special_folders(local, shared)
    logs = shared / "NVIDIA"
    reader = native.DirectoryReader(drive)
    groups = {key: Group() for key in LABELS}
    # The reader rejects other volumes. Count a file ID in its first category only.
    seen = set()
    duplicates = 0
    next_update = 0
    for root, label in roots:
        todo = [(root, label, None)]
        while todo:
            folder, key, expected_id = todo.pop()
            if progress and (folder == root or monotonic() >= next_update):
                progress(key, len(seen))
                next_update = monotonic() + 15
            current = groups[key]
            is_logs = folder == logs
            children = []
            try:
                for name, allocated, attrs, file_id in reader.entries(folder, expected_id):
                    if (attrs & (native.NONLOCAL | stat.FILE_ATTRIBUTE_DEVICE)
                            or not native.safe_component(name) or not file_id or allocated < 0):
                        current.skipped["unsafe"] += 1
                    elif attrs & stat.FILE_ATTRIBUTE_DIRECTORY:
                        child = folder / name
                        children.append((child, special.get(child, key), file_id))
                    elif file_id in seen:
                        duplicates += 1
                    else:
                        seen.add(file_id)
                        row = groups["nvidia_logs"] if is_logs and MESSAGE_BUS.fullmatch(name) else current
                        row.files += 1
                        row.allocated_bytes += allocated
            except native.UnsafePath:
                current.skipped["unsafe"] += 1
            except OSError:
                current.skipped["unavailable"] += 1
            todo.extend(reversed(children))
    space = shutil.disk_usage(drive)
    return Analysis(space.total, space.free, groups, duplicates, nvidia.collect())
