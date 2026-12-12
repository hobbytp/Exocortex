"""W3–W6. No test may invoke a real system maintenance action."""
from contextlib import redirect_stdout
import ctypes
from dataclasses import replace
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import Mock, patch

from cleanup_lab import CHROME, DAY, EDGE, NOW, PACKAGE, PY, CleanupLab
from support import run
from test_files import junction


class Interactive(CleanupLab):
    def setUp(self):
        super().setUp()
        from windows_disk_cleanup import native
        bind = native.function
        self.box = Mock(return_value=1)  # IDOK, never display a real desktop dialog.

        def bind_without_ui(library, name, *types):
            if name == "MessageBoxW":
                return self.box
            return bind(library, name, *types)

        self.enterContext(patch.object(native, "function", new=bind_without_ui))


class Local(Interactive):
    def test_interactive_selection_through_actual_local_main(self):
        from windows_disk_cleanup import local, native, maintenance
        from windows_disk_cleanup import remove
        target = self.file("Temp/one.tmp")
        email = self.file("Temp/one.eml")
        chrome = self.file(CHROME / "Default/Cache/Cache_Data/one")
        output = io.StringIO()
        # Only the terminal and OS discovery are synthetic. The real scan, menu,
        # handle checks and operation run together on the disposable tree.
        with self.machine(), redirect_stdout(output), patch.object(sys, "argv", ["local.py"]), \
                patch.object(local, "_console", return_value=True), \
                patch.object(native.shell, "IsUserAnAdmin", return_value=0), \
                patch.object(maintenance, "choose", side_effect=AssertionError("maintenance")), \
                patch.object(remove, "free_space", return_value=None), \
                patch("builtins.input", side_effect=["L", "1", "CLEAN"]):
            self.assertEqual(local.main(), 0, output.getvalue())
        self.assertIn("合计已删除 1 个", output.getvalue())
        self.assertIn("无法读取", output.getvalue())
        self.assertFalse(target.exists())
        self.assertTrue(email.exists() and chrome.exists())
        self.box.assert_called_once()
        _, message, title, flags = self.box.call_args.args
        self.assertIn("临时文件", message)
        self.assertIn("永久", message)
        self.assertIn("1 个", message)
        self.assertIn("3 B", message)
        self.assertNotIn("Chrome", message)
        self.assertIn("Exocortex", title)
        self.assertEqual(flags & 0xF, 1)  # MB_OKCANCEL
        self.assertEqual(flags & 0xF00, 0x100)  # MB_DEFBUTTON2

    def session(self, answers):
        from windows_disk_cleanup import local
        out = io.StringIO()
        self.ordinary, self.system = Mock(return_value=0), Mock(return_value=0)
        with self.machine(), patch("builtins.input", side_effect=answers), redirect_stdout(out):
            self.code = local.session(self.ordinary, self.system)
        return out.getvalue()

    def test_default_invalid_and_declined_do_nothing(self):
        file = self.file("Temp/cancel.tmp")
        for answers in ([""], ["--yes"], ["1", ""], ["A", "wrong"], ["1", EOFError],
                        ["A", KeyboardInterrupt], ["2"]):
            with self.subTest(answers=answers):
                self.session(answers)
                self.ordinary.assert_not_called()
                self.system.assert_not_called()
                self.assertEqual(file.read_bytes(), b"abc")
        self.box.assert_not_called()

    def test_terminal_word_alone_never_authorizes_deletion(self):
        target = self.file("Temp/no.tmp")
        for result, code in [(2, 0), (0, 1), (99, 1), (OSError(), 1)]:
            with self.subTest(result=result):
                self.box.reset_mock()
                self.box.side_effect = [result]
                text = self.session(["1", "CLEAN"])
                self.ordinary.assert_not_called()
                self.system.assert_not_called()
                self.box.assert_called_once()
                self.assertEqual(self.code, code, text)
                self.assertIn("取消" if not code else "桌面确认", text)
                self.assertEqual(target.read_bytes(), b"abc")

    def test_changes_while_dialog_is_open_never_expand_the_plan(self):
        from windows_disk_cleanup import local, remove
        original = self.file("Temp/original.tmp")
        later = self.temp / "new.tmp"

        def confirm_after_changes(*args):
            original.write_bytes(b"modified")
            later.write_bytes(b"new")
            return 1

        self.box.side_effect = confirm_after_changes
        output = io.StringIO()
        with self.machine(), redirect_stdout(output), patch.object(remove, "free_space", return_value=None), \
                patch("builtins.input", side_effect=["1", "CLEAN"]):
            code = local.session(remove.clean, Mock(side_effect=AssertionError("maintenance")))
        self.assertEqual(code, 3, output.getvalue())
        self.assertIn("合计已删除 0 个", output.getvalue())
        self.assertEqual(original.read_bytes(), b"modified")
        self.assertEqual(later.read_bytes(), b"new")

    def test_details_rescan_and_confirmation_are_scoped(self):
        temp = self.file("Temp/请核对.tmp")
        self.file(CHROME / "Default/Code Cache/other")
        self.file(EDGE / "Default/Code Cache/other")
        late = self.temp / "晚些加入.tmp"
        def actions():
            yield "L"
            late.write_bytes(b"new")
            yield "R"
            yield "1"
            yield "CLEAN"
        text = self.session(actions())
        self.assertIn("请核对.tmp", text)
        self.assertIn("永久删除", text)
        self.assertGreaterEqual(text.count("只读预览"), 2)
        self.ordinary.assert_called_once()
        plan, categories = self.ordinary.call_args.args
        self.assertEqual(set(categories), {"temp"})
        self.assertEqual({i.path for i in plan.items if i.category in categories}, {temp, late})
        self.system.assert_not_called()
        self.assertEqual(self.code, 0)

    def test_local_bat_refuses_unattended_and_missing_install(self):
        path = self.folder / "中文 空格 & ! 测试" / PACKAGE.name
        shutil.copytree(PACKAGE, path, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
        self.fixture_module(path)
        sample = self.file("Temp/不能确认.tmp")
        batch = path / "cleanup.bat"
        def call_batch(extra=""):
            return subprocess.run([os.environ["ComSpec"], "/d", "/c", batch.name + extra],
                                  cwd=path, input=b"1\r\nCLEAN\r\n", capture_output=True, timeout=10)
        missing = call_batch()
        self.assertEqual(missing.returncode, 1)
        self.assertIn(b"uv sync", missing.stdout)
        junction(PACKAGE / ".venv", path / ".venv")
        ignored = call_batch(" --yes")
        self.assertEqual(ignored.returncode, 1)
        self.assertIn(b"arguments", ignored.stdout)
        blocked = call_batch()
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("交互", (blocked.stderr + blocked.stdout).decode("utf8", errors="replace"))
        refused = run([PY, "-IB", "-X", "utf8", path / "local.py", "--yes"], self.folder)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("参数", refused.stderr)
        self.assertEqual(sample.read_bytes(), b"abc")

    def test_batch_keeps_window_open_and_preserves_python_exit(self):
        root = self.folder / "双击 启动"
        root.mkdir()
        shutil.copyfile(PACKAGE / "cleanup.bat", root / "cleanup.bat")
        junction(PACKAGE / ".venv", root / ".venv")

        def invoke(command):
            return subprocess.run([os.environ["ComSpec"], "/d", "/c", command],
                                  cwd=root, input=b"x", capture_output=True, timeout=10)

        prompt = invoke("pause").stdout.strip()
        self.assertTrue(prompt)
        for code in (0, 1, 2, 3, 9009):
            with self.subTest(code=code):
                (root / "local.py").write_text(f"raise SystemExit({code})\n", encoding="ascii")
                proc = invoke("cleanup.bat")
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertEqual(proc.stdout.count(prompt), 1, proc.stdout)


class Deletion(CleanupLab):
    def setUp(self):
        super().setUp()
        from windows_disk_cleanup import remove, scan
        self.remove, self.scan = remove, scan
        self.enterContext(self.machine())
        self.enterContext(patch.object(remove, "free_space", side_effect=[10_000, 9_999]))

    def apply(self, plan, categories=("temp",)):
        self.assertEqual(plan.local, self.local)
        self.assertTrue(all(i.path.is_relative_to(self.folder) for i in plan.items))
        output = io.StringIO()
        with redirect_stdout(output):
            self.code = self.remove.clean(plan, categories)
        return output.getvalue()

    def test_only_named_candidates_never_follows_replacement(self):
        expired = self.file("Temp/允许删除.TMP")
        other = self.file("Temp/changed.tmp")
        replaced = self.file("Temp/replaced.tmp")
        gone = self.file("Temp/missing.tmp")
        lock = self.file("Temp/busy.tmp")
        self.file("Temp/linked/绝不能删.tmp", b"sentinel")
        preserved = self.file(EDGE / "Default/Cache/Cache_Data/cache")
        plan = self.scan.collect()
        self.assertEqual(len(plan.items), 7)
        other.write_bytes(b"more")
        replaced.rename(replaced.with_suffix(".bak"))
        replaced.write_bytes(b"abc")
        gone.unlink()
        late = self.file("Temp/late.tmp")
        (self.temp / "linked").rename(self.temp / "moved")
        junction(self.guard.parent, self.temp / "linked")
        with lock.open("rb"):
            output = self.apply(plan)
        self.assertEqual(self.code, 3, output)
        self.assertIn("已删除 1 个", output)
        self.assertIn("占用", output)
        self.assertIn("-1 B", output)
        self.assertIn("变化", output)
        self.assertFalse(expired.exists())
        self.assertEqual(other.read_bytes(), b"more")
        for path in (preserved, replaced, late, lock):
            self.assertEqual(path.read_bytes(), b"abc")
        self.assertTrue((self.temp / "moved/绝不能删.tmp").exists())
        self.assertTrue(self.temp.is_dir())

    def test_closed_browser_only_no_profile_or_directory_deletion(self):
        edge = self.file(EDGE / "Profile 8/Code Cache/js/one")
        chrome = self.file(CHROME / "Default/Cache/Cache_Data/two")
        cookies = self.file(EDGE / "Profile 8/Network/Cookies")
        plan = self.scan.collect()
        with patch.object(self.scan.native, "processes", return_value={"chrome.exe"}):
            output = self.apply(plan, ("chrome", "edge"))
        self.assertEqual(self.code, 3, output)
        self.assertIn("正在运行", output)
        self.assertFalse(edge.exists())
        self.assertTrue(edge.parent.is_dir())
        self.assertTrue(chrome.is_file())
        self.assertTrue(cookies.is_file())

    def test_browser_restart_stops_remaining_profiles_for_this_run(self):
        for i in range(80):
            self.file(CHROME / f"Default/Cache/Cache_Data/{i}")
        later = self.file(CHROME / "Profile 8/Code Cache/js/last")
        plan = self.scan.collect()
        plan.items.sort(key=lambda i: i.path)
        # The browser starts during a large batch and exits again. The original
        # confirmation must not be reused for other profiles after this event.
        with patch.object(self.scan.native, "processes", side_effect=[set(), {"chrome.exe"}, set()]):
            output = self.apply(plan, ("chrome",))
        self.assertEqual(self.code, 3, output)
        self.assertIn("正在运行", output)
        self.assertTrue(later.is_file())

    def test_browser_starts_while_opening_the_parent_chain(self):
        target = self.file(CHROME / "Default/Cache/Cache_Data/keep")
        plan = self.scan.collect()
        native = self.scan.native
        opened = native.directory
        running = set()

        def pin(folder):
            if folder == target.parent:
                running.add("chrome.exe")
            return opened(folder)

        with patch.object(native, "directory", new=pin), patch.object(native, "processes", return_value=running):
            text = self.apply(plan, ("chrome",))
        self.assertEqual(self.code, 3, text)
        self.assertIn("正在运行", text)
        self.assertTrue(target.is_file())

    def test_root_replaced_or_unavailable_preserves_everything(self):
        target = self.file("Temp/leave.tmp")
        plan = self.scan.collect()
        with patch.object(self.scan.native, "local_directory", return_value=self.guard.parent):
            self.apply(plan)
        self.assertEqual(self.code, 1)
        self.assertTrue(target.is_file())
        with patch.object(self.scan.native, "local_directory", side_effect=OSError()):
            self.apply(plan)
        self.assertEqual(self.code, 1)
        self.assertTrue(target.is_file())

    def test_ordinary_success_and_precise_totals(self):
        items = [self.file(f"Temp/子 目录/{i}.tmp", b"ok") for i in range(5)]
        output = self.apply(self.scan.collect())
        self.assertEqual(self.code, 0, output)
        self.assertIn("已删除 5 个", output)
        self.assertIn("10 B", output)
        self.assertFalse(any(p.exists() for p in items))

    def test_long_path_verification_detects_pending_deletion(self):
        path, raw = self.long_file()
        plan = self.scan.collect()
        self.assertEqual([i.path for i in plan.items], [path])
        # FILE_READ_ATTRIBUTES with delete sharing can keep the file pending
        # after the deleting handle has been closed.
        with self.scan.native.opened(path) as keeper:
            text = self.apply(plan)
            self.assertEqual(self.scan.native.information(keeper).size_low, 4)
        self.assertEqual(self.code, 3, text)
        self.assertIn("无法核实", text)
        self.assertIn("合计已删除 0 个，文件逻辑大小 0 B", text)
        self.assertFalse(raw.exists())

    def test_long_path_real_deletion_and_verification(self):
        path, raw = self.long_file(deep=True)
        plan = self.scan.collect()
        self.assertEqual([i.path for i in plan.items], [path])
        text = self.apply(plan)
        self.assertEqual(self.code, 0, text)
        self.assertIn("已删除 1 个，文件逻辑大小 4 B", text)
        self.assertFalse(raw.exists())
        self.assertTrue(raw.parent.is_dir())

    def test_uncertain_path_errors_are_not_proof_of_deletion(self):
        paths = [self.file(f"Temp/error{n}.tmp") for n in (3, 206)]
        plan = self.scan.collect()
        errors = Mock(side_effect=[ctypes.WinError(3), ctypes.WinError(206)])
        with patch.object(self.remove, "_mark_delete"), patch.object(Path, "lstat", errors), \
                patch.object(os, "lstat", errors):
            text = self.apply(plan)
        self.assertEqual(self.code, 3, text)
        self.assertIn("合计已删除 0 个，文件逻辑大小 0 B", text)
        self.assertIn("无法核实删除结果 × 2", text)
        self.assertTrue(all(p.is_file() for p in paths))

    def test_only_one_candidate_expires_after_clock_rollback(self):
        exact = self.file("Temp/exact.tmp")
        older = self.file("Temp/old.tmp")
        threshold = NOW - 7 * DAY
        os.utime(exact, ns=(threshold, threshold))
        plan = self.scan.collect()
        plan.items.sort(key=lambda i: i.path)
        self.assertEqual([i.path for i in plan.items], [exact, older])
        with patch.object(self.scan, "time_ns", return_value=NOW - 10_000_000_000):
            text = self.apply(plan)
        self.assertEqual(self.code, 3, text)
        self.assertIn("合计已删除 1 个，文件逻辑大小 3 B", text)
        self.assertIn("超出确认范围 × 1", text)
        self.assertTrue(exact.is_file())
        self.assertFalse(older.exists())

    def test_invalid_first_candidate_never_opens_an_unapproved_parent(self):
        target = self.file("Temp/allow.tmp")
        plan = self.scan.collect()
        plan.items.insert(0, replace(plan.items[0], path=self.guard))
        native = self.scan.native
        with patch.object(native, "directory", wraps=native.directory) as directory:
            text = self.apply(plan)
        self.assertEqual(self.code, 3, text)
        self.assertIn("合计已删除 1 个", text)
        self.assertFalse(target.exists())
        self.assertTrue(all(c.args[0].is_relative_to(self.local) for c in directory.call_args_list))

    def test_same_size_rewrite_link_after_scan_and_unapproved_location(self):
        edited = self.file("Temp/edited.tmp")
        hard = self.file("Temp/hard.tmp")
        external = self.file("Downloads/name.tmp")
        plan = self.scan.collect()
        before = edited.stat()
        edited.write_bytes(b"xyz")
        os.utime(edited, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.link(hard, self.folder / "second.tmp")
        with self.scan.native.opened(external) as handle:
            actual = self.scan.native.file_state(handle)
        plan.items.append(replace(plan.items[0], path=external, state=actual))
        text = self.apply(plan)
        self.assertEqual(self.code, 3, text)
        self.assertIn("已删除 0 个", text)
        self.assertEqual(edited.read_bytes(), b"xyz")
        self.assertEqual(hard.read_bytes(), b"abc")
        self.assertEqual(external.read_bytes(), b"abc")

    def test_permission_and_unconfirmed_deletion(self):
        first = self.file("Temp/denied.tmp")
        second = self.file("Temp/unconfirmed.tmp")
        plan = self.scan.collect()
        with patch.object(self.remove, "_mark_delete", side_effect=[PermissionError(), None]):
            text = self.apply(plan)
        self.assertEqual(self.code, 3, text)
        self.assertIn("已删除 0 个", text)
        self.assertIn("拒绝访问", text)
        self.assertIn("无法核实", text)
        self.assertTrue(first.is_file() and second.is_file())


class Maintenance(Interactive):
    """Intercept every OS action. These tests never empty a bin or elevate a process."""
    def setUp(self):
        super().setUp()
        from windows_disk_cleanup import maintenance as m
        self.m = m
        self.query = self.enterContext(patch.object(m, "_bin_count", return_value=5))
        self.empty = self.enterContext(patch.object(m, "_empty_bin"))
        self.exe = self.enterContext(patch.object(m, "_system_executable",
                                                  side_effect=lambda name: Path("C:/Windows/System32") / name))
        self.open = self.enterContext(patch.object(m.subprocess, "Popen"))
        self.dism = self.enterContext(patch.object(m, "_elevate", return_value=0))

    def action(self, choice, answer):
        buf = io.StringIO()
        with patch("builtins.input", return_value=answer), redirect_stdout(buf):
            self.code = self.m.choose(choice)
        return buf.getvalue()

    def test_cancel_every_action(self):
        for action in ("B", "S", "D"):
            self.action(action, "CLEAN")
            self.assertEqual(self.code, 0)
        self.empty.assert_not_called()
        self.dism.assert_not_called()
        self.open.assert_not_called()
        self.box.assert_not_called()

    def test_desktop_refusal_or_error_stops_bin_and_elevation(self):
        for action, answer, scope in [("B", "EMPTY C", "C 盘回收站"), ("D", "DISM", "DISM")]:
            for result, code in [(2, 0), (0, 1), (-1, 1), (OSError(), 1)]:
                with self.subTest(action=action, result=result):
                    self.box.reset_mock()
                    self.box.side_effect = [result]
                    text = self.action(action, answer)
                    self.assertEqual(self.code, code, text)
                    self.empty.assert_not_called()
                    self.dism.assert_not_called()
                    self.open.assert_not_called()
                    self.box.assert_called_once()
                    self.assertIn(scope, self.box.call_args.args[1])
                    self.assertIn("取消" if not code else "桌面确认", text)

    def test_bin_confirms_and_checks_result(self):
        self.query.side_effect = [5, 5, 0]
        text = self.action("B", "EMPTY C")
        self.assertEqual(self.code, 0)
        self.assertIn("永久", text)
        self.assertIn("已清空", text)
        self.empty.assert_called_once_with()
        self.box.assert_called_once()
        self.query.side_effect = [8, 8, 2]
        self.assertIn("无法核实", self.action("B", "EMPTY C"))
        self.assertNotEqual(self.code, 0)
        self.query.side_effect = [OSError()]
        self.action("B", "EMPTY C")
        self.assertEqual(self.code, 1)
        self.assertEqual(self.empty.call_count, 2)

    def test_recheck_bin_after_confirmation_and_never_retry_errors(self):
        self.query.side_effect = [5, 0]
        text = self.action("B", "EMPTY C")
        self.assertEqual(self.code, 0, text)
        self.assertIn("未发出清空请求", text)
        self.assertNotIn("已清空", text)
        self.empty.assert_not_called()
        self.query.side_effect = [5, OSError("query failed")]
        self.action("B", "EMPTY C")
        self.assertEqual(self.code, 1)
        self.empty.assert_not_called()
        self.query.side_effect = [5, 1]
        self.empty.side_effect = OSError("HRESULT 0x8000FFFF")
        text = self.action("B", "EMPTY C")
        self.assertEqual(self.code, 1)
        self.assertIn("0x8000FFFF", text)
        self.assertNotIn("已清空", text)
        self.empty.assert_called_once_with()

    def test_cleanmgr_scope_and_launch_only(self):
        text = self.action("S", "OPEN")
        self.assertEqual(self.code, 0)
        self.assertIn("已打开", text)
        self.assertNotIn("清理完成", text)
        self.assertEqual(self.open.call_args.args[0], [r"C:\Windows\System32\cleanmgr.exe", "/d", "C"])
        self.open.side_effect = FileNotFoundError()
        self.action("S", "OPEN")
        self.assertEqual(self.code, 1)
        self.dism.assert_not_called()
        self.box.assert_not_called()

    def test_dism_codes_absolute_executable_and_fixed_options(self):
        for status, expected, word in [(0, 0, "成功"), (3010, 0, "重启"), (87, 1, "失败")]:
            with self.subTest(status=status):
                self.dism.return_value = status
                text = self.action("D", "DISM")
                self.dism.assert_called_with(Path("C:/Windows/System32/Dism.exe"),
                                              "/Online /Cleanup-Image /StartComponentCleanup /NoRestart")
                self.assertEqual(self.code, expected)
                self.assertIn(word, text)
                self.assertIn(str(status), text)
        self.assertEqual(self.box.call_count, 3)
        self.dism.side_effect = PermissionError(13, "cancel", None, 1223)
        self.assertIn("取消", self.action("D", "DISM"))
        self.assertEqual(self.code, 0)
        self.dism.side_effect = OSError("missing process")
        self.action("D", "DISM")
        self.assertEqual(self.code, 1)
        self.exe.side_effect = lambda name: Path("D:/Windows/System32") / name
        self.dism.reset_mock()
        self.assertIn("C 盘", self.action("D", "DISM"))
        self.assertEqual(self.code, 1)
        self.dism.assert_not_called()
        self.empty.assert_not_called()


class ShellApi(CleanupLab):
    def test_shell_receives_explicit_c_root(self):
        from windows_disk_cleanup import native, maintenance
        fake = Mock(return_value=0)
        with patch.object(native, "function", return_value=fake):
            maintenance._empty_bin()
            fake.assert_called_once_with(None, "C:\\", 1)
            fake.return_value = -1
            with self.assertRaises(OSError):
                maintenance._empty_bin()
            self.assertEqual(fake.call_count, 2)

    def test_uac_verb_working_directory_exit_and_handle_cleanup(self):
        from windows_disk_cleanup import native, maintenance
        exe = Path("C:/Windows/System32/Dism.exe")
        def start(data):
            request = data._obj
            self.assertEqual(request.lpVerb, "runas")
            self.assertEqual(request.lpDirectory, str(exe.parent))
            self.assertEqual(request.lpFile, str(exe))
            self.assertEqual(request.lpParameters, "fixed")
            self.assertEqual(request.cbSize, 112)
            request.hProcess = 42
            return True
        def result(handle, data):
            self.assertEqual(handle, 42)
            data._obj.value = 3010
            return True
        functions = dict(ShellExecuteExW=start, WaitForSingleObject=lambda *args: 0,
                         GetExitCodeProcess=result, CoInitializeEx=lambda *args: 0, CoUninitialize=Mock())
        with patch.object(native, "function", side_effect=lambda dll, name, *_: functions[name]), \
                patch.object(native, "close") as close:
            self.assertEqual(maintenance._elevate(exe, "fixed"), 3010)
            close.assert_called_once_with(42)
