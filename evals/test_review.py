"""A16: read-only review and suggestions through installed packages."""
import uuid

from memory_lab import MemoryLab
from support import EPUB_PY, run
from test_publish import installer, location
from exo.protocol import check_result
from exo.release import SKILLS, digest_files, tree


class Review(MemoryLab):
    def test_A16_selected_case_only_and_no_edits(self):
        topic = "缺章案例"
        a = self.bind(self.a)
        self.bind(self.b)
        record = self.learn(self.a, topic, "合成书的第二个阅读项 A 缺失", "S16")["record"]
        self.learn(self.a, "另一个主题", "不应读取", "T")
        self.learn(self.b, "同名项目", "不同项目", "U")
        host = self.folder / "profile/.codex/skills"
        cfg = dict(project=str(self.checkout), home=str(self.folder / "profile"),
                   locations=[location("codex", host, *SKILLS)])
        plan = installer.preview(self.checkout, cfg, self.state)
        installer.publish(self.checkout, cfg, self.state, plan["approval"])

        def identities():
            return [digest_files(tree(p)) for p in (self.memory, self.state, self.checkout / "skills", host)]

        before = identities()
        for tool in ("exo-review", "exo-improve"):
            uid = str(uuid.uuid4())
            proc = run([EPUB_PY, "-IB", "-X", "utf8", host / tool / "launch.py",
                        "--topic", topic, "--scope", "project", "--run-id", uid], self.a, env=self.env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = check_result(uid, proc.returncode, proc.stdout, tool=tool)["result"]
            self.assertEqual(report["record"], record)
            self.assertTrue(report["read_only"])
            self.assertIn("阅读", " ".join(report["current_checks"]))
            self.assertTrue(report["unverified"])
            if tool == "exo-improve":
                proposal = report["candidate"]
                self.assertIn("缺", proposal["reproduce"])
                self.assertIn("失败", proposal["pass_if"])
                self.assertTrue(proposal["change"])
                self.assertFalse(proposal["published"])
            self.assertEqual(before, identities())
            self.query(self.a, tool, "--topic", topic, "--action", "withdraw", code=1)
            self.query(self.a, tool, "--topic", topic, "--value", "rewrite", code=1)
            self.assertEqual(before, identities())
        log = self.instrument()
        self.assertIsNone(self.query(self.b, "exo-review", "--topic", topic)["record"])
        self.query(self.b, "exo-improve", "--topic", topic, code=1)
        self.assertFalse(any(a["project_id"] in p.parts for p in self.opened(log)))
        self.assertEqual(identities(), before)

    def test_A16_do_not_infer_an_unrelated_candidate(self):
        self.bind(self.a)
        rec = self.learn(self.a, "队列", "双栈", "S17")
        self.query(self.a, "exo-improve", "--topic", "队列", code=1)
        report = self.query(self.a, "exo-review", "--topic", "队列")
        self.assertEqual(report["record"], rec["record"])
        self.assertNotIn("阅读位置", " ".join(report["current_checks"]))
        self.assertNotIn("candidate", report)
