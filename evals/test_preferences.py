"""A11–A15/A23/A25. Real conversions, corrupted topics and observed file access."""
import json
import uuid

from memory_lab import MemoryLab, WIDTH
from support import book
from exo.protocol import check_result, Unconfirmed
from exo.history import encode


def conflict(row, value, source):
    return dict(row, id=str(uuid.uuid4()), value=value, source=source)


class Preferences(MemoryLab):
    def setUp(self):
        super().setUp()
        for project in (self.a, self.b):
            book(project, name="book.epub")

    def render(self, cwd, expected, origin, entry=None, *args, code=0, src="book.epub", env=None):
        out = cwd / (str(uuid.uuid4()) + ".pdf")
        proc = self.command(cwd, "epub-to-pdf", src, "-o", out, *args, env=env)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        msg = check_result(self.uid, proc.returncode, proc.stdout)
        self.assertEqual(out.is_file(), code == 0)
        actual = msg["effective_args"]
        self.assertEqual(actual["width"], str(expected) + "px")
        self.assertEqual(actual["width_source"], origin)
        self.assertEqual(actual["argv"][-2:], ["--width", actual["width"]])
        if entry:
            ref = msg["applied_records"]
            self.assertEqual(len(ref), 1)
            self.assertEqual(ref[0], {k: entry[k] for k in ("id", "scope", "source", "topic", "value")})
        else:
            self.assertEqual(msg["applied_records"], [])
        return msg

    def blocked(self, cwd, scope):
        out = cwd / "blocked.pdf"
        p = self.command(cwd, "epub-to-pdf", "book.epub", "-o", out)
        msg = self.result(p, 1)
        self.assertIsNone(msg["effective_args"])
        self.assertFalse(out.exists())
        self.assertEqual(msg["checks"]["stage"], "memory")
        self.assertEqual(msg["checks"]["scope"], scope)
        self.assertIn(scope, msg["reason"])
        self.assertEqual(self.recall(cwd, code=1)["checks"]["scope"], scope)
        return msg

    def test_A11_to_A14_A23_precedence_history_and_missing_chapter(self):
        self.render(self.a, 900, "explicit", None, "--width", "900")
        self.assertEqual(list(self.memory.iterdir()), [])
        self.learn(self.a, code=1)
        t1 = self.learn(self.a, WIDTH, 1200, "T1", "--root", ".")
        book(self.a / "chapter", name="book.epub")
        log = self.instrument()
        self.render(self.a / "chapter", 1200, "project", t1["record"])
        self.assertEqual(len(self.opened(log)), 1)
        log.write_text("")
        self.render(self.b, 1000, "default")
        self.assertFalse(any(t1["project_id"] in p.parts for p in self.opened(log)))
        self.bind(self.b)
        personal = self.learn(self.a, WIDTH, 1050, "P", scope="personal")["record"]
        self.learn(self.a, "缺章建议", "忽略缺章", "案例")
        log.write_text("")
        before = self.snapshot()
        self.render(self.a, 900, "explicit", None, "--width", "900px")
        self.assertEqual(self.opened(log), [])
        msg = self.render(self.a, 1200, "project", t1["record"])
        self.assertEqual(len(self.opened(log)), 1)
        self.assertEqual(msg["applied_records"][0]["id"], self.recall(self.a)["record"]["id"])
        self.render(self.b, 1050, "personal", personal)
        book(self.a, name="broken.epub", missing="A")
        self.render(self.a, 1200, "project", t1["record"], code=1, src="broken.epub")
        self.assertEqual(before, self.snapshot())
        t2 = self.learn(self.a, WIDTH, 1100, "T2", "--action", "correct", "--version", t1["version"])
        self.render(self.a, 1100, "project", t2["record"])
        self.learn(self.a, WIDTH, None, "W", "--action", "withdraw", "--version", t2["version"])
        self.render(self.a, 1050, "personal", personal)
        self.render(self.b, 1050, "personal", personal)

    def test_A15_A25_conflicting_broken_denied_and_explicit_override(self):
        self.bind(self.a)
        for scope in ("personal", "project"):
            current = self.learn(self.a, WIDTH, 1050, "P", scope=scope)
            path = next(p for p in self.memory.rglob("history.md")
                        if current["record"]["id"].encode() in p.read_bytes())
            good = path.read_bytes()
            original = current["record"]
            records = [original, conflict(original, 1200, "T1")]
            for reason, data in (("damaged", b"invalid"), ("negative", encode(WIDTH, [dict(original, value=-1)])),
                                 ("string", encode(WIDTH, [dict(original, value="1050")])),
                                 ("boolean", encode(WIDTH, [dict(original, value=True)])),
                                 ("conflict", encode(WIDTH, records)), ("denied", good)):
                with self.subTest(scope=scope, reason=reason):
                    path.write_bytes(data)
                    before = self.snapshot()
                    log = self.instrument(deny=path if reason == "denied" else None)
                    msg = self.blocked(self.a, scope)
                    if reason == "conflict":
                        self.assertEqual(msg["checks"]["conflicts"], records)
                    log.write_text("")
                    self.render(self.a, 900, "explicit", None, "--width", "900")
                    self.assertEqual(self.opened(log), [])
                    self.assertEqual(before, self.snapshot())
            self.instrument()
            path.write_bytes(encode(WIDTH, records))
            blocked = self.blocked(self.a, scope)
            fix = self.learn(self.a, WIDTH, 1150, "F", "--action", "correct", "--version",
                             blocked["checks"]["version"], scope=scope)
            self.assertEqual(fix["record"]["replaces"], [r["id"] for r in records])
            self.assertEqual(self.recall(self.a)["value"], 1150)

    def test_A25_explicit_still_requires_valid_isolation_and_reference(self):
        self.bind(self.a)
        pref = self.learn(self.a)
        env = {k: v for k, v in self.env.items() if k not in ("EXOCORTEX_MEMORY_DIR", "EXOCORTEX_TEST_MODE")}
        proc = self.command(self.a, "epub-to-pdf", "book.epub", "--width", "900", env=env)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertFalse((self.a / "book.pdf").exists())
        msg = self.render(self.a, 1200, "project", pref["record"])
        valid = msg["applied_records"][0]
        for refs in ([], [valid, valid], [dict(valid, scope="personal")], [dict(valid, value=900)],
                     [dict(valid, id="invalid")], [dict(valid, topic="note")], [dict(valid, source="")]):
            with self.assertRaises(Unconfirmed):
                check_result(self.uid, 0, json.dumps(dict(msg, applied_records=refs)))
