"""W9. Only the disposable ProgramData fixture may be considered for removal."""
from contextlib import redirect_stdout
import ctypes
from dataclasses import replace
import io
import os
from pathlib import Path
import stat
from unittest.mock import Mock, patch

from cleanup_lab import CleanupLab, DAY, NOW
from support import digest
from test_cleanup_local import Interactive
from test_cleanup_scan import dates
from test_files import junction


class Downloads(CleanupLab):
    def keep_two(self):
        for key in (98, 99):
            path = self.installer(key, f"599.{key}")
            dates(path, NOW - (300 - key) * DAY, NOW - (300 - key) * DAY)

    def test_known_program_data_not_environment_or_custom_location(self):
        from windows_disk_cleanup import native
        with patch.object(native, "require_windows"), patch.dict(os.environ, {"ProgramData": str(self.folder)}), \
                patch.object(native, "_known_folder") as known:
            known.return_value = Path("C:/ProgramData")
            self.assertEqual(native.program_data_directory(), known.return_value)
            known.assert_called_once_with("62ab5d82-fdc1-4dc3-a9dd-070d1d495d97")
            for path in (self.program_data, Path("D:/ProgramData"), Path("C:/Users/Public"),
                         Path("//server/share/ProgramData")):
                known.return_value = path
                with self.subTest(path=path), self.assertRaises(native.UnsafePath):
                    native.program_data_directory()

    def test_latest_versions_recent_downloads_and_boundary(self):
        from windows_disk_cleanup import nvidia
        self.keep_two()
        old = self.installer(1, "501.00")
        exact = self.installer(2, "502.00", data=b"12345")
        new = self.installer(3, "503.00")
        changed = self.installer(4, "504.00")
        self.installer(5, "599.98")  # Another copy of a retained version.
        threshold = NOW - 180 * DAY
        dates(exact, threshold, threshold)
        dates(new, threshold + 100, threshold - DAY)
        dates(changed, threshold - DAY, threshold + 100)
        before = {p: digest(p) for p in self.grd.rglob("*") if p.is_file()}
        with self.machine():
            plan = nvidia.collect()
        self.assertEqual({i.path for i in plan.items}, {old, exact})
        self.assertEqual(plan.summary()["files"], 2)
        self.assertEqual(plan.summary()["bytes"], 8)
        self.assertEqual(plan.summary()["groups"], 7)
        self.assertFalse(plan.limited)
        self.assertEqual(before, {p: digest(p) for p in self.grd.rglob("*") if p.is_file()})

    def test_keep_two_even_if_all_old_or_newest_version_is_not_newest_download(self):
        from windows_disk_cleanup import nvidia
        self.keep_two()
        with self.machine():
            self.assertEqual(len(nvidia.collect().items), 0)
            latest = self.installer(1, "500.00")
            dates(latest, NOW - 190 * DAY, NOW - 190 * DAY)
            oldest = self.installer(2, "490.00")
            self.assertEqual([i.path for i in nvidia.collect().items], [oldest])

    def test_no_sidecars_foreign_layouts_empty_or_unpaired_packages(self):
        from windows_disk_cleanup import nvidia
        self.keep_two()
        valid = self.installer(1, "551.01")
        self.installer(2, "552.00", paired=False)
        self.installer(3, "553.00", data=b"")
        self.installer(4, "554.00").with_suffix(".part").write_bytes(b"partial")
        self.installer(5, "555x00")
        wrong = self.installer(6, "556.00")
        wrong.rename(wrong.with_name("556.00-driver.exe"))
        other = self.installer(7, "557.00")
        other.parent.rename(self.grd / "elsewhere")
        empty = self.installer(8, "558.00")
        (self.grd / "post-processing" / empty.parent.name / "Display.Driver/DisplayDriver.nvi").unlink()
        self.installer(9, "559.00").with_name("sidecar.json").write_bytes(b"{}")
        with self.machine():
            plan = nvidia.collect()
        self.assertEqual([i.path for i in plan.items], [valid])
        self.assertEqual(plan.skipped["unpaired"], 7)
        self.assertFalse(plan.limited)

    def test_partial_extraction_unusable_marker_and_temporary_download_are_preserved(self):
        from windows_disk_cleanup import nvidia
        self.keep_two()
        empty = self.installer(1, "551.00")
        stray = self.installer(2, "552.00")
        linked = self.installer(3, "553.00")
        temporary = self.installer(4, "554.00")

        def marker(path):
            return self.grd / "post-processing" / path.parent.name / "Display.Driver/DisplayDriver.nvi"

        marker(empty).write_bytes(b"")
        marker(stray).rename(marker(stray).with_name("pending.part"))
        os.link(marker(linked), self.folder / "shared.nvi")
        attrs = ctypes.WinDLL("kernel32").SetFileAttributesW
        attrs.argtypes = (ctypes.c_wchar_p, ctypes.c_ulong)
        self.addCleanup(attrs, str(temporary), 128)
        self.assertTrue(attrs(str(temporary), stat.FILE_ATTRIBUTE_TEMPORARY))
        with self.machine():
            plan = nvidia.collect()
        self.assertFalse(plan.items)
        self.assertEqual(plan.skipped["unpaired"], 2)
        self.assertEqual(plan.skipped["unsafe"], 2)

    def test_parent_and_pair_junctions_hardlinks_and_protection(self):
        from windows_disk_cleanup import nvidia
        self.keep_two()
        path = self.installer(1, "551.00")
        os.link(path, self.folder / "hardlink")
        readonly = self.installer(2, "552.00")
        readonly.chmod(0o444)
        self.addCleanup(readonly.chmod, 0o666)
        paired = self.installer(3, "553.00", paired=False)
        junction(self.guard.parent, self.grd / "post-processing" / paired.parent.name)
        junction(self.guard.parent, self.grd / ("a" * 32))
        with self.machine():
            plan = nvidia.collect()
            self.assertFalse(plan.items)
            self.assertEqual(plan.skipped["unsafe"], 4)
            self.assertTrue(plan.limited)
            parent = self.grd.parent
            saved = parent.with_name("saved")
            parent.rename(saved)
            self.addCleanup(saved.rename, parent)
            junction(saved, parent)
            self.addCleanup(parent.rmdir)
            self.assertTrue(nvidia.collect().limited)
            self.assertFalse(nvidia.collect().items)

    def test_missing_and_unsafe_program_data_are_distinct(self):
        from windows_disk_cleanup import native, nvidia
        with self.machine():
            self.assertFalse(nvidia.collect().limited)
            with patch.object(native, "program_data_directory", side_effect=native.UnsafePath()):
                plan = nvidia.collect()
                self.assertFalse(plan.items)
                self.assertTrue(plan.limited)

    def test_process_block_preserves_estimate(self):
        from windows_disk_cleanup import native, nvidia
        self.keep_two()
        path = self.installer(1, "551.00")
        for exe in ("nvidia app.exe", "nvidia overlay.exe", "setup.exe", "nvsetup.exe", path.name):
            with self.subTest(exe=exe), self.machine([exe]):
                plan = nvidia.collect()
                self.assertEqual(plan.blocked, "running")
                self.assertEqual(plan.summary()["bytes"], 3)
                self.assertTrue(plan.limited)
        with self.machine(["nvcontainer.exe"]):
            self.assertIsNone(nvidia.collect().blocked)
            with patch.object(native, "processes", side_effect=OSError):
                self.assertEqual(nvidia.collect().blocked, "process_unknown")

    def test_sparse_installer_and_missing_timestamps_are_not_evidence_of_an_old_package(self):
        from windows_disk_cleanup import native, nvidia
        self.keep_two()
        self.installer(1, "551.00")
        read_state = native.file_state
        for change in (dict(attributes=stat.FILE_ATTRIBUTE_SPARSE_FILE), dict(created=0), dict(modified=0)):
            def altered(handle):
                state = read_state(handle)
                return replace(state, **change) if state.size == 3 and state.created < NOW - 300 * DAY else state

            with self.subTest(change=change), self.machine(), patch.object(native, "file_state", new=altered):
                self.assertFalse(nvidia.collect().items)


class LocalDownloads(Interactive):
    def setUp(self):
        super().setUp()
        from windows_disk_cleanup import native, nvidia, remove
        self.native, self.nvidia, self.remove = native, nvidia, remove
        self.enterContext(self.machine())
        self.enterContext(patch.object(native.shell, "IsUserAnAdmin", return_value=0))
        self.enterContext(patch.object(remove, "free_space", return_value=1024))
        self.latest = [self.installer(i, f"590.0{i}") for i in (4, 5)]
        for path in self.latest:
            dates(path, NOW - 190 * DAY, NOW - 190 * DAY)
        self.old = self.installer(1, "551.01")
        self.pair = self.grd / "post-processing" / self.old.parent.name / "Display.Driver"
        self.log = self.program_data / "NVIDIA/MessageBus_old.log.0"
        self.log.parent.mkdir()
        self.log.write_bytes(b"keep")
        self.addCleanup(self.assert_preserved)
        original = native.opened

        def confined(path, **options):
            if options.get("access", 0) & remove.DELETE:
                self.assertTrue(path.resolve().is_relative_to(self.drive.resolve()))
            return original(path, **options)

        self.enterContext(patch.object(native, "opened", new=confined))

    def assert_preserved(self):
        self.assertEqual(self.log.read_bytes(), b"keep")
        for path in self.latest:
            self.assertEqual(path.read_bytes(), b"exe")

    def session(self, *answers):
        from windows_disk_cleanup import local
        output = io.StringIO()
        with patch("builtins.input", side_effect=answers), redirect_stdout(output):
            code = local.session(self.remove.clean, Mock(side_effect=AssertionError("system action")))
        return code, output.getvalue()

    def test_only_confirmed_installers_leaving_all_directories_and_extractions(self):
        other = self.installer(2, "552.02")
        sidecar = self.installer(3, "553.03").with_suffix(".part")
        sidecar.write_bytes(b"data")
        self.file("Temp/test.tmp")
        before = {p: digest(p) if p.is_file() else None for p in self.drive.rglob("*")}
        code, output = self.session("N", "NVIDIA")
        self.assertEqual(code, 0, output)
        self.box.assert_called_once()
        _, message, _, flags = self.box.call_args.args
        for token in ("NVIDIA", "全机", "永久", "离线", "2 个", "6 B"):
            self.assertIn(token, message)
        self.assertEqual(flags & 0x100, 0x100)
        self.assertIn(self.old.name, output)
        self.assertIn("合计已删除 2 个", output)
        self.assertIn("可用空间变化 0 B", output)
        del before[self.old], before[other]
        self.assertEqual(before, {p: digest(p) if p.is_file() else None for p in self.drive.rglob("*")})

    def test_ordinary_select_all_never_scans_or_deletes_shared_files(self):
        temp = self.file("Temp/one.tmp")
        with patch.object(self.nvidia, "collect", side_effect=AssertionError("shared root")):
            code, output = self.session("A", "CLEAN")
        self.assertEqual(code, 0, output)
        self.assertFalse(temp.exists())
        self.assertTrue(self.old.exists())
        self.assertNotIn("NVIDIA", self.box.call_args.args[1])

    def test_wrong_word_declined_dialog_and_unknown_result(self):
        for answer in ("CLEAN", "", "yes"):
            self.assertEqual(self.session("N", answer)[0], 0)
            self.box.assert_not_called()
        for value, code in [(2, 0), (0, 1), (99, 1), (OSError(), 1)]:
            self.box.reset_mock()
            self.box.side_effect = [value]
            self.assertEqual(self.session("N", "NVIDIA")[0], code)
            self.box.assert_called_once()
            self.assertEqual(self.old.read_bytes(), b"exe")

    def test_running_and_unknown_process_block_even_before_confirmation(self):
        for value in ({"nvidia overlay.exe"}, OSError()):
            with patch.object(self.native, "processes", side_effect=[value, value, value]):
                code, text = self.session("N")
                self.assertEqual(code, 3, text)
                self.assertIn("暂停专项", text)
                self.box.assert_not_called()
                self.assertTrue(self.old.exists())

    def test_pair_replaced_sidecar_added_file_changed_and_new_file_ignored(self):
        changed = self.installer(2, "552.00")
        interrupted = self.installer(3, "553.00")

        def while_confirming(*args):
            self.pair.rename(self.pair.with_name("old"))
            self.pair.mkdir()
            (self.pair / "DisplayDriver.nvi").write_bytes(b"keep")
            changed.write_bytes(b"new")
            interrupted.with_suffix(".part").write_bytes(b"part")
            self.added = self.installer(6, "554.00")
            return 1

        self.box.side_effect = while_confirming
        code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        self.assertIn("合计已删除 0 个", text)
        for path in (self.old, changed, interrupted, self.added):
            self.assertTrue(path.is_file())

    def test_marker_changed_with_identical_size_while_confirming(self):
        def rewrite_marker(*args):
            (self.pair / "DisplayDriver.nvi").write_bytes(b"late")
            return 1

        self.box.side_effect = rewrite_marker
        code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        self.assertTrue(self.old.exists())

    def test_retention_recomputed_and_reparse_substitution_rejected(self):
        keep = self.latest[0]
        sidecar = keep.with_suffix(".part")
        self.box.side_effect = lambda *args: sidecar.write_bytes(b"x")
        code, output = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, output)
        self.assertTrue(self.old.exists())
        sidecar.unlink()

        def swap(*args):
            self.pair.rename(self.pair.with_name("saved"))
            junction(self.guard.parent, self.pair)
            return 1

        self.box.side_effect = swap
        self.assertEqual(self.session("N", "NVIDIA")[0], 3)
        self.assertTrue(self.old.is_file())

    def test_locked_denied_and_one_real_success_are_reported_separately(self):
        allowed = self.installer(2, "552.00")
        denied = self.installer(3, "553.00")
        real = self.native.opened

        def refuse(path, **kwargs):
            if path == denied and kwargs.get("access", 0) & self.remove.DELETE:
                raise PermissionError()
            return real(path, **kwargs)

        with self.old.open("rb"), patch.object(self.native, "opened", new=refuse):
            code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        for token in ("合计已删除 1 个", "拒绝访问", "占用"):
            self.assertIn(token, text)
        self.assertFalse(allowed.exists())
        self.assertTrue(self.old.exists() and denied.exists())

    def test_process_start_while_opening_first_file_stops_entire_batch(self):
        second = self.installer(2, "552.00")
        real = self.native.opened
        processes = set()

        def started(path, **kwargs):
            if kwargs.get("access", 0) & self.remove.DELETE:
                processes.add("nvidia app.exe")
            return real(path, **kwargs)

        with patch.object(self.native, "processes", return_value=processes), \
                patch.object(self.native, "opened", new=started):
            code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        self.assertIn("暂停专项", text)
        self.assertTrue(self.old.exists() and second.exists())

    def test_latest_group_becomes_incomplete_at_the_last_handle_open(self):
        real = self.native.opened
        sidecar = self.latest[0].with_suffix(".part")

        def interrupted(path, **kwargs):
            if kwargs.get("access", 0) & self.remove.DELETE:
                sidecar.write_bytes(b"new download")
            return real(path, **kwargs)

        with patch.object(self.native, "opened", new=interrupted):
            code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        self.assertTrue(sidecar.exists() and self.old.exists())
        self.assertIn("合计已删除 0 个", text)

    def test_clock_rollback_at_the_last_handle_open(self):
        from windows_disk_cleanup import scan
        threshold = NOW - 180 * DAY
        dates(self.old, threshold, threshold)
        for path in self.latest:
            dates(path, NOW - 100 * DAY, NOW - 100 * DAY)
        real = self.native.opened

        def rollback(path, **kwargs):
            if kwargs.get("access", 0) & self.remove.DELETE:
                scan.time_ns.return_value = NOW - 100
            return real(path, **kwargs)

        with patch.object(self.native, "opened", new=rollback):
            code, text = self.session("N", "NVIDIA")
        self.assertEqual(code, 3, text)
        self.assertTrue(self.old.exists())

    def test_no_forged_path_or_elevated_execution(self):
        plan = self.nvidia.collect()
        original = plan.items[0]
        with redirect_stdout(io.StringIO()), patch.object(self.remove, "_mark_delete") as delete:
            with patch.object(self.native.shell, "IsUserAnAdmin", return_value=1):
                self.assertNotEqual(self.remove.clean_installers(plan), 0)
            plan.items[0] = replace(original, path=self.guard)
            self.assertEqual(self.remove.clean_installers(plan), 3)
            delete.assert_not_called()
