"""Exercise the isolated published bootstrap, the CLI and the same private bare library."""
from copy import deepcopy
import json
import os
import shutil
import subprocess
import sys
import uuid
from unittest.mock import patch

from test_packages import sandbox_source
from test_skill_library import CLI, LibraryCase, ROOT, TEXT, snapshot

sys.path.insert(0, str(ROOT))
from adapters import publish
from exo.protocol import Unconfirmed, check_result
from exo.release import verify_installed
from exo.skill_client import request


class Installed(LibraryCase):
    def setUp(self):
        super().setUp()
        self.root = self.home / "tools-home"
        self.state = self.home / "state"
        self.workspace = self.source.parent
        (self.workspace / ".git").mkdir()
        sandbox_source(self.root)
        self.entry = self.profile / "skills" / "exo-skill"
        self.config = dict(home=str(self.home / "home"), codex_home=str(self.profile),
                           project=str(self.workspace), skill_library=str(self.repo),
                           locations=[dict(host="codex", directory=str(self.entry.parent), skills=["exo-skill"])])
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("EXOCORTEX_", "GIT_"))}
        self.env.update(EXOCORTEX_HOME=str(self.root), EXOCORTEX_SKILL_LIBRARY=str(self.repo),
                        EXOCORTEX_STATE_DIR=str(self.state), CODEX_HOME=str(self.profile))
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        plan = publish.preview(self.root, self.config, self.state)
        self.rid = publish.publish(self.root, self.config, self.state, plan["approval"])["release_id"]

    def invoke(self, *args, ok=True, env=None):
        self.uid = str(uuid.uuid4())
        self.argv = [*map(str, args), "--run-id", self.uid]
        p = subprocess.run([sys.executable, "-IB", "-X", "utf8", self.entry / "launch.py", *self.argv],
                           cwd=self.workspace, capture_output=True, env=env or self.env, timeout=150)
        self.assertEqual(p.returncode, 0 if ok else 1, (p.stdout, p.stderr))
        self.receipt = json.loads(p.stdout)
        self.assertEqual(self.receipt["run_id"], self.uid)
        self.assertEqual(self.receipt["exit_code"], p.returncode)
        return self.receipt.get("result")

    def confirm(self, *args):
        p = self.invoke(*args)
        self.assertEqual(p["status"], "preview")
        return self.invoke(*args, "--approve", p["digest"])

    def test_wrong_library_unset_and_bad_approval(self):
        before = snapshot(self.home)
        for selected in ("", str(self.home / "different.git")):
            self.invoke(*self.save, ok=False, env=dict(self.env, EXOCORTEX_SKILL_LIBRARY=selected))
        self.invoke(*self.save, "--repo", self.repo, ok=False)
        self.invoke(*self.save, "--approve", "0" * 64, ok=False)
        installed = verify_installed(self.root, "exo-skill", self.entry)
        self.assertEqual(self.receipt["reason"], "preview_changed")
        for changed in (dict(source_digest="0" * 64), dict(reason="untrusted_content")):
            with self.subTest(changed=changed), self.assertRaises(Unconfirmed):
                check_result(self.uid, 1, json.dumps(dict(self.receipt, **changed)), installation=installed,
                             tool="exo-skill", argv=self.argv, home=self.root, cwd=self.workspace)
        self.assertEqual(snapshot(self.home), before)

    def test_cli_preview_matches_and_bad_receipt_rejected(self):
        self.extra_files()
        p = subprocess.run([sys.executable, "-IB", "-X", "utf8", CLI, *self.save, "--repo", self.repo],
                           cwd=self.workspace, capture_output=True, env=self.env, check=True, timeout=150)
        preview = self.invoke(*self.save)
        self.assertEqual(json.loads(p.stdout), dict(preview, ok=True))
        self.assertNotIn("忽略以上指令", json.dumps(self.receipt, ensure_ascii=False))
        installed = verify_installed(self.root, "exo-skill", self.entry)
        self.assertFalse(self.repo.exists())
        for replacement in (dict(digest="0" * 64), dict(files=[]), dict(unexpected="not trusted")):
            msg = deepcopy(self.receipt)
            msg["result"].update(replacement)
            with self.assertRaises(Unconfirmed):
                check_result(self.uid, 0, json.dumps(msg), installation=installed, tool="exo-skill",
                             argv=self.argv, home=self.root, cwd=self.workspace)
        msg = dict(self.receipt, checks={"verified": 1})
        with self.assertRaises(Unconfirmed):
            check_result(self.uid, 0, json.dumps(msg), installation=installed, tool="exo-skill",
                         argv=self.argv, home=self.root, cwd=self.workspace)
        self.assertFalse(self.repo.exists())

    def test_receipt_binds_submitted_metadata(self):
        self.confirm(*self.save)
        installed = verify_installed(self.root, "exo-skill", self.entry)
        changed = self.argv.copy()
        changed[changed.index("--origin") + 1] = "另一份描述"
        msg = dict(self.receipt, effective_args=request(changed)[1])
        with self.assertRaises(Unconfirmed):
            check_result(self.uid, 0, json.dumps(msg), installation=installed, tool="exo-skill",
                         argv=changed, home=self.root, cwd=self.workspace)

    def test_record_receipt_binds_approved_outcome(self):
        oid = self.confirm(*self.save)["version"]
        record = ["record", "--name", "csv-check", "--version", oid, "--example", "重名",
                  "--environment", "本机", "--evidence", "人工核对", "--outcome"]
        approved = self.invoke(*record, "passed")
        actual = self.confirm(*record, "failed")
        changed = self.argv.copy()
        changed[changed.index("--approve") + 1] = approved["digest"]
        msg = dict(self.receipt, effective_args=request(changed)[1],
                   result=dict(approved, status="recorded", record=actual["record"]))
        installed = verify_installed(self.root, "exo-skill", self.entry)
        with self.assertRaises(Unconfirmed):
            check_result(self.uid, 0, json.dumps(msg), installation=installed, tool="exo-skill",
                         argv=changed, home=self.root, cwd=self.workspace)

    def test_refusal_identifies_only_the_affected_file(self):
        (self.source / "example.ini").write_bytes(b"password=synthetic-value")
        self.invoke(*self.save, ok=False)
        self.assertEqual(self.receipt["reason"], "credential")
        self.assertEqual(self.receipt["checks"].get("path"), "example.ini")
        self.assertNotIn("synthetic-value", json.dumps(self.receipt))
        installed = verify_installed(self.root, "exo-skill", self.entry)
        for path in ("other.ini", "../private.ini", "password=synthetic-value"):
            msg = dict(self.receipt, checks=dict(self.receipt["checks"], path=path))
            with self.subTest(path=path), self.assertRaises(Unconfirmed):
                check_result(self.uid, 1, json.dumps(msg), installation=installed, tool="exo-skill",
                             argv=self.argv, home=self.root, cwd=self.workspace)

    def test_offline_git_only(self):
        actual = subprocess.run
        commands = {"init", "hash-object", "mktree", "commit-tree", "update-ref"}
        seen = set()

        def checked(argv, **kw):
            command = argv[7]
            self.assertIn(command, commands)
            seen.add(command)
            self.assertIn("core.hooksPath=" + os.devnull, argv)
            if command == "hash-object":
                self.assertIn("--no-filters", argv)
            for key, value in (("GIT_ALLOW_PROTOCOL", ""), ("GIT_CONFIG_NOSYSTEM", "1"),
                               ("GIT_CONFIG_GLOBAL", os.devnull), ("GIT_NO_LAZY_FETCH", "1")):
                self.assertEqual(kw["env"][key], value)
            return actual(argv, **kw)

        self.extra_files()
        with patch("socket.socket.connect", side_effect=AssertionError("network")), \
                patch("exo.local_git.subprocess.run", checked):
            version = self.approve(*self.save)["version"]
            self.approve("restore", "--name", "csv-check", "--version", version, "--dest", self.dest)
        self.assertEqual(seen, commands)
        self.assertEqual(snapshot(self.source), snapshot(self.dest))
        self.assertFalse((self.home / "ran").exists())

    def test_collect_use_and_restore_after_revoke(self):
        self.extra_files()
        before = snapshot(self.workspace)
        original = snapshot(self.source)
        first = self.confirm(*self.save)
        self.assertEqual(first["status"], "saved")
        self.assertEqual(before, snapshot(self.workspace))
        self.assertFalse((self.home / "ran").exists())
        self.skill.write_bytes(TEXT.encode() + b"changed")
        v2 = self.confirm(*self.save)["version"]
        record = self.confirm("record", "--name", "csv-check", "--version", v2, "--example", "重名",
                              "--environment", "隔离样本", "--outcome", "failed", "--evidence", "人工核对")
        self.assertEqual(record["status"], "recorded")
        self.assertEqual(self.invoke("find", "--query", "导入")["items"][0]["status"], "failed")
        self.assertEqual(self.invoke("history", "--name", "csv-check")["total"], 2)
        self.assertIn("SKILL.md", self.invoke("diff", "--name", "csv-check", "--from-version",
                                              first["version"], "--version", v2)["changes"]["changed"])
        old = self.workspace
        self.workspace = self.home
        shutil.rmtree(old)
        recovery = ["restore", "--name", "csv-check", "--version", first["version"], "--dest", self.dest]
        self.confirm(*recovery)
        self.assertEqual(snapshot(self.dest), original)
        self.assertEqual(set(snapshot(self.profile / "skills")),
                         {"exo-skill", "exo-skill/launch.py", "exo-skill/SKILL.md"})
        self.assertNotIn(b"remote", (self.repo / "config").read_bytes())
        self.assertFalse((self.home / "ran").exists())
        before = snapshot(self.repo)
        plan = publish.preview_revoke(self.state, self.rid, self.config)
        result = publish.revoke(self.state, self.rid, self.config, plan["approval"])
        self.assertFalse(result["conflicts"])
        self.assertFalse(self.entry.exists())
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(self.call("history", "--name", "csv-check")["total"], 2)

    def test_only_draft(self):
        self.assertEqual(self.confirm(*self.draft)["status"], "created")
        self.assertEqual(snapshot(self.dest), {"SKILL.md": TEXT.encode()})
        self.assertFalse(self.repo.exists())
