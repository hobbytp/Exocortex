"""W1–W3. All Git operations and records belong to a disposable fixture."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import shlex
import subprocess
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from memory_lab import MemoryLab, NOTE, WIDTH
from support import EPUB_PY, run
from test_files import junction
from test_publish import installer, location
from adapters.claude_result import inspect_event
from exo.protocol import Unconfirmed, check_result
from exo.release import verify_installed


class WorktreeNotes(MemoryLab):
    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.folder, check=True, capture_output=True)

    def setUp(self):
        super().setUp()
        self.origin = self.folder / "origin.git"
        self.main = self.folder / "primary"
        self.git("init", "--bare", "-b", "main", self.origin)
        self.git("clone", self.origin, self.main)
        self.a, self.b = (self.folder / name / "reading" for name in ("first", "second"))
        for branch, work in (("one", self.a), ("two", self.b)):
            self.git("-C", self.main, "worktree", "add", "--orphan", "-b", branch, work)

    def member(self, cwd, action="join", **kw):
        return self.query(cwd, "exo-learn", "--scope", "shared", "--action", action, "--root", ".", **kw)

    def shared(self, cwd, *flags, **kw):
        return self.query(cwd, "exo-recall", "--scope", "shared", *flags, **kw)

    def pair(self):
        for path in (self.a, self.b):
            self.bind(path)
            self.member(path)
        return self.learn(self.a, NOTE, "初版", "T1", scope="shared")

    def test_K8_simultaneous_long_shared_corrections_exit_and_withdrawal(self):
        first = self.pair()
        home = self.folder / "profile"
        host = home / ".codex/skills"
        cfg = dict(home=str(home), project=str(self.a), locations=[location("codex", host, "exo-learn", "exo-recall")],
                   memory_dir=str(self.memory))
        plan = installer.preview(self.checkout, cfg, self.state)
        installer.publish(self.checkout, cfg, self.state, plan["approval"])

        def correct(work):
            data = (("例" * 1000) + "\nSENTINEL-" + work.parent.name).encode()
            flags = ["--run-id", str(uuid.uuid4()), "--scope", "shared", "--topic", NOTE, "--source", "S",
                     "--action", "correct", "--version", first["version"], "--value-stdin",
                     "--value-sha256", hashlib.sha256(data).hexdigest()]
            return run([EPUB_PY, "-IB", host / "exo-learn/launch.py", *flags], work,
                       env=self.env, input_bytes=data)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = sorted(pool.map(correct, (self.a, self.b)), key=lambda p: p.returncode)
        self.assertEqual([p.returncode for p in replies], [0, 1], [p.stderr for p in replies])
        for reply in replies:
            self.assertNotIn("SENTINEL", reply.stdout + reply.stderr)
        self.assertIn("版本", json.loads(replies[1].stdout)["reason"])
        saved = json.loads(replies[0].stdout)["result"]
        hits = self.shared(self.b, "--search", "sentinel")
        self.assertEqual(hits["items"][0]["id"], saved["change"]["id"])
        stale = self.shared(self.b, "--topic", NOTE, "--record-id", first["record"]["id"], code=1)
        self.assertIn("重新选择", stale["reason"])
        self.assertNotIn("SENTINEL", json.dumps(stale))
        selected = ["--topic", NOTE, "--record-id", hits["items"][0]["id"]]
        args = ["--run-id", str(uuid.uuid4()), "--scope", "shared", *selected]
        reply = run([EPUB_PY, "-IB", host / "exo-recall/launch.py", *args], self.a, env=self.env)
        self.assertEqual(reply.returncode, 0, (reply.stdout, reply.stderr))
        with patch.dict(os.environ, self.env):
            installed = verify_installed(self.checkout, "exo-recall", host / "exo-recall")
            kwargs = dict(tool="exo-recall", argv=args, home=self.checkout, cwd=self.a, installation=installed)
            self.assertIn("SENTINEL", check_result(args[1], 0, reply.stdout, **kwargs)["result"]["value"])
            self.member(self.a, "leave")
            with self.assertRaises(Unconfirmed):
                check_result(args[1], 0, reply.stdout, **kwargs)
        self.shared(self.a, "--topic", NOTE, code=1)
        self.assertNotIn("SENTINEL", json.dumps(self.shared(self.a, *selected, code=1)))
        self.learn(self.b, NOTE, None, "W", "--action", "withdraw", "--version", saved["version"], scope="shared")
        self.assertNotIn("SENTINEL", json.dumps(self.shared(self.b, *selected, code=1)))
        self.assertEqual(self.shared(self.b, "--search", "sentinel")["total"], 0)
        rows = self.shared(self.b, "--topic", NOTE, "--history")["history"]
        self.assertEqual([r["status"] for r in rows], ["superseded", "withdrawn", "withdrawal"])
        self.assertEqual(rows[2]["replaces"], [rows[1]["id"]])

    def test_W2_W3_installed_handoff_membership_receipts_and_hook(self):
        home = self.folder / "profile"
        hosts = {self.a: home / ".codex/skills", self.b: home / ".claude/skills"}
        locations = [location(name, hosts[work], "exo-learn", "exo-recall")
                     for name, work in (("codex", self.a), ("claude", self.b))]
        config = dict(home=str(home), project=str(self.a), locations=locations, memory_dir=str(self.memory))
        plan = installer.preview(self.checkout, config, self.state)
        installer.publish(self.checkout, config, self.state, plan["approval"])
        self.bind(self.a)
        self.bind(self.b)
        self.learn(self.a, NOTE, "合成内部案例")

        def invoke(work, tool, *args, fake=None):
            script = hosts[work] / tool / "launch.py"
            flags = ["--run-id", str(uuid.uuid4()), "--scope", "shared", *args]
            proc = run([EPUB_PY, "-IB", script, *flags], work, env=self.env)
            self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
            msg = json.loads(proc.stdout)
            self.assertEqual(msg["skill_source"], str(script.parent))
            if work == self.b:
                event = dict(tool_name="Bash", hook_event_name="PostToolUse", cwd=str(work),
                             tool_input=dict(command=shlex.join(["python", "-IB", script.as_posix(), *flags])),
                             tool_response=dict(stdout=proc.stdout, exitCode=0))
                with patch.dict(os.environ, self.env):
                    self.assertEqual(inspect_event(event, self.checkout), "memory")
                    if fake:
                        swapped = shlex.join(["python", "-IB", script.as_posix(), *flags[:4], *fake])
                        self.assertEqual(inspect_event(dict(event, tool_input=dict(command=swapped)),
                                                       self.checkout), "unconfirmed")
                    msg["result"]["project_id"] = str(uuid.uuid4())
                    event["tool_response"]["stdout"] = json.dumps(msg)
                    self.assertEqual(inspect_event(event, self.checkout), "unconfirmed")
            return json.loads(proc.stdout)["result"]

        join = ["--action", "join", "--root", "."]
        save = ["--topic", NOTE, "--value", "只用脱敏方法", "--source", "合成案例"]
        first = invoke(self.a, "exo-learn", *join)
        other = invoke(self.b, "exo-learn", *join, fake=save)
        self.assertEqual(first["project_id"], other["project_id"])
        saved = invoke(self.b, "exo-learn", *save, fake=join)
        listed = invoke(self.a, "exo-recall", "--list-topics")
        self.assertEqual(listed["items"][0]["id"], saved["record"]["id"])
        self.assertEqual(invoke(self.b, "exo-recall", "--search", "脱敏"), dict(listed, root=str(self.b)))
        read = invoke(self.a, "exo-recall", "--topic", NOTE)
        fixed = invoke(self.a, "exo-learn", "--action", "correct", "--topic", NOTE, "--value", "新方法",
                       "--version", read["version"], "--source", "修订")
        self.assertFalse(invoke(self.b, "exo-learn", "--action", "leave", "--root", ".", fake=join)["member"])
        self.shared(self.b, "--topic", NOTE, code=1)
        invoke(self.b, "exo-learn", *join)
        latest = invoke(self.b, "exo-recall", "--topic", NOTE)
        self.assertEqual(latest["version"], fixed["version"])
        invoke(self.b, "exo-learn", "--action", "withdraw", "--topic", NOTE,
               "--version", latest["version"], "--source", "W")
        self.assertEqual(invoke(self.a, "exo-recall", "--list-topics")["total"], 0)
        self.assertEqual(self.recall(self.a, NOTE)["value"], "合成内部案例")

    def test_W1_bound_registered_root_and_explicit_join_only(self):
        self.member(self.a, code=1)
        self.assertEqual(self.snapshot(), {})
        private = self.bind(self.a)
        self.bind(self.b)
        self.bind(self.repo)
        self.member(self.repo, code=1)
        child = self.a / "child"
        child.mkdir()
        for args in ([], ["--root", ".", "--topic", NOTE], ["--root", ".", "--value", "x"],
                     ["--root", ".", "--version", "v"], ["--root", ".", "--source", "S"]):
            self.query(self.a, "exo-learn", "--scope", "shared", "--action", "join", *args, code=1)
        self.query(child, "exo-learn", "--scope", "shared", "--action", "join", "--root", self.a, code=1)
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_CONFIG_PARAMETERS"):
            self.member(self.a, env=dict(self.env, **{name: str(self.main)}), code=1)
        sandbox = dict(self.env, GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="safe.directory",
                       GIT_CONFIG_VALUE_0=self.a.as_posix(), GIT_CONFIG_KEY_1="safe.directory",
                       GIT_CONFIG_VALUE_1=self.a.as_posix() + "/*")
        for override in (dict(GIT_CONFIG_KEY_1="core.worktree"), dict(GIT_CONFIG_VALUE_1="*"),
                         dict(GIT_CONFIG_VALUE_1=".."), dict(GIT_CONFIG_COUNT="-1"), dict(GIT_CONFIG_COUNT="3")):
            self.member(self.a, env=dict(sandbox, **override), code=1)
        self.shared(self.b, "--list-topics", code=1)
        self.assertFalse((self.memory / "shared").exists())
        joined = self.member(self.a, env=sandbox)
        self.assertTrue(joined["member"] and joined["reread"])
        self.assertEqual(joined["root"], str(self.a))
        self.assertNotEqual(joined["project_id"], private["project_id"])
        self.assertEqual(self.member(self.a), joined)
        self.learn(self.a, NOTE, "不向未加入者披露", scope="shared")
        before = self.snapshot()
        log = self.instrument()
        for args in (["--topic", NOTE], ["--topic", NOTE, "--history"], ["--list-topics"], ["--search", "队列"]):
            failure = self.shared(self.b, *args, code=1)
            for marker in (NOTE, "不向未加入者披露", "total", "items"):
                self.assertNotIn(marker, json.dumps(failure, ensure_ascii=False))
        self.learn(self.b, NOTE, "不能提交", scope="shared", code=1)
        self.shared(self.b, "--list-topics", "--root", self.a, code=1)
        self.assertEqual(self.opened(log), [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.member(self.b)["project_id"], joined["project_id"])
        self.assertEqual(self.shared(self.b, "--topic", NOTE)["value"], "不向未加入者披露")

    def test_W1_W2_same_remote_clone_nested_projects_and_alias(self):
        self.bind(self.main)
        book = self.member(self.main)
        self.learn(self.main, NOTE, "共同记录", scope="shared")
        clone = self.folder / "other/primary"
        self.git("clone", self.origin, clone)
        self.bind(clone)
        self.assertNotEqual(self.member(clone)["project_id"], book["project_id"])
        self.assertEqual(self.shared(clone, "--list-topics")["total"], 0)
        alias = self.folder / "alias"
        junction(self.main, alias)
        self.assertEqual(self.shared(alias, "--topic", NOTE)["value"], "共同记录")
        nested = self.main / "nested"
        subproject = self.main / "subproject"
        subproject.mkdir()
        self.assertEqual(self.shared(subproject, "--topic", NOTE)["value"], "共同记录")
        self.git("init", nested)
        self.bind(subproject)
        for work in (nested, subproject):
            self.member(work, code=1)
            for args in ([], ["--root", self.main], ["--workspace", self.main]):
                self.shared(work, "--list-topics", *args, code=1)
        self.bind(self.a)
        self.bind(self.b)
        with (self.a / ".git").open("r+b") as marker:
            marker.write((self.b / ".git").read_bytes())
            marker.truncate()
        self.member(self.a, code=1)

    def test_W2_private_notes_preferences_and_shared_revisions(self):
        books = []
        for work, width in ((self.a, 1100), (self.b, 1200)):
            self.bind(work)
            self.learn(work, NOTE, str(width))
            self.learn(work, WIDTH, width)
            books.append(self.member(work)["project_id"])
        self.assertEqual(books[0], books[1])
        self.learn(self.a, NOTE, "个人", scope="personal")
        before = self.snapshot()
        shared = self.learn(self.a, NOTE, "共享双栈", "S1", scope="shared")
        self.assertEqual(self.shared(self.b, "--search", "双栈")["items"][0]["id"], shared["record"]["id"])
        self.assertEqual(self.shared(self.b, "--topic", NOTE)["record"], shared["record"])
        self.assertEqual(self.shared(self.a, "--list-topics")["total"], 1)
        for work, width in ((self.a, 1100), (self.b, 1200)):
            self.assertEqual(self.recall(work, NOTE)["value"], str(width))
            self.assertEqual(self.recall(work, WIDTH)["value"], width)
            self.learn(work, scope="shared", code=1)
            self.shared(work, "--topic", WIDTH, code=1)
            for tool in ("exo-review", "exo-improve"):
                self.query(work, tool, "--topic", NOTE, "--scope", "shared", code=1)
        new = self.learn(self.b, NOTE, "共享修订", "S2", "--action", "correct",
                         "--version", shared["version"], scope="shared")
        self.learn(self.a, NOTE, None, "W", "--action", "withdraw", "--version", new["version"], scope="shared")
        self.assertEqual(self.shared(self.b, "--search", "共享")["total"], 0)
        history = self.shared(self.b, "--topic", NOTE, "--history")
        self.assertEqual([r["status"] for r in history["history"]], ["superseded", "withdrawn", "withdrawal"])
        self.assertTrue(all(r["project_id"] == books[0] and r["scope"] == "shared" for r in history["history"]))
        self.assertEqual({k: v for k, v in self.snapshot().items() if "topics" not in Path(k).parts}, before)

    def test_W3_leave_rejoin_old_session_recreated_worktree_and_branch(self):
        old = self.pair()
        self.git("-C", self.a, "switch", "--orphan", "new-branch")
        self.assertEqual(self.shared(self.a, "--topic", NOTE)["record"], old["record"])
        left = self.member(self.a, "leave")
        self.assertFalse(left["member"])
        self.assertEqual(left, self.member(self.a, "leave"))
        self.shared(self.a, "--topic", NOTE, "--history", code=1)
        self.shared(self.a, "--search", "初版", code=1)
        self.learn(self.a, "其他", "不允许", scope="shared", code=1)
        new = self.learn(self.b, NOTE, "修订", "T2", "--action", "correct", "--version",
                         old["version"], scope="shared")
        self.member(self.a)
        before = self.snapshot()
        stale = self.learn(self.a, NOTE, "旧草稿", "T3", "--action", "correct", "--version",
                           old["version"], scope="shared", code=1)
        self.assertIn("版本", stale["reason"])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.shared(self.a, "--topic", NOTE)["record"], new["record"])
        self.assertTrue(self.a.resolve().is_relative_to(self.folder.resolve()))
        self.git("-C", self.main, "worktree", "remove", self.a)
        self.git("-C", self.main, "worktree", "add", "--orphan", "-b", "reused", self.a)
        self.shared(self.a, "--list-topics", code=1)
        self.member(self.a, code=1)
        self.bind(self.a)
        self.shared(self.a, "--list-topics", code=1)
        self.learn(self.b, NOTE, None, "W", "--action", "withdraw", "--version", new["version"], scope="shared")
        self.member(self.b, "leave")
        self.shared(self.b, "--list-topics", code=1)
        self.assertEqual(self.member(self.a)["project_id"], old["project_id"])
        self.assertEqual(self.shared(self.a, "--list-topics")["total"], 0)
        history = self.shared(self.a, "--topic", NOTE, "--history")
        self.assertIsNone(history["record"])
        self.assertEqual([r["source"] for r in history["history"]], ["T1", "T2", "W"])

    def test_W3_missing_members_replaced_common_directory_and_failed_reread(self):
        self.bind(self.main)
        self.member(self.main)
        self.learn(self.main, NOTE, "保留历史", scope="shared")
        members = next(self.memory.rglob("members.json"))
        saved = members.read_bytes()
        members.unlink()
        self.member(self.main, code=1)
        self.assertFalse(members.exists())
        members.write_bytes(saved)
        original = self.caller
        self.caller = original.parent / "interrupt.py"
        self.caller.write_text("""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import run_tool
def interrupt(event, args):
    if event == "os.rename" and str(args[1]).endswith("members.json"):
        def deny(event, args):
            if event == "open" and str(args[0]).endswith("members.json"):
                raise PermissionError("synthetic")
        sys.addaudithook(deny)
sys.addaudithook(interrupt)
run_tool.main()
""", encoding="utf-8")
        self.assertIn("未确认", self.member(self.main, "leave", code=1)["reason"])
        self.caller = original
        self.shared(self.main, "--topic", NOTE, code=1)
        self.member(self.main)
        (self.main / ".git").rename(self.folder / "previous-git")
        self.git("init", self.main)
        before = self.snapshot()
        log = self.instrument()
        self.member(self.main, code=1)
        self.shared(self.main, "--topic", NOTE, code=1)
        self.assertFalse(self.opened(log))
        self.assertEqual(before, self.snapshot())

    def test_W3_order_updates_and_leave_under_one_lock(self):
        current = self.pair()
        wrapper = self.caller.parent / "ordered.py"
        wrapper.write_text("""
import os, sys
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__))
import run_tool
from exo import worktree, history
lock = worktree.directory_lock
receipt = Path(os.environ["EXO_ORDER"])
@contextmanager
def synchronize(folder):
    assert folder.parent.name == "shared"
    receipt.touch()
    with lock(folder):
        receipt.with_suffix(".held").touch()
        if sys.stdin.readline().strip() != "go":
            raise SystemExit(2)
        yield
@contextmanager
def nested(folder):
    assert folder.parent.name == "topics" and receipt.with_suffix(".held").exists()
    with lock(folder):
        yield
worktree.directory_lock = synchronize
history.directory_lock = nested
run_tool.main()
""", encoding="utf-8")
        for first, second in (("A", "B"), ("B", "A"), ("leave", "A"), ("A", "leave")):
            clients = []
            try:
                for i, action in enumerate((first, second)):
                    stamp = self.folder / str(uuid.uuid4())
                    flags = (["--action", "leave", "--root", "."] if action == "leave" else
                             ["--action", "correct", "--topic", NOTE, "--source", action, "--value", action,
                              "--version", current["version"]])
                    env = dict(os.environ, **self.env, EXO_ORDER=str(stamp))
                    env.pop("EXOCORTEX_SKILL_SOURCE", None)
                    cmd = [EPUB_PY, "-IB", wrapper, "exo-learn", "--run-id", str(uuid.uuid4()),
                           "--scope", "shared", *flags]
                    proc = subprocess.Popen(cmd, cwd=self.b if action == "B" else self.a, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    clients.append(proc)
                    deadline = time.monotonic() + 20
                    while not (stamp if i else stamp.with_suffix(".held")).exists():
                        self.assertIsNone(proc.poll())
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.025)
                self.assertFalse(stamp.with_suffix(".held").exists())
                success, _ = clients[0].communicate(b"go\n", timeout=25)
                self.assertEqual(clients[0].returncode, 0, success)
                reply, _ = clients[1].communicate(b"go\n", timeout=25)
                self.assertEqual(clients[1].returncode, 0 if second == "leave" else 1, reply)
                if second != "leave":
                    self.assertIn("未加入" if first == "leave" else "版本", json.loads(reply)["reason"])
            finally:
                for proc in clients:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            if "leave" in (first, second):
                self.shared(self.a, "--list-topics", code=1)
                self.member(self.a)
            current = self.shared(self.b, "--topic", NOTE, "--history")
        self.assertEqual([r["source"] for r in current["history"]], ["T1", "A", "B", "A"])
