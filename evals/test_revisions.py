"""A14/A15/A25. Two actual writers see one revision before either may commit."""
import json
import os
import subprocess
import time
import uuid

from memory_lab import MemoryLab, WIDTH
from support import EPUB_PY


class Revisions(MemoryLab):
    def test_A14_correction_withdrawal_no_revival(self):
        self.bind(self.a)
        self.bind(self.b)
        personal = self.learn(self.a, WIDTH, 1050, "P", scope="personal")
        one = self.learn(self.a)
        self.learn(self.a, WIDTH, 1100, "T2", "--action", "correct", code=1)
        self.learn(self.a, WIDTH, 1100, "T2", code=1)
        self.assertEqual(self.recall(self.a)["record"], one["record"])
        two = self.learn(self.a, WIDTH, 1100, "T2", "--action", "correct", "--version", one["version"])
        self.assertEqual(two["record"]["replaces"], [one["record"]["id"]])
        self.assertEqual(self.recall(self.a)["value"], 1100)
        self.assertEqual(self.recall(self.b)["record"], personal["record"])
        withdrawn = self.learn(self.a, WIDTH, None, "W", "--action", "withdraw", "--version", two["version"])
        self.assertEqual(withdrawn["change"]["replaces"], [two["record"]["id"]])
        for path in (self.a, self.b):
            self.assertEqual(self.recall(path)["record"], personal["record"])
        history = self.recall(self.a, WIDTH, "--scope", "project", "--history")
        self.assertIsNone(history["record"])
        self.assertEqual([(r["status"], r["source"]) for r in history["history"]],
                         [("superseded", "T1"), ("withdrawn", "T2"), ("withdrawal", "W")])

    def test_A15_A25_reverse_commit_order(self):
        wrapper = self.caller.parent / "synchronize.py"
        wrapper.write_text("""
import os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__))
import run_tool
from exo import history
original = history.read
def barrier(*args, **kwargs):
    first = original(*args, **kwargs)
    history.read = original
    Path(os.environ['READ_RECEIPT']).write_text(first.version)
    if sys.stdin.readline().strip() != 'commit':
        raise SystemExit(2)
    return first
history.read = barrier
run_tool.main()
""", encoding="utf-8")
        for winner, loser in [("T2", "T3"), ("T3", "T2")]:
            self.fresh("winner-" + winner)
            self.bind(self.a)
            old = self.learn(self.a)
            clients = {}
            values = {"T2": 1100, "T3": 1300}
            try:
                files = {}
                for name, value in values.items():
                    files[name] = self.folder / f"{winner}-{name}"
                    env = dict(os.environ, **self.env, READ_RECEIPT=str(files[name]))
                    env.pop("EXOCORTEX_SKILL_SOURCE", None)
                    args = [EPUB_PY, "-IB", "-X", "utf8", wrapper, "exo-learn", "--run-id", str(uuid.uuid4()),
                            "--topic", WIDTH, "--scope", "project", "--value", str(value), "--source", name,
                            "--action", "correct", "--version", old["version"]]
                    clients[name] = subprocess.Popen(args, cwd=self.a, stdin=subprocess.PIPE, env=env,
                                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                end = time.monotonic() + 20
                while not all(path.is_file() and path.stat().st_size for path in files.values()):
                    self.assertLess(time.monotonic(), end)
                    self.assertTrue(all(proc.poll() is None for proc in clients.values()))
                    time.sleep(0.025)
                for path in files.values():
                    self.assertEqual(path.read_text(), old["version"])
                good, _ = clients[winner].communicate(b"commit\n", timeout=20)
                self.assertEqual(clients[winner].returncode, 0, good)
                before = self.snapshot()
                bad, _ = clients[loser].communicate(b"commit\n", timeout=20)
                self.assertEqual(clients[loser].returncode, 1, bad)
                checks = json.loads(bad)["checks"]
                self.assertEqual(checks["committed"][0]["value"], values[winner])
                self.assertEqual(checks["proposed"]["value"], values[loser])
                self.assertEqual(before, self.snapshot())
                rows = self.recall(self.a, WIDTH, "--scope", "project", "--history")["history"]
                self.assertEqual([(r["source"], r["status"]) for r in rows],
                                 [("T1", "superseded"), (winner, "active")])
            finally:
                for proc in clients.values():
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
