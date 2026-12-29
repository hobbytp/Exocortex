"""Project feedback in disposable stores. No user transcripts or installations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
import threading
import uuid
from unittest.mock import patch

from support import Case
from isolation import test_environment
from test_files import junction
from exo import feedback
from exo.history import WIDTH, find_notes, save
from exo.scope import Scope, Store


def uid():
    return str(uuid.uuid4())


class Feedback(Case):
    def test_K8_long_note_feedback_does_not_copy_content(self):
        saved = save(self.scope, "长文", "save", "SENTINEL\n" * 4000, "S", None)
        event = uid()
        feedback.write(self.scope, event, kind="study", outcome="helped", topic="长文",
                       record_id=saved["record"]["id"], version=saved["version"])
        raw = (self.directory / (event + ".json")).read_text(encoding="utf-8")
        self.assertNotIn("SENTINEL", raw)
        self.assertEqual(json.loads(raw)["record_id"], saved["record"]["id"])

    def setUp(self):
        super().setUp()
        self.memory = self.folder / "memory"
        self.root = self.folder / "A"
        home = self.folder / "tools"
        for path in (self.memory, self.root, home):
            path.mkdir()
        env = test_environment(home, self.folder / "state", self.memory)
        self.enterContext(patch.dict(os.environ, env))
        self.store = Store(home)
        self.scope = self.store.bind(self.root)
        self.directory = self.memory / "feedback" / self.scope.project_id

    def note(self, topic):
        item = save(self.scope, topic, "save", "私有材料", "讲义 7", None)
        return dict(topic=topic, record_id=item["record"]["id"], version=item["version"])

    def test_F1_two_notes_and_miss_are_separate_from_search(self):
        self.assertEqual(find_notes(self.scope, "不存在", 1)["total"], 0)
        a, b = self.note("回执"), self.note("混杂因素")
        before = find_notes(self.scope, None, 1)
        first, second = uid(), uid()
        feedback.write(self.scope, first, kind="work", outcome="helped", **a)
        feedback.write(self.scope, second, kind="work", outcome="misled", **b)
        self.assertEqual(len(list(self.directory.iterdir())), 2)
        miss = uid()
        feedback.write(self.scope, miss, kind="study", outcome="miss")
        for key, result, note in [(first, "helped", a), (second, "misled", b), (miss, "miss", None)]:
            raw = (self.directory / (key + ".json")).read_text(encoding="utf-8")
            stored = json.loads(raw)
            expected = dict(event_id=key, project_id=self.scope.project_id, date=feedback.today().isoformat(),
                            kind="work" if note else "study", outcome=result)
            if note:
                expected.update(topic_key=self.scope.directory(note["topic"]).name,
                                record_id=note["record_id"], version=note["version"])
            self.assertEqual(stored, expected)
        self.assertEqual(before, find_notes(self.scope, None, 1))

    def test_F1_invalid_target_or_changed_version(self):
        ref = self.note("回执")
        pref = save(self.scope, WIDTH, "save", 1100, "T", None)
        for invalid in (dict(ref, record_id=uid()), dict(ref, version="0" * 64), {},
                        dict(topic=WIDTH, version=pref["version"], record_id=pref["record"]["id"])):
            with self.assertRaises(ValueError):
                feedback.write(self.scope, uid(), kind="work", outcome="helped", **invalid)
        with self.assertRaises(ValueError):
            feedback.write(self.scope, uid(), kind="work", outcome="miss", **ref)
        path = self.scope.directory("回执") / "history.md"
        original = path.read_bytes()
        path.write_text(original.decode().replace("私有材料", "更换正文"), encoding="utf-8")
        with self.assertRaises(ValueError):
            feedback.write(self.scope, uid(), kind="work", outcome="helped", **ref)
        path.write_bytes(original)
        save(self.scope, "回执", "correct", "新版本", "T", ref["version"])
        with self.assertRaises(ValueError):
            feedback.write(self.scope, uid(), kind="work", outcome="misled", **ref)
        self.assertFalse(list(self.directory.glob("*.json")))

    def test_F2_idempotent_across_midnight_withdrawal_keeps_no_reference(self):
        ref = self.note("A")
        event = uid()
        args = dict(kind="study", outcome="neutral", **ref)
        yesterday = feedback.today() - timedelta(days=1)
        with patch.object(feedback, "today", return_value=yesterday):
            original = feedback.write(self.scope, event, **args)
        with patch.object(feedback.os, "replace", side_effect=AssertionError("unexpected rewrite")):
            self.assertEqual(feedback.write(self.scope, event, **args), original)
            with self.assertRaises(ValueError):
                feedback.write(self.scope, event, **dict(args, outcome="misled"))
        expected = dict(project_id=self.scope.project_id, event_id=event, withdrawn=True)
        self.assertEqual(feedback.withdraw(self.scope, event), expected)
        self.assertEqual(feedback.withdraw(self.scope, event), expected)
        with self.assertRaises(ValueError):
            feedback.write(self.scope, event, **args)
        with self.assertRaises(ValueError):
            feedback.withdraw(self.scope, uid())
        path, = self.directory.iterdir()
        self.assertEqual(json.loads(path.read_bytes()), expected)
        self.assertEqual(find_notes(self.scope, "A", 1)["total"], 1)

    def test_F2_two_writers_same_event(self):
        barrier = threading.Barrier(2)
        event = uid()

        def submit(kind):
            barrier.wait(timeout=20)
            try:
                return feedback.write(self.scope, event, kind=kind, outcome="miss")
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            committed, = filter(None, pool.map(submit, ("work", "study")))
        path, = self.directory.iterdir()
        self.assertEqual(json.loads(path.read_bytes()), committed)

    def test_F3_window_paging_and_original_choice(self):
        end = date(2026, 1, 3)
        with patch.object(feedback, "today", return_value=end):
            empty = feedback.summary(self.scope, 1)
            self.assertEqual((empty["total"], empty["items"]), (0, []))
            self.assertFalse(self.directory.exists())
            self.assertEqual(feedback.detail(self.scope, uid())["state"], "missing")
            for offset in (14, 13):
                with patch.object(feedback, "today", return_value=end - timedelta(days=offset)):
                    feedback.write(self.scope, uid(), kind="work", outcome="miss")
            ids = [str(uuid.UUID(int=i, version=4)) for i in range(11)]
            for event in reversed(ids[1:]):
                feedback.write(self.scope, event, kind="study", outcome="miss")
            ref = self.note("A")
            stale = str(uuid.UUID(int=12, version=4))
            feedback.write(self.scope, stale, kind="work", outcome="helped", **ref)
            save(self.scope, "A", "correct", "新版本", "T", ref["version"])
            first = feedback.summary(self.scope, 1)
            choice = first["items"][1]["event_id"]
            feedback.write(self.scope, ids[0], kind="study", outcome="miss")
            changed = feedback.summary(self.scope, 1)
            self.assertNotEqual(choice, changed["items"][1]["event_id"])
            feedback.withdraw(self.scope, choice)
            self.assertEqual(feedback.detail(self.scope, choice)["state"], "withdrawn")
            events = {p: p.read_bytes() for p in self.directory.iterdir()}
            with patch.object(Scope, "topics", side_effect=AssertionError("unexpected note")):
                self.assertEqual(feedback.detail(self.scope, stale)["version"], ref["version"])
                pages = [feedback.summary(self.scope, n) for n in (1, 2, 3)]
            self.assertEqual(events, {p: p.read_bytes() for p in self.directory.iterdir()})
            page = pages[0]
            self.assertEqual((page["from"], page["through"], page["timezone"]), ("2025-12-21", "2026-01-03", "UTC"))
            self.assertEqual([len(p["items"]) for p in pages], [10, 2, 0])
            self.assertEqual(page["total"], 12)
            self.assertEqual(page["counts"]["study"]["miss"], 10)
            self.assertEqual(page["counts"]["work"], dict(helped=1, neutral=0, misled=0, miss=1))
            self.assertEqual([i["event_id"] for p in pages for i in p["items"] if i["date"] == "2026-01-03"],
                             sorted(set(ids + [stale]) - {choice}))

    def test_F3_never_report_partial_counts(self):
        feedback.write(self.scope, uid(), kind="study", outcome="miss")
        event = uid()
        row = feedback.write(self.scope, event, kind="study", outcome="miss")
        path = self.directory / (event + ".json")
        for content in ("{", json.dumps(dict(row, project_id=uid())), json.dumps(dict(row, event_id=uid())),
                        json.dumps(dict(row, date="2026-02-30")), json.dumps(dict(row, date="9999-01-01")),
                        json.dumps(dict(row, withdrawn=True)), json.dumps(dict(row, topic="forbidden"))):
            path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                feedback.summary(self.scope, 1)
        path.unlink()
        linked = self.directory / (uid() + ".json")
        linked.hardlink_to(next(self.directory.iterdir()))
        with self.assertRaises(ValueError):
            feedback.summary(self.scope, 1)

    def test_F2_committed_but_reread_failed(self):
        event = uid()
        original = feedback._load

        def fail_after_commit(folder, project, key):
            if (folder / (key + ".json")).exists():
                raise OSError("interrupted")
            return original(folder, project, key)

        with patch.object(feedback, "_load", side_effect=fail_after_commit):
            with self.assertRaisesRegex(ValueError, "未确认"):
                feedback.write(self.scope, event, kind="work", outcome="miss")
        path, = self.directory.iterdir()
        self.assertEqual(json.loads(path.read_bytes())["event_id"], event)

    def test_F1_reject_other_scope_rebind_and_links(self):
        def write(scope):
            feedback.write(scope, uid(), kind="study", outcome="miss")
        for scope in (Scope(self.store), Scope(self.store, self.root, uid(), "shared")):
            with self.assertRaises(ValueError):
                write(scope)
        self.root.rename(self.folder / "previous")
        self.root.mkdir()
        new = self.store.bind(self.root)
        with self.assertRaises(ValueError):
            write(self.scope)
        outside = self.folder / "unrelated"
        outside.mkdir()
        junction(outside, self.memory / "feedback")
        with self.assertRaises(ValueError):
            write(new)
        self.assertFalse(list(outside.iterdir()))
