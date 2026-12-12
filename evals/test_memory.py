"""First-use, identity, provenance and independent memory directories (A11/A17/A23/A24)."""
import os
from pathlib import Path

from memory_lab import MemoryLab, WIDTH, NOTE, LESSON
from support import digest
from test_files import junction


class FirstUse(MemoryLab):
    def test_A23_choices_cancel_one_root_and_no_leak(self):
        prompt = self.learn(self.a, WIDTH, 1200, "T1", "--workspace", self.repo, code=1)
        self.assertEqual(set(prompt["checks"]["choices"]), {str(self.a), str(self.repo)})
        self.assertEqual(list(self.memory.iterdir()), [])
        self.assertIsNone(self.recall(self.b, NOTE)["record"])
        self.assertEqual(list(self.memory.iterdir()), [])
        saved = self.learn(self.a, WIDTH, 1200, "T1", "--root", ".")
        record = saved["record"]
        self.assertEqual((record["value"], record["source"], record["scope"]), (1200, "T1", "project"))
        self.assertEqual(record["status"], "active")
        self.assertEqual(saved["root"], str(self.a))
        self.assertEqual(self.recall(self.a / "chapter")["record"], record)
        self.assertEqual(self.recall(self.b)["value"], 1000)
        self.assertEqual(self.recall(self.repo)["value"], 1000)
        self.assertEqual(len(list((self.memory / "bindings").iterdir())), 1)
        self.assertFalse((self.repo / ".exo").exists())

    def test_A11_A17_A24_rounds_scopes_minimal_markdown(self):
        default = self.checkout / "knowledge/local"
        default.mkdir(parents=True)
        sentinel = default / "private.md"
        sentinel.write_bytes(b"SYNTHETIC_PRIVATE")
        original = digest(sentinel)
        log = self.instrument()
        self.bind(self.a)
        self.bind(self.b)
        pref = self.learn(self.a)
        entry = self.learn(self.a, NOTE, "使用双栈实现队列", LESSON)
        read = self.recall(self.a / "chapter", NOTE)
        self.assertEqual(read["record"], entry["record"])
        self.assertFalse(read["verified"])
        self.assertEqual(read["record"]["source"], LESSON)
        self.assertIsNone(self.recall(self.b, NOTE)["record"])
        self.assertIsNone(self.recall(self.a, "从未记录")["record"])
        self.assertEqual(self.recall(self.a)["value"], 1200)
        self.assertEqual(self.recall(self.b)["value"], 1000)
        content = b"".join(p.read_bytes() for p in self.memory.rglob("*.md")).decode()
        self.assertIn(NOTE, content)
        for private in (str(self.checkout), str(self.a), "SYNTHETIC_PRIVATE", "EXOCORTEX", ".epub"):
            self.assertNotIn(private, content)
        self.assertEqual(len(list(self.memory.rglob("*.md"))), 2)
        self.assertEqual(set(entry["record"]), {"id", "type", "scope", "project_id", "topic",
                                               "value", "source", "time", "status", "replaces"})
        first, folder, env = self.snapshot(), self.memory, self.env
        for keys in (["EXOCORTEX_MEMORY_DIR"], ["EXOCORTEX_TEST_MODE"],
                     ["EXOCORTEX_MEMORY_DIR", "EXOCORTEX_TEST_MODE"]):
            result = self.recall(self.a, env={k: v for k, v in env.items() if k not in keys}, code=1)
            self.assertIn("memory", result["reason"])
        self.fresh("two")
        self.instrument()
        self.assertEqual(self.recall(self.a)["value"], 1000)
        self.assertIsNone(self.recall(self.a, NOTE)["record"])
        self.assertEqual(list(self.memory.iterdir()), [])
        self.bind(self.a)
        second = self.learn(self.a, WIDTH, 1100, "T2")
        self.assertNotEqual(second["project_id"], pref["project_id"])
        self.assertEqual(self.recall(self.a)["value"], 1100)
        self.assertEqual(self.recall(self.a, env=env)["record"], pref["record"])
        self.memory = folder
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(digest(sentinel), original)
        self.assertNotIn(sentinel, self.opened(log))
        self.assertTrue(self.opened(log))

    def test_A23_A24_no_access_from_another_project_or_wrong_directory(self):
        identifier = self.bind(self.a)["project_id"]
        self.learn(self.a)
        self.learn(self.a, NOTE, "双栈", LESSON)
        self.bind(self.b)
        log = self.instrument()
        self.assertEqual(self.recall(self.b)["value"], 1000)
        self.assertIsNone(self.recall(self.b, NOTE)["record"])
        self.assertFalse(any(identifier in path.parts for path in self.opened(log)))
        self.assertFalse(any(path.exists() for path in self.opened(log)))
        log.write_text("", encoding="utf-8")
        other = self.folder / "empty"
        other.mkdir()
        for replacement in (str(other), "relative"):
            override = dict(self.env, EXOCORTEX_MEMORY_DIR=replacement)
            self.learn(self.a, env=override, code=1)
            self.recall(self.a, NOTE, env=override, code=1)
        self.assertFalse(self.opened(log))
        self.recall(self.a, NOTE)
        self.assertEqual(len(self.opened(log)), 1)

    def test_A23_canonical_alias_and_replaced_root(self):
        saved = self.learn(self.a, NOTE, "双栈", LESSON, "--root", ".")
        alias = self.folder / "elsewhere"
        junction(self.a, alias)
        for path in [alias, self.a / "chapter"]:
            self.assertEqual(self.recall(path, NOTE)["record"], saved["record"])
        if os.name == "nt":
            self.assertEqual(self.recall(Path(str(self.a).swapcase()), NOTE)["record"], saved["record"])
            self.assertEqual(self.learn(self.a, WIDTH, 1200, "T1", "--root", str(self.a).swapcase()+"\\")
                             ["project_id"], saved["project_id"])
        self.a.rename(self.a.parent / "retired")
        self.a.mkdir()
        self.recall(self.a, NOTE, code=1)
        self.learn(self.a, code=1)
        other = self.bind(self.a)
        self.assertNotEqual(other["project_id"], saved["project_id"])
        self.assertIsNone(self.recall(self.a, NOTE)["record"])
        self.assertEqual(len(list(self.memory.rglob("*/history.md"))), 2 if os.name == "nt" else 1)

    def test_A23_non_git_ancestor_and_nested_worktree(self):
        plain = self.folder / "ordinary"
        plain.mkdir()
        self.learn(plain, code=1)
        self.learn(plain, WIDTH, 1200, "T1", "--root", self.b, code=1)
        self.assertEqual(self.snapshot(), {})
        self.bind(plain)
        self.learn(plain)
        self.assertEqual(self.recall(plain)["value"], 1200)
        self.bind(self.repo)
        self.learn(self.repo, WIDTH, 1300, "base")
        self.assertEqual(self.recall(self.a)["value"], 1300)
        (self.a / ".git").write_text("gitdir: synthetic")
        self.assertEqual(self.recall(self.a / "chapter")["value"], 1000)
        self.learn(self.a / "chapter", code=1)
        self.bind(self.a)
        self.learn(self.a)
        self.assertEqual(self.recall(self.a / "chapter")["value"], 1200)
        self.assertEqual(self.recall(self.b)["value"], 1300)
        self.assertEqual(self.recall(self.a, WIDTH, "--root", self.repo)["value"], 1300)

    def test_A23_forbidden_roots_and_mutating_arguments(self):
        for path in (Path(self.folder.anchor), Path.home(), self.folder.parent):
            self.query(path, "exo-learn", "--action", "bind", "--scope", "project", "--root", ".", code=1)
        self.query(self.a, "exo-recall", "--topic", NOTE, "--value", "unexpected", code=1)
        self.learn(self.a, NOTE, "a\nb", LESSON, "--root", ".", code=1)
        self.learn(self.a, WIDTH, -4, "T1", "--root", ".", code=1)
        self.learn(self.a, NOTE, "api_key=synthetic", LESSON, "--root", ".", code=1)
        self.assertEqual(self.snapshot(), {})

    def test_A11_unconfirmed_after_commit_never_claim_saved(self):
        self.bind(self.a)
        # Only the isolated copy's worker is instrumented. Interrupt the post-write reread.
        patcher = self.caller.parent / "inject.py"
        patcher.write_text("""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import run_tool
def watch(event, args):
    if event == "os.rename" and str(args[1]).endswith("history.md"):
        def fail(event, args):
            if event == "open" and str(args[0]).endswith("history.md"):
                raise PermissionError("synthetic")
        sys.addaudithook(fail)
sys.addaudithook(watch)
run_tool.main()
""", encoding="utf-8")
        self.caller = patcher
        msg = self.learn(self.a, code=1)
        self.assertIn("未确认", msg["reason"])
        self.assertEqual(len(list(self.memory.rglob("history.md"))), 1)
