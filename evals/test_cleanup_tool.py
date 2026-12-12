"""W1 and W7. Exercise the real JSON interface against a disposable tool copy."""
from copy import deepcopy
import json
import os
import shutil
import uuid
from unittest.mock import patch

from cleanup_lab import CleanupLab, EDGE, PACKAGE, PY, TOOL
from support import EPUB_PY, ROOT, TOOLS, run
from test_files import junction
from test_packages import sandbox_source
from test_publish import installer, location
from adapters.claude_result import inspect_event, reply
from exo.protocol import Unconfirmed, check_result
from exo.release import HOSTS, verify_installed


class Runner(CleanupLab):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "工具 仓库"
        tools = self.root / "tools"
        self.package = tools / PACKAGE.name
        self.runner = tools / "run_tool.py"
        ignore = shutil.ignore_patterns(".venv", "__pycache__")
        shutil.copytree(PACKAGE, self.package, ignore=ignore)
        shutil.copytree(TOOLS / "exo", tools / "exo", ignore=ignore)
        shutil.copyfile(TOOLS / "run_tool.py", self.runner)
        junction(PY.parents[1], self.package / ".venv")
        self.fixture_module(self.package)
        for name in ("local", "maintenance", "remove", "confirm"):
            (self.package / (name + ".py")).write_text("raise AssertionError('execution import')\n")
        self.env = {"EXOCORTEX_HOME": str(self.root)}
        self.private = self.file("Temp/私人信息.tmp")
        self.file(EDGE / "Profile 3/Cache/Cache_Data/secret", b"12")

    def call(self, *extra, identity=True, py=PY, home=None):
        uid = ["--run-id", self.uid] if identity else []
        env = dict(self.env, EXOCORTEX_HOME=str(home)) if home else self.env
        proc = run([py, "-IB", "-X", "utf8", self.runner, TOOL, *uid, *extra], self.folder, env=env)
        self.assertNotIn("Traceback", proc.stderr)
        for private in ("私人信息", "secret", "private-path", "用户 甲", str(self.local)):
            self.assertNotIn(private, proc.stdout + proc.stderr)
        self.assertEqual(self.private.read_bytes(), b"abc")
        return proc

    def test_preview_matches_cli_and_returns_no_artifact(self):
        for expected, code, busy in [(5, 0, ()), (3, 3, ("msedge.exe",))]:
            self.uid = str(uuid.uuid4())
            self.fixture_module(self.package, running=busy)
            proc = self.call()
            self.assertEqual(proc.returncode, code, proc.stdout)
            msg = check_result(self.uid, code, proc.stdout, tool=TOOL)
            self.assertIsNone(msg["output"])
            self.assertEqual(msg["effective_args"], dict(tool=TOOL, action="preview", drive="C", days=7))
            checks = msg["checks"]
            self.assertTrue(checks["read_only"])
            self.assertEqual(checks["deleted"], 0)
            self.assertEqual(checks["bytes"], expected)
            self.assertEqual(checks["files"], 2 if not busy else 1)
            self.assertEqual(checks["categories"]["temp"]["bytes"], 3)
            preview = run([PY, "-IB", "-X", "utf8", self.package / "preview.py"], self.folder)
            self.assertEqual(preview.returncode, code)
            self.assertIn(f"共 {checks['files']} 个候选文件，估算 {expected} B", preview.stdout)
        self.fixture_module(self.package, fail=True)
        failure = self.call()
        self.assertEqual(failure.returncode, 1)
        failed = check_result(self.uid, 1, failure.stdout, tool=TOOL)
        self.assertEqual(failed["checks"], {"stage": "scan"})

    def test_rejects_execution_and_invalid_environment(self):
        for flags in [("--execute",), ("--yes",), ("--overwrite",),
                      ("--root", self.local), (self.private,), ("--confirm", "CLEAN"), ("-o", self.guard)]:
            with self.subTest(flags=flags):
                proc = self.call(*flags)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(check_result(self.uid, 1, proc.stdout, tool=TOOL)["checks"]["stage"], "input")
        for args in ([], ["--run-id", "invalid"], ["--run-id", self.uid] * 2):
            proc = self.call(*args, identity=False)
            self.assertEqual(proc.returncode, 1)
            self.assertIsNone(json.loads(proc.stdout)["run_id"])
            with self.assertRaises(Unconfirmed):
                check_result(self.uid, 1, proc.stdout, tool=TOOL)
        for options in ({"py": EPUB_PY}, {"home": self.folder}):
            proc = self.call(**options)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["checks"]["stage"], "environment")

    def test_reject_inconsistent_or_disclosing_preview(self):
        self.fixture_module(self.package, running=("msedge.exe",))
        proc = self.call()
        self.assertEqual(proc.returncode, 3, proc.stdout)
        good = check_result(self.uid, 3, proc.stdout, tool=TOOL)
        bad = []
        for key, value in [
                ("run_id", str(uuid.uuid4())), ("output", str(self.guard)),
                ("status", "ok"), ("reason", str(self.private)), ("extra", {}),
                ("effective_args.action", "delete"), ("effective_args.days", 0),
                ("checks.names", [str(self.private)]), ("checks.deleted", 1),
                ("checks.deleted", False), ("checks.read_only", 1),
                ("checks.files", -1), ("checks.bytes", 0),
                ("checks.categories.chrome.files", False), ("checks.categories.chrome.bytes", -1),
                ("checks.categories.temp.skipped", {str(self.private): 1}),
                ("checks.categories.edge.skipped", {}), ("checks.categories.edge.files", 1),
                ("checks.categories.chrome", {"files": 0, "bytes": 0, "skipped": {"running": 0}})]:
            msg = deepcopy(good)
            row = msg
            *parents, key = key.split(".")
            for parent in parents:
                row = row[parent]
            row[key] = value
            bad.append(json.dumps(msg))
        for raw in [*bad, "", proc.stdout * 2, proc.stdout[:100]]:
            with self.subTest(raw=raw), self.assertRaises(Unconfirmed):
                check_result(self.uid, 3, raw, tool=TOOL)
        for code, tool in [(0, TOOL), (3, "id-photo-sheet")]:
            with self.assertRaises(Unconfirmed):
                check_result(self.uid, code, proc.stdout, tool=tool)


class Installation(CleanupLab):
    def test_git_excludes_copies_only_and_skill_is_read_only(self):
        for host in ("agents", "codex", "dsh", "claude"):
            proc = run(["git", "-c", "core.excludesFile=", "check-ignore", "--no-index",
                        f".{host}/skills/{TOOL}/SKILL.md"], ROOT)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        entry = f"skills/{TOOL}/SKILL.md"
        self.assertEqual(run(["git", "-c", "core.excludesFile=", "check-ignore", "--no-index",
                              entry], ROOT).returncode, 1)
        policy = (ROOT / entry).read_text(encoding="utf-8")
        for word in ("只读", "不得", "cleanup.bat", "双击", "桌面弹窗", "limited/3"):
            self.assertIn(word, policy)
        for word in ("CLEAN", "EMPTY C", "allowed-tools"):
            self.assertNotIn(word, policy)

    def test_install_invoke_and_revoke(self):
        root, home, state = self.folder / "checkout", self.folder / "home", self.folder / "state"
        sandbox_source(root)
        package = root / "tools" / PACKAGE.name
        self.fixture_module(package, running=("msedge.exe",))
        junction(PY.parents[1], package / ".venv")
        self.file("Temp/不会删除.tmp")
        env = dict(EXOCORTEX_HOME=str(root), EXOCORTEX_STATE_DIR=str(state))
        folders = {host: home / f".{host}/skills" for host in HOSTS}
        config = dict(home=str(home), project=str(root),
                      locations=[location(host, where, TOOL) for host, where in folders.items()])
        before = installer.preview(root, config, state)
        self.assertFalse(before["blocked"])
        self.assertEqual(len(before["targets"]), 3)
        release = installer.publish(root, config, state, before["approval"])
        with patch.dict(os.environ, env):
            for host, where in folders.items():
                uid = str(uuid.uuid4())
                script = where / TOOL / "launch.py"
                result = run([PY, "-IB", "-X", "utf8", script, "--run-id", uid], self.folder, env=env)
                self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
                evidence = verify_installed(root, TOOL, script.parent)
                msg = check_result(uid, 3, result.stdout, installation=evidence, tool=TOOL)
                self.assertIsNone(msg["output"])
                self.assertEqual(msg["checks"]["files"], 1)
                if host == "claude":
                    kind = "PostToolUseFailure"
                    event = dict(tool_name="Bash", hook_event_name=kind,
                                 tool_input=dict(command=f'python "{script.as_posix()}" --run-id {uid}'),
                                 error="Exit code 3\n" + result.stdout)
                    status = inspect_event(event, root)
                    self.assertEqual(status, "preview_limited")
                    note = reply(kind, status)["hookSpecificOutput"]["additionalContext"]
                    self.assertIn("未删除", note)
                    self.assertNotIn("实排", note)
                    self.assertNotIn("交付文件", note)
                    for actual in ("preview", "preview_limited"):
                        note = reply("PostToolUse", actual)["hookSpecificOutput"]["additionalContext"]
                        self.assertIn("预览", note)
                        self.assertNotIn("文件摘要", note)
            with (package / "scan.py").open("a", encoding="utf-8") as stream:
                stream.write("\nraise AssertionError('must never run')\n")
            denied = run([PY, "-IB", "-X", "utf8", script, "--run-id", uid], self.folder, env=env)
            self.assertEqual(denied.returncode, 1, denied.stdout)
            self.assertEqual(json.loads(denied.stdout)["checks"]["stage"], "launch")
        rid = release["release_id"]
        approval = installer.preview_revoke(state, rid, config)["approval"]
        self.assertFalse(installer.revoke(state, rid, config, approval)["conflicts"])
        for where in folders.values():
            self.assertFalse((where / TOOL).exists())
