"""First-use, identity, provenance and independent memory directories (A11/A17/A23/A24)."""
import json
import os
from pathlib import Path
import uuid

from memory_lab import MemoryLab, WIDTH, NOTE, LESSON
from support import digest
from test_files import junction
from exo.history import encode


class FirstUse(MemoryLab):
    def test_D1_D2_keep_original_project_and_active_note(self):
        project = self.bind(self.a)["project_id"]
        original = self.learn(self.a, NOTE, "A-only")
        self.bind(self.b)
        self.learn(self.b, NOTE, "B-only")
        args = ["--scope", "project", "--project-id", project]
        selected = ["--topic", NOTE, "--record-id", original["record"]["id"]]
        log = self.instrument()
        for mode in (["--search", "only"], ["--list-topics", "--page", "2"], selected):
            bad = self.query(self.b, "exo-recall", *args, *mode, code=1)
            self.assertNotIn("B-only", json.dumps(bad))
        self.assertEqual(self.opened(log), [])
        found = self.query(self.a / "chapter", "exo-recall", *args, "--search", "only")
        self.assertEqual(found["items"][0]["id"], selected[-1])
        self.assertEqual(self.query(self.a, "exo-recall", *args, *selected)["value"], "A-only")
        updated = self.learn(self.a, NOTE, "secret-new", "T2", "--action", "correct", "--version", original["version"])
        stale = self.query(self.a, "exo-recall", *args, *selected, code=1)
        self.assertNotIn("secret-new", json.dumps(stale))
        self.assertEqual(self.recall(self.a, NOTE, "--scope", "project")["value"], "secret-new")
        self.learn(self.a, NOTE, None, "T3", "--action", "withdraw", "--version", updated["version"])
        self.query(self.a, "exo-recall", *args, "--topic", NOTE, "--record-id", updated["record"]["id"], code=1)

    def test_D2_mixed_selectors_are_not_an_escape(self):
        base = ["--scope", "project", "--project-id", self.bind(self.a)["project_id"]]
        note = self.learn(self.a, NOTE, "private")
        record = ["--record-id", note["record"]["id"]]
        log = self.instrument()
        for flags in ([*base, "--topic", NOTE], [*base, "--topic", NOTE, *record, "--history"],
                      [*base, "--topic", WIDTH, *record], ["--scope", "project", "--topic", NOTE, *record],
                      ["--scope", "personal", *base[2:], "--topic", NOTE, *record],
                      [*base, "--search", NOTE, *record], [*base, "--list-topics", *record]):
            self.query(self.a, "exo-recall", *flags, code=1)
        self.assertEqual(self.opened(log), [])

    def test_K3_one_bound_scope_only(self):
        self.bind(self.repo)
        self.learn(self.repo, NOTE, "父项目")
        self.learn(self.a, NOTE, "个人", scope="personal")
        self.bind(self.b)
        self.learn(self.b, NOTE, "兄弟项目")
        project = self.bind(self.a)["project_id"]
        log = self.instrument()
        for selector in (("--list-topics",), ("--search", "队列")):
            result = self.query(self.a / "chapter", "exo-recall", "--scope", "project", *selector)
            self.assertEqual((result["project_id"], result["total"], result["items"]), (project, 0, []))
            self.query(self.a, "exo-recall", "--scope", "project", "--root", self.repo, *selector, code=1)
        self.assertIsNone(self.recall(self.a, NOTE, "--scope", "project")["record"])
        self.assertTrue(all(project in p.parts for p in self.opened(log)))
        self.assertEqual(self.recall(self.a, NOTE)["value"], "个人")
        personal = self.query(self.a, "exo-recall", "--scope", "personal", "--search", "个人")
        self.assertEqual(personal["items"][0]["topic"], NOTE)
        self.a.rename(self.a.parent / "previous")
        self.a.mkdir()
        self.query(self.a, "exo-recall", "--scope", "project", "--list-topics", code=1)

    def test_K3_invalid_selectors_never_bind(self):
        for args in (["--search", "x"], ["--list-topics"], ["--scope", "visible", "--search", "x"],
                     ["--scope", "project", "--root", ".", "--list-topics"]):
            self.query(self.a, "exo-recall", *args, code=1)
        for args in ([], ["--search", " "], ["--search", "x", "--history"],
                     ["--list-topics", "--history"], ["--topic", NOTE, "--page", "1"],
                     ["--search", "x", "--list-topics"], ["--list-topics", "--topic", NOTE],
                     ["--search", "x", "--topic", NOTE], ["--list-topics", "--page=2", "--page=1"],
                     *(["--search", "x", "--page", p] for p in ("0", "-2", "1.0", "x"))):
            with self.subTest(args=args):
                self.query(self.a, "exo-recall", "--scope", "personal", *args, code=1)
        self.assertEqual(list(self.memory.iterdir()), [])

    def test_K4_current_notes_literal_fold_pagination(self):
        self.bind(self.a)
        self.learn(self.a)
        first = self.learn(self.a, NOTE, "废弃结论")
        self.learn(self.a, NOTE, "按 RequestID 查 [a.*] 和 Straße", "出处独有",
                   "--action", "correct", "--version", first["version"])
        gone = self.learn(self.a, "已撤回", "撤回前正文")
        self.learn(self.a, "已撤回", None, "W1", "--action", "withdraw", "--version", gone["version"])
        for i in reversed(range(11)):
            self.learn(self.a, f"Topic {i:02}", "RequestID")
        before = self.snapshot()

        def lookup(*args):
            return self.query(self.a, "exo-recall", "--scope", "project", *args)

        one = lookup("--search", "requestid")
        two = lookup("--search", "REQUESTID", "--page", "2")
        three = lookup("--list-topics", "--page=3")
        self.assertEqual(one, lookup("--list-topics"))
        self.assertEqual([(r["page"], r["total"], len(r["items"])) for r in (one, two, three)],
                         [(1, 12, 10), (2, 12, 2), (3, 12, 0)])
        items = one["items"] + two["items"]
        self.assertEqual([item["topic"] for item in items], [f"Topic {i:02}" for i in range(11)] + [NOTE])
        self.assertTrue(all(set(item) == {"topic", "id", "source", "time"} for item in items))
        for word in ("[a.*]", "STRASSE", "队列"):
            self.assertEqual(lookup("--search", word)["items"], items[-1:])
        for word in ("废弃结论", "已撤回", "撤回前正文", "出处独有", "1200", WIDTH, "^Topic"):
            self.assertEqual(lookup("--search", word)["total"], 0)
        self.assertEqual(self.snapshot(), before)

    def test_K4_corrupt_conflicting_or_redirected_topics_fail_closed(self):
        self.bind(self.a)
        self.learn(self.a, "正常命中", "私有正文")
        entry = self.learn(self.a, NOTE, "未披露")
        path = next(p for p in self.memory.rglob("history.md") if NOTE in p.read_text(encoding="utf-8"))
        saved = path.read_bytes()
        row = entry["record"]

        def rejected():
            response = self.query(self.a, "exo-recall", "--scope", "project", "--list-topics", code=1)
            for raw in ("私有正文", "正常命中", "未披露", "冲突正文", "items", NOTE):
                self.assertNotIn(raw, json.dumps(response, ensure_ascii=False))

        for damaged in (b"broken", encode("其他", [dict(row, topic="其他")]),
                        encode(NOTE, [dict(row, project_id=str(uuid.uuid4()))]),
                        encode(NOTE, [row, dict(row, id=str(uuid.uuid4()), value="冲突正文")])):
            path.write_bytes(damaged)
            rejected()
            self.assertEqual(path.read_bytes(), damaged)
        path.write_bytes(saved)
        self.instrument(deny=path)
        rejected()
        self.env["EXO_DENY_READ"] = ""
        outside = self.folder / "outside"
        path.parent.rename(outside)
        junction(outside, path.parent)
        rejected()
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
