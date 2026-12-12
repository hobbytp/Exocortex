"""W1 and W2. Verify candidate sets, data minimisation and read-only operation."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from cleanup_lab import CHROME, EDGE, PACKAGE, CleanupLab, DAY, NOW, PY
from support import digest, run
from test_files import junction


def dates(path, created, modified):
    """Set both timestamps independently, including the exact 100 ns boundary."""
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateFileW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    dll.CreateFileW.restype = w.HANDLE
    dll.SetFileTime.argtypes = (w.HANDLE, w.LPVOID, w.LPVOID, w.LPVOID)
    dll.CloseHandle.argtypes = (w.HANDLE,)
    handle = dll.CreateFileW(str(path), 0x100, 7, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        c, m = (ctypes.c_uint64(t // 100 + 116444736000000000) for t in (created, modified))
        if not dll.SetFileTime(handle, ctypes.byref(c), None, ctypes.byref(m)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        dll.CloseHandle(handle)


class Setup(CleanupLab):
    def test_offline_suite_selects_cleanup_environment(self):
        from run import interpreter
        for module in Path(__file__).parent.glob("test_cleanup_*.py"):
            self.assertEqual(interpreter(module), PY)

    def test_isolated_environment_and_unicode_cwd(self):
        self.assertTrue(PY.is_file())
        proc = run([PY, "-IB", "-X", "utf8", "-c",
                    "import sys, struct; from pathlib import Path; "
                    "assert sys.version_info[:2] == (3, 11) and struct.calcsize('P') == 8; "
                    "print(Path.cwd()); print(sys.prefix)"], self.temp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        work, prefix = proc.stdout.splitlines()
        self.assertEqual(Path(work), self.temp)
        self.assertTrue(Path(prefix).samefile(PY.parents[1]))
        self.assertNotIn(self.local, self.guard.parents)
        with self.assertRaises(AssertionError):
            self.file(self.guard)


class Temp(CleanupLab):
    def test_known_locations_not_environment_or_other_drives(self):
        from windows_disk_cleanup import native
        profile = Path("C:/Users/Test User")
        local = profile / "AppData/Local"
        with patch.dict(os.environ, {k: str(self.guard.parent) for k in ("TEMP", "TMP", "LOCALAPPDATA")}):
            self.assertEqual(native.validate_locations(profile, local), local)
            for root, target in [(profile, self.guard.parent), (profile, local / "../Local"),
                                 (profile, profile / "Downloads"), (Path("D:/Users/u"), Path("D:/Users/u/AppData/Local")),
                                 (Path("//server/share/user"), Path("//server/share/user/AppData/Local")),
                                 (Path("C:/"), Path("C:/AppData/Local"))]:
                with self.subTest(root=root, target=target), self.assertRaises(OSError):
                    native.validate_locations(root, target)

    def test_time_threshold_both_fields_and_suffixes(self):
        from windows_disk_cleanup import scan
        threshold = NOW - 7 * DAY
        exact = self.file("Temp/恰好.TeMp")
        dates(exact, threshold, threshold)
        dates(self.file("Temp/new.tmp"), threshold + 100, threshold - DAY)
        dates(self.file("Temp/changed.tmp"), threshold - DAY, threshold + 100)
        self.file("Temp/old.tmp.pdf")
        self.file("Temp/cache")
        with self.machine():
            self.assertEqual([item.path for item in scan.collect().items], [exact])

    def test_hard_links_and_attributes_stay_untouched(self):
        from windows_disk_cleanup import scan
        os.link(self.guard, self.temp / "hardlink.tmp")
        attrs = ctypes.WinDLL("kernel32").SetFileAttributesW
        attrs.argtypes = (w.LPCWSTR, w.DWORD)
        files = [self.file(f"Temp/{flag}.tmp") for flag in (1, 4, 4096)]
        for path, flag in zip(files, (1, 4, 4096)):
            self.addCleanup(attrs, str(path), 128)
            self.assertTrue(attrs(str(path), flag))
        before = [p.stat().st_file_attributes for p in files]
        with self.machine():
            self.assertEqual(scan.collect().items, [])
        self.assertEqual(before, [p.stat().st_file_attributes for p in files])

    def test_reparse_points_at_root_and_descendant(self):
        from windows_disk_cleanup import scan
        junction(self.guard.parent, self.temp / "alias")
        with self.machine():
            self.assertEqual(scan.collect().items, [])
            self.temp.rename(self.temp.with_name("saved"))
            junction(self.guard.parent, self.temp)
            self.assertEqual(scan.collect().items, [])

    def test_old_temp_only_and_no_changes(self):
        from windows_disk_cleanup import scan
        old = self.file("Temp/含 空格/数据.TMP")
        self.file("Temp/个人资料.docx")
        self.file("Temp/recent.tmp")
        os.utime(self.temp / "recent.tmp", ns=(NOW, NOW))
        self.file("Downloads/book.tmp")
        before = {p: digest(p) for p in self.folder.rglob("*") if p.is_file()}
        with self.machine():
            plan = scan.collect()
        self.assertEqual([item.path for item in plan.items], [old])
        self.assertEqual(before, {p: digest(p) for p in self.folder.rglob("*") if p.is_file()})

    def test_long_directory_scan_keeps_ordinary_candidate_paths(self):
        from windows_disk_cleanup import scan
        path, raw = self.long_file(deep=True)
        self.assertGreaterEqual(len(str(path.parent)), 260)
        real = os.scandir

        def legacy_scandir(folder):
            name = str(folder)
            if len(name) >= 260 and not name.startswith("\\\\?\\"):
                raise ctypes.WinError(3)
            return real(folder)

        with self.machine(), patch.object(os, "scandir", new=legacy_scandir):
            plan = scan.collect()
        self.assertFalse(plan.limited, plan.skipped)
        self.assertEqual([i.path for i in plan.items], [path])
        self.assertEqual(raw.read_bytes(), b"long")

    def test_non_bmp_characters_and_ambiguous_cache_names(self):
        from windows_disk_cleanup import scan
        normal = self.file("Temp/📦/旧.tmp")
        cache = self.file(EDGE / "Default/Code Cache/allowed")
        odd = Path("\\\\?\\" + str(cache.parent)) / "trailing."
        odd.write_bytes(b"leave")
        self.addCleanup(odd.unlink)
        with self.machine():
            plan = scan.collect()
        self.assertEqual({i.path for i in plan.items}, {normal, cache})
        self.assertEqual(plan.skipped["edge"]["unsafe"], 1)


class Browsers(CleanupLab):
    def test_profiles_and_background_process(self):
        from windows_disk_cleanup import scan
        allowed = {self.file(base / profile / sub / "cached")
                   for base in (EDGE, CHROME) for profile in ("Default", "Profile 2")
                   for sub in ("Cache/Cache_Data", "Code Cache/js")}
        for relative in ("Default/Cache/other", "Default/Cookies", "Default/Network/Cookies",
                         "Default/History", "Default/Bookmarks", "Default/Login Data",
                         "Default/Local Storage/test", "Profile 0 copy/Code Cache/old",
                         "Guest Profile/Code Cache/other", "Default/BrowsingTopicsState"):
            self.file(CHROME / relative)
        for running, excluded in [((), set()), (("msedge.exe",), {"edge"}),
                                  (("chrome.exe",), {"chrome"}), (("msedge.exe", "chrome.exe"), {"edge", "chrome"})]:
            with self.subTest(running=running), self.machine(running):
                plan = scan.collect()
                self.assertEqual({item.path for item in plan.items}, {
                    p for p in allowed if ("edge" if self.local / EDGE in p.parents else "chrome") not in excluded})
                self.assertEqual({k for k, v in plan.skipped.items() if v["running"]}, excluded)

    def test_process_failure_and_inaccessible_directories(self):
        from windows_disk_cleanup import scan, native
        self.file(EDGE / "Default/Cache/Cache_Data/payload")
        with self.machine(), patch.object(native, "processes", side_effect=OSError("private")):
            plan = scan.collect()
            self.assertFalse(plan.items)
            for category in ("edge", "chrome"):
                self.assertTrue(plan.skipped[category]["process_unknown"])
        with self.machine(), patch.object(os, "scandir", side_effect=PermissionError("private")):
            plan = scan.collect()
            self.assertFalse(plan.items)
            self.assertTrue(plan.skipped["temp"]["unavailable"])
            self.assertTrue(plan.skipped["edge"]["unavailable"])

    def test_junction_on_any_profile_component(self):
        from windows_disk_cleanup import scan
        base = self.local / CHROME
        (base / "Default").mkdir(parents=True)
        (base / "Profile 8").mkdir()
        outside = self.guard.parent
        for sub in ("Code Cache/hidden", "Cache_Data/hidden"):
            (outside / sub).parent.mkdir(parents=True)
            (outside / sub).write_text("outside")
        junction(outside, base / "Default/Cache")
        junction(outside, base / "Profile 8/Code Cache")
        junction(outside, base / "Profile 9")
        with self.machine():
            plan = scan.collect()
            self.assertFalse(plan.items)
            self.assertGreaterEqual(plan.skipped["chrome"]["unsafe"], 3)

    def test_real_process_query_includes_this_process(self):
        from windows_disk_cleanup import native
        self.assertIn("python.exe", native.processes())

    def test_browser_starts_or_status_changes_during_scan(self):
        from windows_disk_cleanup import scan
        self.file(EDGE / "Default/Cache/Cache_Data/one")
        ordinary = self.file("Temp/old.tmp")
        for final, reason in [({"msedge.exe"}, "running"), (OSError(), "process_unknown")]:
            with self.machine(), patch.object(scan.native, "processes", side_effect=[set(), final]):
                plan = scan.collect()
                self.assertEqual([i.path for i in plan.items], [ordinary])
                self.assertEqual(plan.summary()["categories"]["edge"]["skipped"], {reason: 1})
                self.assertTrue(plan.limited)


class Preview(CleanupLab):
    def test_cli_complete_empty_limited_and_failure(self):
        copy = self.folder / "工具 根目录" / PACKAGE.name
        shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
        def preview(code, *args):
            before = {p: digest(p) for p in self.local.rglob("*") if p.is_file()}
            proc = run([PY, "-IB", "-X", "utf8", copy / "preview.py", *args], self.folder)
            self.assertEqual(proc.returncode, code, proc.stderr)
            self.assertEqual(before, {p: digest(p) for p in self.local.rglob("*") if p.is_file()})
            for token in ("private", str(self.local), "个人文件", "用户 甲"):
                self.assertNotIn(token, proc.stdout + proc.stderr)
            return proc.stdout + proc.stderr
        self.fixture_module(copy)
        self.assertIn("0 个", preview(0))
        self.file("Temp/个人文件.tmp", b"12")
        self.file(EDGE / "Default/Code Cache/one", b"345")
        summary = preview(0)
        self.assertIn("2 个", summary)
        self.assertIn("5 B", summary)
        self.assertIn("未删除", summary)
        self.fixture_module(copy, running=("msedge.exe",))
        self.assertIn("正在运行", preview(3))
        preview(1, "--execute")
        preview(1, str(self.temp))
        self.fixture_module(copy, fail=True)
        self.assertIn("无法", preview(1))
