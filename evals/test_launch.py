"""A04/A09/A18/A21/A22. Actual installed launchers and both actual tool environments."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

from support import Case, EPUB_PY, PHOTO_PY, ROOT, TOOLS, book, run
from test_files import junction
from test_packages import sandbox_source
from test_publish import EPUB, PHOTO, installer, location
from exo.protocol import check_result
from exo.files import approval_for


class Launch(Case):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "工具 仓库"
        sandbox_source(self.root)
        self.home = self.folder / "synthetic"
        self.state = self.folder / "state"
        self.directory = self.home / ".codex/skills"
        self.config = dict(project=str(self.root), home=str(self.home),
                           locations=[location("codex", self.directory, EPUB, PHOTO)])
        from isolation import test_environment
        memory = self.folder / "memory"
        memory.mkdir()
        self.env = test_environment(self.root, self.state, memory)
        for tool in ("epub_to_pdf", "id_photo"):
            junction(TOOLS / tool / ".venv", self.root / "tools" / tool / ".venv")
        self.install()

    def install(self):
        token = installer.preview(self.root, self.config, self.state)["approval"]
        return installer.publish(self.root, self.config, self.state, token)

    def launch(self, tool, *args, cwd=None, env=None, with_id=True):
        flags = ["--run-id", self.uid] if with_id else []
        return run([EPUB_PY, "-IB", "-X", "utf8", self.directory/tool/"launch.py", *args, *flags],
                   cwd or self.folder, env={**self.env, **(env or {})})

    def test_A09_A22_external_directory(self):
        outside = os.environ.get("EXOCORTEX_EVAL_OUTSIDE")
        if not outside and os.name == "nt":
            outside = str(Path(os.environ["LOCALAPPDATA"]) / "Temp")
        with tempfile.TemporaryDirectory(prefix="外部 读书 ", dir=outside) as work:
            cwd = Path(work).resolve()
            self.assertFalse(cwd.is_relative_to(ROOT))
            (cwd / "资料").mkdir()
            (cwd / "成品").mkdir()
            src = book(cwd / "资料", name="算法 入门.epub")
            target = Path("成品/入门 读本.pdf")
            proc = self.launch(EPUB, src.relative_to(cwd), "-o", target, cwd=cwd)
            msg = self.result(proc, 0)
            self.assertEqual(Path(msg["output"]), cwd / target)
            self.assertEqual(msg["effective_args"]["width"], "1000px")
            self.assertTrue(Path(msg["effective_args"]["argv"][0]).samefile(EPUB_PY))
            self.assertEqual(Path(msg["skill_source"]), self.directory / EPUB)
            self.assertEqual(msg["source_digest"], msg["rendered_digest"])
            self.assertEqual(len(msg["tool_version"]), 64)
            check_result(self.uid, proc.returncode, proc.stdout)
            pic = cwd / "资料" / "一寸 照.png"
            fixture = run([PHOTO_PY, "-IB", "-c",
                           "from PIL import Image;import sys;Image.new('RGB',(295,413),'red').save(sys.argv[1])", pic], cwd)
            self.assertEqual(fixture.returncode, 0, fixture.stderr)
            self.uid = str(uuid.uuid4())
            p = self.launch(PHOTO, pic.relative_to(cwd), "-o", "成品/打印.png", "--copies", 18, cwd=cwd)
            photo = self.result(p, 3)
            self.assertTrue(Path(photo["effective_args"]["argv"][0]).samefile(PHOTO_PY))
            self.assertEqual(photo["checks"]["placed"], 10)
            self.assertEqual(Path(photo["output"]), cwd / "成品/打印.png")
            check_result(self.uid, 3, p.stdout)

    def test_A09_missing_root_dependency_or_environment(self):
        source = book(self.folder)
        trap = self.folder / "tools" / "run_tool.py"
        trap.parent.mkdir()
        trap.write_text("open('fallback', 'w').close()")
        for value in ("", str(self.folder / "no-tool-root"), "."):
            p = self.launch(EPUB, source.name, env={"EXOCORTEX_HOME": value})
            self.result(p, 1)
            self.assertFalse((self.folder / "fallback").exists())
        # Only replace the link in the synthetic checkout, never a real environment.
        env = self.root/"tools/epub_to_pdf/.venv"
        if os.name == "nt":
            env.rmdir()
        else:
            env.unlink()
        msg = self.result(self.launch(EPUB, source.name), 1)
        self.assertIn("environment", msg["reason"])
        self.assertFalse(source.with_suffix(".pdf").exists())
        # This fresh Python has no Playwright/PyMuPDF. It must not install or fall back.
        empty = run([EPUB_PY, "-IB", "-m", "venv", "--without-pip", env], self.folder)
        self.assertEqual(empty.returncode, 0, empty.stderr)
        result = self.result(self.launch(EPUB, source.name), 1)
        self.assertIn("No module named", result["reason"])
        self.assertEqual(result["checks"]["stage"], "environment")
        self.assertFalse(source.with_suffix(".pdf").exists())

    def test_A22_source_change_without_package_change(self):
        doc = self.root / "skills" / EPUB / "SKILL.md"
        doc.write_bytes(doc.read_bytes() + b"\nNew instructions\n")
        src = book(self.folder)
        failure = self.result(self.launch(EPUB, src.name), 1)
        self.assertIn("preview", failure["reason"])
        self.assertFalse(src.with_suffix(".pdf").exists())

    def test_A04_missing_id_and_duplicate_id(self):
        src = book(self.folder)
        for args, with_id in (([], False), (["--run-id", "wrong"], False),
                              (["--run-id", str(uuid.uuid4())], True)):
            p = self.launch(EPUB, src.name, *args, with_id=with_id)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIsNone(json.loads(p.stdout)["output"])
            self.assertFalse(src.with_suffix(".pdf").exists())

    def test_A18_confirmation_crosses_both_boundaries(self):
        src = book(self.folder)
        target = src.with_suffix(".pdf")
        target.write_bytes(b"old")
        token = approval_for(target, self.uid)
        target.write_bytes(b"new")
        res = self.launch(EPUB, src.name, "--overwrite", "--snapshot", token)
        self.result(res, 1)
        self.assertEqual(target.read_bytes(), b"new")

    def test_A22_compare_real_worker_command(self):
        # Observe CPython's actual Popen event only in this instrumented checkout.
        # Do not collect the process environment, the user's directory, or the prompt.
        runner = self.root / "tools/run_tool.py"
        trace = self.folder / "argv.json"
        marker = 'if __name__ == "__main__":'
        probe = """
import json
def observe(event, args):
    if event == "subprocess.Popen":
        Path(os.environ["TEST_ARGV_LOG"]).write_text(json.dumps(args[1]), encoding="utf-8")
sys.addaudithook(observe)
"""
        data = runner.read_text(encoding="utf-8")
        self.assertTrue(marker in data)
        runner.write_text(data.replace(marker, probe + marker), encoding="utf-8")
        self.install()
        source = book(self.folder)
        proc = self.launch(EPUB, source.name, "--width", "1200", env={"TEST_ARGV_LOG": str(trace)})
        result = self.result(proc, 0)
        expected = result["effective_args"]["argv"]
        self.assertIn("1200px", expected)
        command = json.loads(trace.read_text(encoding="utf-8"))
        self.assertEqual(command, subprocess.list2cmdline(expected) if os.name == "nt" else expected)

    def test_A21_A22_installation_drift_and_reissue(self):
        src = book(self.folder)
        doc = self.directory / EPUB / "SKILL.md"
        old = doc.read_bytes()
        doc.write_bytes(old + b"\n# changed\n")
        bad = self.result(self.launch(EPUB, src), 1)
        self.assertIn("preview", bad["reason"])
        doc.write_bytes(old)
        for rel in ("tools/epub_to_pdf/package_reader.py", "tools/exo/files.py"):
            path = self.root / rel
            path.write_bytes(path.read_bytes() + b"\n# test\n")
            self.uid = str(uuid.uuid4())
            bad = self.result(self.launch(EPUB, src), 1)
            self.assertIn("preview", bad["reason"])
            self.assertFalse(src.with_suffix(".pdf").exists())
            self.install()
            self.uid = str(uuid.uuid4())
            self.result(self.launch(EPUB, src), 0)
            src.with_suffix(".pdf").unlink()

    def test_A04_A22_untrusted_response_after_launch(self):
        # Install a synthetic worker that deliberately violates the result contract.
        runner = self.root / "tools/run_tool.py"
        runner.write_text("import sys; print('{bad');sys.exit(0)", encoding="utf-8")
        self.install()
        src = book(self.folder)
        p = self.launch(EPUB, src)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("待核实", p.stderr)
        self.assertFalse(p.stdout.strip())
        self.assertFalse(src.with_suffix(".pdf").exists())
