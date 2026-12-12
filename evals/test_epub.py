"""A01-A03, A18, A19: test the real advanced CLI from an unrelated directory."""
import os
from pathlib import Path
import re
import subprocess
import unittest
import zipfile

import fitz

from support import Case, EPUB, EPUB_PY, ROOT, book, digest, run
from test_files import junction


def contents(path):
    with fitz.open(path) as pdf:
        text = "".join(p.get_text() for p in pdf)
        return "".join(re.findall(r"EXO_CHAPTER_([ABC])", text)), len(pdf), round(pdf[0].rect.width)


class GitIsolation(unittest.TestCase):
    def test_local_files_only(self):
        for entry in (".exo-local/tmp/file", ".exo-local/state/backup", "knowledge/local/record",
                      ".agents/skills/id-photo-sheet/SKILL.md", ".claude/skills/epub-to-pdf/SKILL.md",
                      "tools/epub_to_pdf/.venv/pyvenv.cfg"):
            self.assertEqual(subprocess.call(["git", "-c", "core.excludesFile=", "check-ignore",
                                              "-q", "--", entry], cwd=ROOT), 0, entry)
        for entry in ("skills/epub-to-pdf/SKILL.md", ".agents/skills/openspec/SKILL.md",
                      "evals/test_epub.py", "adapters/publish.py"):
            self.assertEqual(subprocess.call(["git", "-c", "core.excludesFile=", "check-ignore",
                                              "-q", "--", entry], cwd=ROOT), 1, entry)


class Direct(Case):
    def execute(self, source, *options):
        return run([EPUB_PY, "-B", EPUB, source.name, *options], self.folder)

    def setUp(self):
        super().setUp()
        self.target = self.folder / "读 书.pdf"

    def test_A01_order_repetitions_pages(self):
        for seq, multi in (("CAB", False), ("CACB", True)):
            with self.subTest(order=seq):
                source = book(self.folder, orders=(seq,), multi=multi)
                target = self.folder / f"{seq}.pdf"
                p = self.execute(source, "-o", target.name)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(contents(target)[:2], (seq, len(seq) + int(multi)))
                self.assertAlmostEqual(contents(target)[2], 600, delta=1)
                self.assertIn(f"{len(seq)}/{len(seq)}", p.stdout)
                self.assertTrue(zipfile.is_zipfile(source))

    def test_A02_missing_invalid_incomplete(self):
        for kw in (dict(missing="A"), dict(missing="ABC"), dict(orders=("CXB",)),
                   dict(orders=("",)), dict(no_spine=True), dict(duplicate=True)):
            with self.subTest(case=kw):
                source = book(self.folder, **kw)
                target = self.folder / f"case-{len(list(self.folder.iterdir()))}.pdf"
                p = self.execute(source, "-o", target)
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertTrue(p.stderr)
                if kw in (dict(missing="A"), dict(orders=("CXB",))):
                    self.assertIn("2/3", p.stderr)
                self.assertFalse(target.exists())

    def test_A03_authorized_failure_preserves_old_file(self):
        for opts in (dict(missing="A"), dict(redirect=True)):
            with self.subTest(case=opts):
                source = book(self.folder, **opts)
                self.target.write_bytes(b"old complete")
                before = digest(self.target)
                p = self.execute(source, "--overwrite")
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("2/3", p.stderr)
                self.assertEqual(before, digest(self.target))
                self.assertEqual(set(self.folder.iterdir()), {self.target, source})

    def test_A03_failures_after_parsing(self):
        source = book(self.folder)
        self.target.write_bytes(b"old complete")
        before = digest(self.target)
        for kind, stage in (("abort", "load"), ("error-page", "load"), ("render", "render"),
                            ("merge", "merge"), ("order", "verify"), ("readback", "verify"),
                            ("commit", "commit")):
            with self.subTest(kind=kind):
                p = run([EPUB_PY, "-B", Path(__file__).with_name("fault_epub.py"),
                         kind, source, "--overwrite"], self.folder)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(stage, p.stderr)
                self.assertEqual(before, digest(self.target))
                self.assertEqual(set(self.folder.iterdir()), {self.target, source})

    def test_A18_default_target_and_opt_in(self):
        source = book(self.folder)
        self.target.write_bytes(b"keep-me")
        before = digest(self.target)
        p = self.execute(source)
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertEqual(before, digest(self.target))
        p = self.execute(source, "-o", self.target.name)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(before, digest(self.target))
        p = self.execute(source, "--overwrite", "--width", "1000")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(contents(self.target)[:2], ("CAB", 3))
        self.assertAlmostEqual(contents(self.target)[2], 750, delta=1)
        self.assertNotEqual(before, digest(self.target))

    def test_A18_input_identity(self):
        source = book(self.folder)
        link = self.folder / "also.pdf"
        os.link(source, link)
        before = digest(source)
        sub = self.folder / "sub"
        sub.mkdir()
        joint = self.folder / "junction"
        junction(sub, joint)
        os.link(source, sub / "copy.pdf")
        for alias in (source, sub / ".." / source.name, link, joint / "copy.pdf"):
            for args in ([], ["--overwrite"]):
                with self.subTest(alias=str(alias), args=args):
                    p = self.execute(source, "-o", alias, *args)
                    self.assertNotEqual(p.returncode, 0, p.stdout)
                    self.assertEqual(before, digest(source))
                    self.assertEqual(before, digest(link))

    def test_A19_first_opf_and_nested_reference(self):
        for idx, (names, expected) in enumerate([
            (("primary.opf", "content.opf"), "CAB"), (("content.opf", "primary.opf"), "CB"),
            (("OPS/primary.opf",), "CAB")
        ]):
            with self.subTest(names=names):
                source = book(self.folder, packages=names, orders=("CAB", "CB"), nested=idx == 2)
                target = self.folder / f"result-{idx}.pdf"
                p = self.execute(source, "-o", target)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(target.exists(), p.stdout)
                self.assertEqual(contents(target)[0], expected)
                self.assertIn(f"{len(expected)}/{len(expected)}", p.stdout)

    def test_A19_invalid_container(self):
        cases = [dict(packages=None), dict(packages=()), dict(packages=("", "content.opf")),
                 dict(packages=("missing.opf", "content.opf")),
                 dict(packages=("../primary.opf", "content.opf")),
                 dict(extra=("../outside.txt", "invalid")), dict(bad_href="%2e%2e/other.xhtml")]
        for i, opts in enumerate(cases):
            with self.subTest(case=opts):
                source = book(self.folder, orders=("CAB", "CB"), **opts)
                target = self.folder / f"invalid-{i}.pdf"
                p = self.execute(source, "-o", target)
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertFalse(target.exists())
                self.assertFalse((self.folder / "outside.txt").exists())


if __name__ == "__main__":
    unittest.main()
