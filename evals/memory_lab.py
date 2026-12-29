"""Shared fixtures for real P1 subprocesses, never the user's checkout or state."""
import hashlib
import json
from pathlib import Path
import uuid

from support import Case, EPUB_PY, TOOLS, run
from isolation import test_environment
from test_files import junction
from test_packages import sandbox_source

WIDTH = "epub-to-pdf.width_px"
NOTE = "队列示例"
LESSON = "合成讲义第 3 节"


class MemoryLab(Case):
    def setUp(self):
        super().setUp()
        self.checkout = self.folder / "工具"
        sandbox_source(self.checkout)
        self.caller = self.checkout / "tools/run_tool.py"
        junction(TOOLS / "epub_to_pdf/.venv", self.caller.parent / "epub_to_pdf/.venv")
        self.repo = self.folder / "repo"
        self.a, self.b = (self.repo / s / "reading" for s in ("A", "B"))
        for p in (self.repo / ".git", self.a / "chapter", self.b):
            p.mkdir(parents=True)
        self.fresh("one")

    def fresh(self, stamp):
        self.state = self.folder / ("state-" + stamp)
        self.memory = self.folder / ("memory-" + stamp)
        self.memory.mkdir()
        self.env = test_environment(self.checkout, self.state, self.memory)
        self.env.update(TMP=str(self.folder.parent), TEMP=str(self.folder.parent),
                        TMPDIR=str(self.folder.parent))

    def command(self, cwd, tool, *args, env=None, input_bytes=None):
        self.uid = str(uuid.uuid4())
        return run([EPUB_PY, "-IB", "-X", "utf8", self.caller, tool, "--run-id", self.uid, *args],
                   cwd, env=env or self.env, input_bytes=input_bytes)

    def query(self, cwd, tool, *args, code=0, env=None, input_bytes=None):
        proc = self.command(cwd, tool, *args, env=env, input_bytes=input_bytes)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        msg = json.loads(proc.stdout)
        self.assertEqual(msg["run_id"], self.uid)
        self.assertEqual(msg["exit_code"], code)
        self.assertIsNone(msg["output"])
        if code:
            self.assertEqual(msg["status"], "failed")
            self.assertTrue(msg["reason"])
            return msg
        self.assertEqual(msg["status"], "ok")
        self.assertEqual(msg["effective_args"]["tool"], tool)
        return msg["result"]

    def learn(self, cwd, topic=WIDTH, value=1200, source="T1", *args, scope="project", **kw):
        opts = ["--value", str(value)] if value is not None else []
        return self.query(cwd, "exo-learn", "--topic", topic, "--scope", scope,
                          "--source", source, *opts, *args, **kw)

    def recall(self, cwd, topic=WIDTH, *args, **kw):
        return self.query(cwd, "exo-recall", "--topic", topic, *args, **kw)

    def learn_text(self, cwd, topic, text, source, *args, **kw):
        digest = hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()
        return self.learn(cwd, topic, None, source, "--value-stdin", "--value-sha256", digest,
                          *args, input_bytes=text.encode(), **kw)

    def bind(self, cwd):
        return self.query(cwd, "exo-learn", "--scope", "project", "--root", ".", "--action", "bind")

    def snapshot(self):
        return {str(p.relative_to(self.memory)): p.read_bytes() for p in self.memory.rglob("*") if p.is_file()}

    def instrument(self, *, deny=None):
        """Report real opens in a disposable worker, including a wrong-directory sentinel."""
        log = self.folder / "access.jsonl"
        self.env.update(EXO_ACCESS_LOG=str(log), EXO_DENY_READ=str(deny or ""))
        wrapper = self.caller.parent / "audit_worker.py"
        wrapper.write_text('''
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__))
import run_tool
def record(event, args):
    if event == "open" and isinstance(args[0], str):
        path = Path(args[0])
        if path.name in ("history.md", "private.md"):
            with open(os.environ["EXO_ACCESS_LOG"], "a", encoding="utf-8") as log:
                print(json.dumps(str(path)), file=log)
            if str(path) == os.environ["EXO_DENY_READ"]:
                raise PermissionError("simulated denied read")
sys.addaudithook(record)
run_tool.main()
''', encoding="utf-8")
        self.caller = wrapper
        return log

    def opened(self, log):
        if not log.is_file():
            return []
        return [Path(json.loads(line)) for line in log.read_text(encoding="utf-8").splitlines()]
