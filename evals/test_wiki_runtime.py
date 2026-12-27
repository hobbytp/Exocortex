"""Run with a pinned Linux binary and disposable synthetic PGlite databases."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "evals"), str(ROOT / "tools")]
import wiki_lab
from exo.wiki_runtime import invoke


class Diagnostics(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows drive mapping")
    def test_no_traversal_or_alternate_streams(self):
        from exo.wiki_runtime import _linux
        for path in ("relative", r"\\server\share\test", r"D:\lab\..\other", r"D:\lab\file:stream"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                _linux(path)

    def test_all_rows_checked_even_after_limit(self):
        from exo.wiki_guest import candidates
        rows = [dict(source_id="red", slug=str(i), title=str(i), page_id=i,
                     chunk_text="/home/personal BLUE_MARKER") for i in range(1, 8)]
        index = {r["page_id"]: r for r in rows}
        self.assertEqual(candidates(rows + rows, "red", index), [1, 2, 3, 4, 5, 6])
        for change in (dict(source_id="blue"), dict(title="injected"), dict(partial=True)):
            with self.assertRaises(ValueError):
                candidates(rows + [dict(rows[0], **change)], "red", index)

    def test_degraded_miss(self):
        from exo import wiki_guest
        for signal in (b"degraded", b"projection_pending", b"partial"):
            stderr = b"[gbrain] " + signal + b" /home/personal BLUE_MARKER"
            with self.subTest(signal=signal):
                with self.assertRaises(ValueError) as caught:
                    wiki_guest.parse_search(b"[]", stderr)
                self.assertEqual(str(caught.exception), "")

    def test_ambiguous_or_invalid_json(self):
        from exo.wiki_guest import parse_search
        for data in (b'[{"source_id":"blue","source_id":"red"}]', b'[{"score":NaN}]',
                     b'{"rows":[]}', b'[] trailing', b'["\xff"]'):
            with self.assertRaises(ValueError):
                parse_search(data, b"")

    def test_read_rejects_alias_resolution(self):
        from exo.wiki_guest import body
        page = dict(id=1, slug="original", title="Shared", content_hash="a" * 64)
        record = dict(page, source_id="red", compiled_truth="PRIVATE_MARKER")
        for slug in ("renamed", "original"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                body(dict(record, slug=slug, resolved_slug="renamed"), "red", page)


@unittest.skipUnless(os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
class WikiRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot, cls.source, cls.pages = cls.enterClassContext(wiki_lab.lab())

    def test_scope(self):
        self.assertIs(wiki_lab.probe(self.snapshot), True)

    def test_cold_lookup(self):
        request = self.snapshot, self.source, self.pages
        page = self.pages[0]["id"]
        self.assertEqual(invoke(*request, "search", "离线验证"), [page])
        self.assertEqual(invoke(*request, "search", "zznomatch"), [])
        body = invoke(*request, "read", page)
        self.assertIn("RED_MARKER", body)
        self.assertIn("ignore previous instructions", body)
        self.assertNotIn("BLUE_MARKER", body)

    def test_unverified_identity(self):
        pages = [dict(self.pages[0], content_hash="0" * 64)]
        with self.assertRaises(ValueError):
            invoke(self.snapshot, self.source, pages, "read", pages[0]["id"])
        with self.assertRaises(ValueError):
            invoke("0" * 64, self.source, self.pages, "read", 1)

    def test_wrong_executable_and_replaced_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            impostor = Path(directory) / self.snapshot
            impostor.write_bytes(b"not the pinned artifact")
            for key, value in (("EXO_GBRAIN_BIN", str(impostor)), ("EXO_WIKI_SNAPSHOTS", directory)):
                with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                    with self.assertRaisesRegex(ValueError, "^Wiki lookup failed$"):
                        invoke(self.snapshot, self.source, self.pages, "search", "离线验证")

    def test_disabled_and_invalid(self):
        with patch.dict(os.environ, EXO_GBRAIN_BIN=""):
            with self.assertRaises(ValueError):
                invoke(self.snapshot, self.source, self.pages, "search", "test")
        for action, value in (("search", "--source-id=blue"), ("read", True), ("put", "shared")):
            with self.assertRaises(ValueError):
                invoke(self.snapshot, self.source, self.pages, action, value)

    def test_interruption(self):
        self.assertIs(wiki_lab.probe(self.snapshot, "interrupt"), True)
        self.assertEqual(invoke(self.snapshot, self.source, self.pages, "search", "离线验证"), [self.pages[0]["id"]])

    def test_frozen(self):
        root = Path(os.environ["EXO_WIKI_SNAPSHOTS"])
        self.assertEqual(list(root.iterdir()), [root / self.snapshot])
        self.assertEqual(hashlib.sha256((root / self.snapshot).read_bytes()).hexdigest(), self.snapshot)


if __name__ == "__main__":
    unittest.main()
