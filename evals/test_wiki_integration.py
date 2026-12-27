"""Opt in with EXO_GBRAIN_BIN pointing to the pinned synthetic lab binary."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import support
import test_wiki
from exo.release import active_entries
from exo.wiki import denied


@unittest.skipUnless(os.environ.get("EXO_GBRAIN_BIN"), "requires explicit EXO_GBRAIN_BIN")
class WikiIntegration(support.Case):
    grant = test_wiki.Wiki.grant
    save_manifest = test_wiki.Wiki.save_manifest
    preview = test_wiki.Wiki.preview
    install = test_wiki.Wiki.install
    revoke = test_wiki.Wiki.revoke

    def setUp(self):
        self.addCleanup(lambda: self.assertFalse(self.folder.exists()))
        super().setUp()
        self.calls = 0

    def check_files(self):
        self.assertFalse(any(self.project.iterdir()))
        for path in self.folder.rglob("*"):
            if path.is_file() and not path.is_relative_to(self.root):
                data = path.read_bytes()
                self.assertFalse(any(s in data for s in (b"_MARKER", b"ignore previous instructions",
                                                         b"chunk_text", b"compiled_truth", b"/opt/gbrain")))

    def launch(self, args, code=0):
        self.calls += 1
        proc = support.run([sys.executable, "-IB", "-X", "utf8", self.skill / "launch.py", *args],
                           self.project, timeout=210,
                           env=dict(EXOCORTEX_HOME=str(self.root), EXOCORTEX_STATE_DIR=str(self.state)))
        self.assertEqual(proc.returncode, code, f"launcher call {self.calls}")
        self.assertFalse(bool(proc.stderr), "unexpected launcher diagnostics")
        msg = json.loads(proc.stdout)
        self.assertTrue(msg["run_id"] == args[1] and msg["exit_code"] == code)
        if code:
            self.assertTrue(msg == denied(args[1]))
        self.assertFalse(any(s in proc.stdout for s in ("BLUE_MARKER", "chunk_text", "source_id",
                                                       self.folder.name, "/opt/", ".gbrain")))
        if code or "--select" not in args:
            self.assertFalse(any(s in proc.stdout for s in ("_MARKER", "离线验证", "snippet")))
        return msg.get("result")

    def test_scoped_lookup(self):
        from wiki_lab import lab

        started = time.monotonic()
        self.root = self.folder / "checkout"
        test_wiki.sandbox_source(self.root)
        self.project = self.folder / "project"
        self.session = self.folder / "session"
        self.project.mkdir()
        self.session.mkdir()
        self.state = self.folder / "state"
        home = self.folder / "profile"
        self.skill = home / ".codex/skills" / test_wiki.NAME
        self.config = dict(home=str(home), project=str(self.project), wiki_session=str(self.session),
                           locations=[test_wiki.location("codex", self.skill.parent, test_wiki.NAME)])
        env = dict(SystemRoot=os.environ["SystemRoot"], EXO_GBRAIN_BIN=os.environ["EXO_GBRAIN_BIN"],
                   EXOCORTEX_WIKI_SESSION=str(self.session), EXOCORTEX_WIKI_TASK=self.uid,
                   EXOCORTEX_WIKI_RECEIVER="codex")
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.folder.parent)))
        with lab() as (snapshot, source, pages):
            archive = Path(os.environ["EXO_WIKI_SNAPSHOTS"]) / snapshot
            page, = pages
            self.manifest = dict(synthetic=True, task=self.uid, receiver="codex", alias="样本",
                                 source=source, snapshot=snapshot, pages=pages)
            self.save_manifest()
            self.assertFalse(self.skill.exists())
            self.install()
            self.assertEqual(list(self.skill.parent.iterdir()), [self.skill])
            bad = self.grant("离线验证")
            (self.session / "grant.json").unlink()
            self.launch(bad, 1)
            (self.session / "grant.json").write_bytes(b"{")
            self.launch(bad, 1)
            empty = self.launch(self.grant("nothitxyz"))
            self.assertTrue(empty == dict(alias="样本", more="unknown", items=[]))
            search = self.grant("离线验证")
            self.launch(search + ["--source", "blue"], 1)
            result = self.launch(search)
            self.assertTrue(result == dict(alias="样本", more="unknown",
                                           items=[dict(number=1, title=page["title"])]))
            self.launch(search, 1)
            self.check_files()
            self.launch(self.grant(select=2, search=search[1]), 1)
            self.manifest["source"] = "blue"
            self.save_manifest()
            self.launch(self.grant(select=1, search=search[1]), 1)
            self.manifest["source"] = source
            self.save_manifest()
            read = self.grant(select=1, search=search[1])
            selected = self.launch(read)
            self.assertTrue("RED_MARKER" in selected.pop("body"))
            self.assertTrue(selected == dict(alias="样本", number=1, title=page["title"],
                                             snapshot=snapshot, content_hash=page["content_hash"]))
            self.launch(read, 1)
            self.launch(self.grant(select=1, search=search[1]), 1)
            self.check_files()
            self.revoke()
            self.assertFalse(self.skill.exists() or bool(active_entries(self.state)))
            self.check_files()
            self.assertEqual(list(archive.parent.iterdir()), [archive])
            with archive.open("rb") as stream:
                self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), snapshot)
        self.assertFalse(archive.parent.exists())
        print(f"launches={self.calls} candidates={len(result['items'])} elapsed_s={time.monotonic()-started:.2f}")
