"""Isolated Windows files. Test doubles never become production command options."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from support import CLEANUP_PY, Case, TOOLS, TEST_DIR, digest

sys.path.insert(0, str(TOOLS))
PACKAGE = TOOLS / "windows_disk_cleanup"
PY = CLEANUP_PY
TOOL = "windows-disk-cleanup"
DAY = 86_400_000_000_000
NOW = 4_102_444_800_000_000_000  # 2100-01-01 UTC, after the real fixture creation time
EDGE = Path("Microsoft/Edge/User Data")
CHROME = Path("Google/Chrome/User Data")


@unittest.skipUnless(os.name == "nt", "Windows filesystem fixtures")
class CleanupLab(Case):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.folder.resolve().parent, TEST_DIR.resolve())
        self.drive = self.folder / "C"
        self.program_data = self.drive / "ProgramData"
        self.program_data.mkdir(parents=True)
        for name in ("Windows", "Program Files", "Program Files (x86)"):
            (self.drive / name).mkdir()
        self.grd = self.program_data / "NVIDIA Corporation/NVIDIA app/UpdateFramework/ota-artifacts/grd"
        self.profile = self.drive / "Users/用户 甲"
        self.local = self.profile / "AppData/Local"
        self.temp = self.local / "Temp"
        self.temp.mkdir(parents=True)
        self.guard = self.folder / "范围以外" / "绝不能删.tmp"
        self.guard.parent.mkdir()
        self.guard.write_bytes(b"sentinel")
        self.addCleanup(self.assert_guard, digest(self.guard))

    def assert_guard(self, before):
        self.assertEqual(digest(self.guard), before)

    def file(self, relative, data=b"abc"):
        path = self.local / relative
        self.assertTrue(path.resolve().is_relative_to(self.local.resolve()))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def installer(self, key, version, *, paired=True, data=b"exe"):
        """One synthetic GRD download. No executable or real driver contents."""
        group = self.grd / f"{key:032x}"
        path = group / f"{version}-notebook-win10-win11-64bit-international-dch-whql-g.exe"
        self.assertTrue(path.resolve().is_relative_to(self.program_data.resolve()))
        group.mkdir(parents=True)
        path.write_bytes(data)
        if paired:
            display = self.grd / "post-processing" / group.name / "Display.Driver"
            display.mkdir(parents=True)
            (display / "DisplayDriver.nvi").write_bytes(b"keep")
        return path

    def long_file(self, *, deep=False):
        """Create and tear down the fixture even in a host without longPathAware."""
        parent = Path("\\\\?\\" + str(self.temp))
        if deep:
            for name in ("子" * 120, "目录" * 60):
                parent /= name
                parent.mkdir()
                self.addCleanup(parent.rmdir)
        raw = parent / ("深层.tmp" if deep else "旧" * 220 + ".tmp")
        path = Path(str(raw).removeprefix("\\\\?\\"))
        self.assertTrue(path.is_relative_to(self.temp))
        self.assertGreaterEqual(len(str(path)), 260)
        raw.write_bytes(b"long")
        self.addCleanup(raw.unlink, missing_ok=True)
        return path, raw

    @contextmanager
    def machine(self, processes=()):
        from windows_disk_cleanup import native, scan
        with patch.object(native, "local_directory", return_value=self.local), \
                patch.object(native, "program_data_directory", return_value=self.program_data), \
                patch.object(native, "processes", return_value=set(processes)), \
                patch.object(scan, "time_ns", return_value=NOW):
            yield

    def fixture_module(self, path, *, running=(), fail=False):
        """Replace OS discovery in a disposable source copy before any packaging."""
        self.assertTrue(path.resolve().is_relative_to(self.folder.resolve()))
        root = "raise OSError('private-path-must-not-leak')" if fail else f"return Path({str(self.local)!r})"
        with (path / "native.py").open("a", encoding="utf-8") as stream:
            stream.write(f"\n\ndef local_directory():\n    {root}\n"
                         f"\n\ndef program_data_directory():\n    return Path({str(self.program_data)!r})\n"
                         f"\n\ndef processes():\n    return set({tuple(running)!r})\n")
        with (path / "scan.py").open("a", encoding="utf-8") as stream:
            stream.write(f"\n\ndef time_ns():\n    return {NOW}\n")
