"""W8. Test the real Windows metadata reader against a small private tree."""
from contextlib import redirect_stdout
import ctypes
import io
from itertools import count
import json
import os
import shutil
import stat
import struct
from unittest.mock import Mock, patch

from cleanup_lab import CleanupLab, PACKAGE, PY
from support import digest, run
from test_files import junction


class Occupancy(CleanupLab):
    def test_count_allocated_bytes_only_once_and_exclude_other_users(self):
        from windows_disk_cleanup import usage
        target = self.file("uv/cache/📦.bin", b"1" * 65537)
        other = self.drive / "Users/其他账户"
        other.mkdir()
        (other / "private").write_bytes(b"x" * 2048)
        with self.machine():
            first = usage.collect().summary()
            os.link(target, self.drive / "Windows/another")
            os.link(target, target.with_name("same data"))
            second = usage.collect().summary()
        self.assertEqual(first["files"], 1)
        self.assertEqual(first["categories"]["uv"]["files"], 1)
        self.assertGreaterEqual(first["allocated_bytes"], target.stat().st_size)
        self.assertNotEqual(first["allocated_bytes"], target.stat().st_size)
        self.assertEqual(second["files"], 1)
        self.assertEqual(second["allocated_bytes"], first["allocated_bytes"])
        self.assertEqual(second["duplicates"], 2)
        self.assertTrue(second["read_only"])
        self.assertEqual(second["deleted"], 0)

    def test_mutually_exclusive_groups_and_separate_installer_estimate(self):
        from windows_disk_cleanup import usage
        paths = {
            "windows": self.drive / "Windows/one",
            "programs": self.drive / "Program Files (x86)/one",
            "program_data": self.program_data / "NVIDIA/other.log.0",
            "nvidia_logs": self.program_data / "NVIDIA/MessageBus_1.log.0",
            "account": self.profile / "Documents/私人文件",
            "extensions": self.profile / ".vscode/extensions/installed",
            "playwright": self.local / "ms-playwright/browser",
            "electron": self.local / "electron-builder/Cache/archive",
            "vsix": self.profile / "AppData/Roaming/Cursor/CachedExtensionVSIXs/installer",
            "pip": self.local / "pip/cache/archive",
            "uv": self.local / "uv/cache/archive",
        }
        for path in paths.values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 11000)
        for i in range(3):
            self.installer(i, f"505.0{i}", data=b"e" * 3080)
        with self.machine():
            plan = usage.collect()
        self.assertFalse(plan.limited)
        checks = plan.summary()
        rows = checks["categories"]
        for key in paths:
            self.assertEqual(rows[key]["files"], 1, key)
        self.assertEqual(rows["nvidia_grd"]["files"], 6)
        self.assertEqual(checks["nvidia"]["files"], 1)
        self.assertEqual(checks["nvidia"]["bytes"], 3080)
        self.assertEqual(checks["files"], len(paths) + 6)
        self.assertEqual(checks["allocated_bytes"], sum(row["allocated_bytes"] for row in rows.values()))
        self.assertGreaterEqual(checks["capacity_bytes"], checks["free_bytes"])
        report = json.dumps(checks, ensure_ascii=False)
        for token in ("用户 甲", "私人文件", "505.00", "DisplayDriver.nvi", str(self.drive)):
            self.assertNotIn(token, report)

    def test_no_link_traversal_or_recall_and_access_denied_is_partial(self):
        from windows_disk_cleanup import native, usage
        junction(self.guard.parent, self.local / "link")
        offline = self.file("placeholder.bin")
        attrs = ctypes.WinDLL("kernel32").SetFileAttributesW
        attrs.argtypes = (ctypes.c_wchar_p, ctypes.c_ulong)
        self.addCleanup(attrs, str(offline), 128)
        self.assertTrue(attrs(str(offline), stat.FILE_ATTRIBUTE_OFFLINE))
        self.file("pip/cache/ok")
        denied = self.drive / "Windows"
        real = native.opened

        def handle(folder, **kwargs):
            self.assertFalse(folder.is_relative_to(self.guard.parent))
            self.assertFalse(folder.is_relative_to(self.local / "link"))
            if folder == denied:
                raise PermissionError("private diagnostic")
            return real(folder, **kwargs)

        with self.machine(), patch.object(native, "opened", side_effect=handle):
            plan = usage.collect()
        self.assertTrue(plan.limited)
        checks = plan.summary()
        self.assertEqual(checks["files"], 1)
        self.assertEqual(checks["categories"]["windows"]["skipped"], {"unavailable": 1})
        self.assertEqual(sum(r["skipped"].get("unsafe", 0) for r in checks["categories"].values()), 2)
        self.assertNotIn("private diagnostic", str(checks))

    def test_invalid_native_records_and_changed_directories_are_not_trusted(self):
        from windows_disk_cleanup import native
        reader = native.DirectoryReader(self.drive)
        with self.assertRaises(native.UnsafePath):
            list(reader.entries(self.local, expected_id=1))
        for step, size in [(0, 3), (0, 0), (0, 65536), (2, 6), (65536, 4)]:
            def invalid(handle, kind, buffer, length):
                struct.pack_into("<I56xI", buffer, 0, step, size)
                return 1

            with self.subTest(step=step, size=size), patch.object(native, "_basic", side_effect=invalid), \
                    self.assertRaises(native.UnsafePath):
                list(reader.entries(self.local))

    def test_long_scan_progress_is_limited_to_aggregate_counts_and_known_labels(self):
        from windows_disk_cleanup import usage
        self.file("pip/cache/私人文件")
        events = []
        with self.machine(), patch.object(usage, "monotonic", side_effect=count(0, 20)):
            usage.collect(lambda key, files: events.append((key, files)))
        self.assertGreater(len(events), 5)
        self.assertTrue(all(k in usage.LABELS and type(n) is int for k, n in events))
        self.assertEqual(events[-1][1], 1)

    def test_text_cli_analysis_and_default_are_separate_and_read_only(self):
        copy = self.folder / "tools/windows_disk_cleanup"
        shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
        self.fixture_module(copy)
        for name in ("local", "maintenance", "remove", "confirm"):
            (copy / (name + ".py")).write_text("raise AssertionError('execution import')\n")
        self.file("pip/cache/私人信息", b"x" * 8192)
        for i in range(3):
            self.installer(i, f"510.0{i}")
        before = {p: digest(p) for p in self.drive.rglob("*") if p.is_file()}
        command = [PY, "-IB", "-X", "utf8", copy / "preview.py"]
        ordinary = run(command, self.folder)
        self.assertEqual(ordinary.returncode, 0)
        self.assertNotIn("NVIDIA", ordinary.stdout)
        for args in (["--analyze", "--analyze"], ["--analyze", str(self.drive)], ["--clean"]):
            self.assertEqual(run([*command, *args], self.folder).returncode, 1)
        for processes, code in [((), 0), (("nvidia app.exe",), 3)]:
            self.fixture_module(copy, running=processes)
            proc = run([*command, "--analyze"], self.folder)
            self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
            for token in ("只读", "未删除", "占用", "NVIDIA", "pip", "3 B", "可用"):
                self.assertIn(token, proc.stdout)
            for token in ("510.00", "用户 甲", "私人信息", str(self.folder)):
                self.assertNotIn(token, proc.stdout + proc.stderr)
        self.assertEqual(before, {p: digest(p) for p in self.drive.rglob("*") if p.is_file()})

    def test_local_view_returns_without_confirming_or_executing(self):
        from windows_disk_cleanup import confirm, local
        self.file("pip/cache/visible", b"x" * 8192)
        callback = Mock(side_effect=AssertionError("no execution"))
        output = io.StringIO()
        with self.machine(), patch("builtins.input", side_effect=["I", ""]), redirect_stdout(output), \
                patch.object(confirm, "request", new=callback):
            self.assertEqual(local.session(callback, callback), 0)
        self.assertIn("pip", output.getvalue())
        self.assertIn("1 个文件", output.getvalue())
        callback.assert_not_called()
