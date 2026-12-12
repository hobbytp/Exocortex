"""Replay A01-A04/A18/A19 through the JSON entry and the actual tool process."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import uuid

import test_epub
from support import Case, EPUB_PY, ROOT, RUNNER, book, digest, run

sys.path.insert(0, str(ROOT / "tools"))
from exo.files import approval_for
from exo.protocol import Unconfirmed, check_result


class Unified(test_epub.Direct):
    def execute(self, source, *options):
        self.uid = str(uuid.uuid4())
        if "--overwrite" in options:
            dest = self.folder / options[options.index("-o") + 1] if "-o" in options else self.target
            options += ("--snapshot", approval_for(dest, self.uid))
        p = self.invoke(source.name, *options)
        response = self.result(p, p.returncode)
        check_result(self.uid, p.returncode, p.stdout)
        if not p.returncode:
            self.assertEqual(response["effective_args"]["width"], "1000px")
            self.assertEqual(response["effective_args"]["width_source"],
                             "explicit" if "--width" in options else "default")
            self.assertEqual(response["applied_records"], [])
        return p

    def test_A01_order_repetitions_pages(self):
        for seq, multi in (("CAB", False), ("CACB", True)):
            with self.subTest(seq=seq):
                source = book(self.folder, orders=(seq,), multi=multi)
                target = self.folder / f"{seq}.pdf"
                proc = self.execute(source, "-o", target.name)
                msg = self.result(proc, 0)
                checks = msg["checks"]
                self.assertEqual(test_epub.contents(target), (seq, len(seq) + int(multi), 750))
                self.assertEqual(checks["completed"], len(seq))
                self.assertEqual("".join(s["idref"] for s in checks["items"]), seq)
                self.assertEqual(checks["items"][-1]["last_page"], len(seq) + int(multi))

    def test_A03_failures_after_parsing(self):
        src = book(self.folder)
        self.target.write_bytes(b"keep this")
        old = digest(self.target)
        for fault in ("abort", "error-page", "render", "merge", "order", "readback", "commit"):
            with self.subTest(fault=fault):
                snap = approval_for(self.target, self.uid)
                p = run([EPUB_PY, "-IB", Path(__file__).with_name("fault_runner.py"), fault,
                         "epub-to-pdf", src, "--run-id", self.uid, "--overwrite", "--snapshot", snap],
                        self.folder)
                msg = self.result(p, 1)
                self.assertIn(msg["checks"]["stage"], {"load", "render", "merge", "verify", "commit"})
                self.assertEqual(old, digest(self.target))
                self.assertEqual({self.target, src}, set(self.folder.iterdir()))

    def test_A18_incomplete_or_stale_authorization(self):
        src = book(self.folder)
        self.target.write_bytes(b"keep")
        token = approval_for(self.target, self.uid)
        self.result(self.invoke(src, "--overwrite"), 1)
        self.target.write_bytes(b"now different")
        self.result(self.invoke(src, "--overwrite", "--snapshot", token), 1)
        self.assertEqual(self.target.read_bytes(), b"now different")
        p = run([EPUB_PY, "-IB", ROOT / "tools/target_snapshot.py",
                 self.target.name, "--run-id", self.uid], self.folder)
        self.assertEqual(p.returncode, 0, p.stderr)
        updated = json.loads(p.stdout)
        self.assertEqual(updated["snapshot"], approval_for(self.target, self.uid))
        self.uid = str(uuid.uuid4())
        self.result(self.invoke(src, "--overwrite", "--snapshot", updated["snapshot"]), 1)
        self.assertEqual(self.target.read_bytes(), b"now different")


class Contract(Case):
    def test_A04_refuse_bad_responses_and_replay(self):
        src = book(self.folder)
        proc = self.invoke(src, "--width", "1200")
        valid = self.result(proc, 0)
        self.assertEqual(test_epub.contents(Path(valid["output"]))[2], 900)
        self.assertEqual(check_result(self.uid, 0, proc.stdout), valid)
        old = deepcopy(valid)
        old["run_id"] = str(uuid.uuid4())
        modified = deepcopy(valid)
        modified["checks"]["sha256"] = "0" * 64
        incomplete = deepcopy(valid)
        del incomplete["effective_args"]
        bad_range = deepcopy(valid)
        bad_range["checks"]["items"][0]["first_page"] = 2
        duplicate = proc.stdout.strip()[:-1] + ',"exit_code":0}'
        cases = [(0, ""), (0, proc.stdout[:30]), (0, proc.stdout * 2), (0, duplicate),
                 (0, json.dumps(incomplete)), (0, json.dumps(old)), (0, json.dumps(modified)),
                 (0, json.dumps(bad_range)), (3, proc.stdout), (0, json.dumps(dict(valid, status="limited")))]
        before = digest(Path(valid["output"]))
        for code, response in cases:
            with self.subTest(code=code, response=response[:35]):
                with self.assertRaisesRegex(Unconfirmed, "待核实"):
                    check_result(self.uid, code, response)
        self.assertEqual(digest(Path(valid["output"])), before)

    def test_A04_false_success_does_not_reuse_existing_file(self):
        src = book(self.folder)
        target = src.with_suffix(".pdf")
        target.write_bytes(b"good old file")
        for mode in ("missing", "unreadable", "old", "bad-json"):
            with self.subTest(mode=mode):
                proc = run([EPUB_PY, "-IB", Path(__file__).with_name("fault_runner.py"), mode,
                            "epub-to-pdf", src, "--run-id", self.uid,
                            "--overwrite", "--snapshot", approval_for(target, self.uid)], self.folder)
                self.result(proc, 1)
                self.assertEqual(target.read_bytes(), b"good old file")
                self.assertEqual(set(self.folder.iterdir()), {src, target})

    def test_A04_no_identifier_no_write(self):
        source = book(self.folder)
        for extra in ([], ["--run-id", "bad"], ["--run-id", ""]):
            p = run([EPUB_PY, "-IB", RUNNER, "epub-to-pdf", source, *extra], self.folder)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(json.loads(p.stdout)["status"], "failed")
            self.assertFalse(source.with_suffix(".pdf").exists())
