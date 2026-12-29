"""Synthetic fixtures. No personal books, records or installed skills are used."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
from xml.sax.saxutils import quoteattr

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
EPUB = TOOLS / "epub_to_pdf" / "epub2pdf_advanced.py"
RUNNER = TOOLS / "run_tool.py"
BIN = "Scripts/python.exe" if os.name == "nt" else "bin/python"
EPUB_PY = EPUB.parent / ".venv" / BIN
PHOTO_PY = TOOLS / "id_photo" / ".venv" / BIN
CLEANUP_PY = TOOLS / "windows_disk_cleanup" / ".venv" / BIN
TEST_DIR = ROOT / ".exo-local" / "tmp"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def book(folder, *, name="读 书.epub", packages=("primary.opf",),
         orders=("CAB",), missing="", no_spine=False, duplicate=False,
         nested=False, multi=False, bad_href=None, extra=None, redirect=False):
    """One offline XHTML per marker. Two packages can intentionally disagree."""
    path = folder / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        if packages is not None:
            entries = "".join(
                f'<rootfile full-path={quoteattr(p)} media-type="application/oebps-package+xml"/>'
                for p in packages
            )
            z.writestr("META-INF/container.xml",
                       '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                       f'<rootfiles>{entries}</rootfiles></container>')
        parent = "OPS/" if nested else ""
        src = "chapters/part%20" if nested else ""
        items = []
        z.writestr(parent + ("chapters/" if nested else "") + "mathjax.js", "")
        for c in "ABC":
            href = bad_href if c == "A" and bad_href is not None else src + c + ".xhtml"
            items.append(f'<item id="{c}" href={quoteattr(href)} media-type="application/xhtml+xml"/>')
            if c in missing:
                continue
            more = '<p style="page-break-before:always">SECOND_PAGE</p>' if multi and c == "A" else ""
            nav = '<meta http-equiv="refresh" content="0;url=B.xhtml"/>' if redirect and c == "A" else ""
            z.writestr(parent + src.replace("%20", " ") + c + ".xhtml",
                       '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>test</title>'
                       f'{nav}<script src="mathjax.js"></script></head>'
                       f'<body><p>EXO_CHAPTER_{c}</p>{more}</body></html>')
        if duplicate:
            items.append(items[0])
        for fn, order in zip(("primary.opf", "content.opf"), orders):
            refs = "".join(f'<itemref idref="{c}"/>' for c in order)
            spine = "" if no_spine else f"<spine>{refs}</spine>"
            z.writestr(parent + fn, '<package xmlns="http://www.idpf.org/2007/opf">'
                       f'<manifest>{"".join(items)}</manifest>{spine}</package>')
        if extra:
            z.writestr(*extra)
    return path


def run(args, cwd, *, env=None, timeout=90, input_bytes=None):
    scoped = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                  EXOCORTEX_HOME=str(ROOT), TMP=str(cwd), TEMP=str(cwd), TMPDIR=str(cwd))
    for key in ("PYTHONPATH", "PYTHONHOME", "EXOCORTEX_STATE_DIR", "EXOCORTEX_SKILL_SOURCE",
                "EXOCORTEX_SKILL_LIBRARY", "EXOCORTEX_MEMORY_DIR", "EXOCORTEX_TEST_MODE"):
        scoped.pop(key, None)
    scoped.update(env or {})
    with ExitStack() as stack:
        if (scoped.get("EXOCORTEX_HOME") == str(ROOT)
                and any(Path(str(item)).name in {"run_tool.py", "fault_runner.py", "fault_sheet.py"}
                        for item in args)):
            from isolation import test_environment
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="unit-", dir=TEST_DIR)))
            memory = temp / "memory"
            memory.mkdir()
            scoped.update(test_environment(ROOT, temp / "state", memory))
        proc = subprocess.run(list(map(str, args)), cwd=cwd, env=scoped,
                              input=input_bytes, capture_output=True, timeout=timeout)
    # Decode here so thread errors on Windows cannot make a broken test appear green.
    proc.stdout = proc.stdout.decode("utf-8")
    proc.stderr = proc.stderr.decode("utf-8")
    return proc


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TEST_DIR.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="合成 案例 ", dir=TEST_DIR)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.uid = str(uuid.uuid4())

    def invoke(self, *args, env=None, py=EPUB_PY, tool="epub-to-pdf", **kw):
        return run([py, "-IB", RUNNER, tool, "--run-id", self.uid, *args],
                   self.folder, env=env, **kw)

    def result(self, res, code):
        self.assertEqual(res.returncode, code, (res.stdout, res.stderr))
        msg = json.loads(res.stdout)
        self.assertEqual(msg["run_id"], self.uid)
        self.assertEqual(msg["exit_code"], code)
        self.assertEqual(msg["status"], {0: "ok", 1: "failed", 3: "limited"}[code])
        self.assertTrue({"run_id", "status", "exit_code", "output", "checks", "reason",
                         "skill_source", "source_digest", "rendered_digest",
                         "tool_version", "effective_args", "applied_records"} <= msg.keys())
        if code == 1:
            self.assertIsNone(msg["output"])
            self.assertTrue(msg["reason"])
        else:
            self.assertEqual(digest(Path(msg["output"])), msg["checks"]["sha256"])
        return msg
