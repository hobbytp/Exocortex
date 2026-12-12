"""Verify installed skills with their own ids and working directory."""
import json
import uuid

from memory_lab import MemoryLab, NOTE, LESSON
from support import EPUB_PY, run
from test_publish import installer, location
from exo.protocol import Unconfirmed, check_result


class MemoryLaunch(MemoryLab):
    def launch(self, name, *args, code=0):
        uid = str(uuid.uuid4())
        entry = self.host / name / "launch.py"
        proc = run([EPUB_PY, "-IB", "-X", "utf8", entry, "--run-id", uid, *args], self.a, env=self.env)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        msg = check_result(uid, code, proc.stdout, tool=name)
        self.assertEqual(msg["skill_source"], str(entry.parent))
        self.assertIsNone(msg["output"])
        return msg

    def test_A11_A17_installed_round_trip(self):
        self.host = self.folder / "profile/.codex/skills"
        cfg = dict(project=str(self.checkout), home=str(self.folder / "profile"),
                   locations=[location("codex", self.host, "exo-learn", "exo-recall")])
        plan = installer.preview(self.checkout, cfg, self.state)
        self.assertFalse(plan["blocked"])
        installer.publish(self.checkout, cfg, self.state, plan["approval"])
        for f in self.host.rglob("*"):
            if f.is_file():
                self.assertNotIn(str(self.memory).encode(), f.read_bytes())
        flags = ["--scope", "project", "--topic", NOTE, "--value", "双栈", "--source", LESSON]
        needs = self.launch("exo-learn", *flags, code=1)
        self.assertEqual(len(needs["checks"]["choices"]), 2)
        saved = self.launch("exo-learn", *flags, "--root", ".")
        self.assertTrue(saved["checks"]["reread"])
        query = self.launch("exo-recall", "--topic", NOTE)
        self.assertEqual(query["result"]["record"], saved["result"]["record"])
        with self.assertRaises(Unconfirmed):
            check_result(query["run_id"], 0, json.dumps(query), tool="epub-to-pdf")
        for field in ("reread", "result"):
            bad = json.loads(json.dumps(saved))
            if field == "reread":
                bad["checks"]["reread"] = False
            else:
                bad.pop("result")
            with self.assertRaises(Unconfirmed):
                check_result(saved["run_id"], 0, json.dumps(bad), tool="exo-learn")
