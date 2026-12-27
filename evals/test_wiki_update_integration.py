"""离线核验受控更新、回滚与分别授权的版本保存、备份及只读查回。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_wiki_github_integration as github
from isolation import test_environment as isolated_store
from support import ROOT
from adapters import wiki_ctl
from exo import history, wiki_runtime, worktree
from exo.scope import Store


CLI = ROOT / "adapters" / "wiki_update.py"
PAGE = "guides/review.md"
OLD = "旧结论无需复核"
CURRENT = "先核对允许清单"
UPDATE = "复核完成后再冻结离线快照"
BASIS = "项目维护复盘摘要"
GUARD = """
import os, runpy, sys
def check(event, args):
    if event.startswith(('socket.', 'http.client.', 'urllib.')):
        os._exit(96)
    if event in ('subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.spawn', 'os.exec'):
        os._exit(97)
    if event == 'open' and isinstance(args[0], str):
        path = os.path.normcase(os.path.abspath(args[0]))
        memory = os.path.normcase(os.environ['EXOCORTEX_MEMORY_DIR']) + os.sep
        if path.startswith(memory) and (args[2] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR)
                                        or path.startswith(memory + 'feedback' + os.sep)):
            os._exit(98)
sys.addaudithook(check)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


class WikiUpdateIntegration(unittest.TestCase):
    def setUp(self):
        self.lab = lab = github.GitHubWikiIntegration()
        self.addCleanup(lab.doCleanups)
        lab.setUp()
        self.project = lab.folder / "project"
        self.snapshots = lab.folder / "snapshots"
        self.backups = lab.folder / "backups"
        memory = lab.folder / "memory"
        for path in (self.project, self.snapshots, self.backups, memory):
            path.mkdir()
        self.env = dict(lab.env, EXO_WIKI_SNAPSHOTS=str(self.snapshots))
        self.env.pop("EXO_GITHUB_PERSONAL_TOKEN")
        with patch.dict(os.environ, self.env, clear=True):
            self.env.update(isolated_store(ROOT, lab.daily, memory))
        with patch.dict(os.environ, self.env, clear=True):
            project = Store(ROOT).bind(self.project)
            old = history.save(project, "wiki-ops", "save", OLD, "初稿", None)
            current = history.save(project, "wiki-ops", "correct", CURRENT, "复核", old["version"])
        self.old_id = old["record"]["id"]
        self.current_id = current["record"]["id"]
        self.private = (OLD, self.old_id, self.current_id, project.project_id, str(self.project))
        self.git(lab.source, "init", "--quiet", "--template=")
        lab._write_file(lab.source, "raw/unlisted.md", b"PRIVATE_MARKER")
        self.git(lab.source, "add", "--", "raw/unlisted.md")
        self.protected = {p: github.inventory(p) for p in (lab.daily, lab.daily_gbrain, memory,
                                                          lab.source / ".git", lab.source / "raw")}

    def git(self, cwd, *args):
        return subprocess.check_output([self.lab.git_exe, "-c", "core.hooksPath=" + os.devnull, *args],
                                       cwd=cwd, env=self.env, stderr=subprocess.PIPE, timeout=60)

    def p3(self, *args, error=None):
        proc = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", GUARD, CLI, *args],
                              env=self.env, cwd=self.project, capture_output=True, timeout=60)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(proc.returncode, int(error is not None), proc.stdout[:300])
        data = json.loads(proc.stdout)
        self.assertIs(data["ok"], error is None, data)
        for text in (OLD, CURRENT, UPDATE, github.FAKE_FINE_GRAINED_PAT, "PRIVATE_MARKER"):
            self.assertNotIn(text, json.dumps(data, ensure_ascii=False))
        if error:
            self.assertEqual(data["error"], error)
        return data

    def approve(self, *args):
        before = github.inventory(self.lab.folder)
        preview = self.p3(*args)
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(github.inventory(self.lab.folder), before)
        approval = ["--approve", preview["digest"]]
        if preview.get("warnings"):
            approval.append("--accept-warnings")
        reply = self.p3(*args, *approval)
        self.assertEqual(reply["status"], "rolled_back" if args[0] == "rollback" else "written")
        self.assertTrue(reply["next_steps"])
        return reply

    def update_wiki(self):
        lab = self.lab
        first, second = lab.folder / "first.md", lab.folder / "second.md"
        meta = ["--title", "离线复核", "--source-basis", BASIS, "--limitations", "仅限本机",
                "--reviewed-at", "2026-12-27"]
        export = ["draft", "--from-note", "--scope", "project", "--project-root", self.project,
                  "--topic", "wiki-ops", *meta, "--revision-rationale", "记录核对步骤",
                  "--revision", "1", "--out", first, "--record-id"]
        self.p3(*export, self.old_id, error="note_not_active_or_changed")
        self.assertFalse(first.exists())
        self.assertTrue(self.p3(*export, self.current_id)["export_limitations"])
        text = first.read_text(encoding="utf-8")
        for expected in (CURRENT, BASIS, "export_scope_note"):
            self.assertIn(expected, text)
        self.assertIn("出处：" + BASIS, text.split("\n---\n", 1)[1])
        for private in self.private:
            self.assertNotIn(private, text)

        target = lab.source / PAGE
        source = ["--source", "sample", "--wiki-root", lab.source]
        write = ["write", *source, "--target-path", PAGE]
        self.approve(*write, "--mode", "create", "--draft", first, "--new-wiki",
                     "--allowlist-out", lab.pages)
        self.assertEqual(wiki_ctl.load_allowlist(lab.pages), [PAGE])
        self.assertEqual(target.read_bytes(), first.read_bytes())

        edited = lab.folder / "edited.md"
        draft = ["draft", "--from-file", edited, *meta, "--revision-rationale", "补充冻结步骤",
                 "--revision", "2", "--out", second]
        edited.write_text(UPDATE + " " + github.FAKE_FINE_GRAINED_PAT, encoding="utf-8")
        self.p3(*draft, error="blocked")
        self.assertFalse(second.exists())
        # P0 查回正文，维护者把脱敏出处也写入正文。
        edited.write_text(f"{CURRENT}，{UPDATE}。\n\n出处：{BASIS}\n", encoding="utf-8")
        self.p3(*draft)
        update = [*write, "--mode", "update", "--draft", second, "--allowlist", lab.pages,
                  "--backup-dir", self.backups]
        self.p3(*update, "--approve", "0" * 64, error="preview_changed")
        self.assertEqual(target.read_bytes(), first.read_bytes())
        backup = Path(self.approve(*update)["backup_snapshot"])
        self.assertEqual(backup.parent, self.backups)
        self.assertEqual((backup / "previous.md").read_bytes(), first.read_bytes())
        self.assertEqual(target.read_bytes(), second.read_bytes())
        rollback = ["rollback", *source, "--backup-snapshot", backup]
        self.p3(*rollback, "--approve", "0" * 64, error="preview_changed")
        self.assertEqual(target.read_bytes(), second.read_bytes())
        self.approve(*rollback)
        self.assertEqual(target.read_bytes(), first.read_bytes())
        self.approve(*update)
        self.assertEqual(target.read_bytes(), second.read_bytes())
        self.assertIn(UPDATE, target.read_text(encoding="utf-8"))
        self.assertFalse(lab.p1_repo.exists())
        self.assertEqual(list(self.snapshots.iterdir()), [])
        self.assertEqual(github._read_bare_refs(lab.remote_repo, base_env=lab.env), {})
        self.assert_protected()

    def assert_protected(self):
        for path, before in self.protected.items():
            self.assertEqual(github.inventory(path), before, path)

    def test_shared_export_requires_live_membership_without_running_git(self):
        linked = self.lab.folder / "linked"
        self.git(self.project, "init", "--quiet", "--template=")
        self.git(self.project, "worktree", "add", "--orphan", "-b", "review", linked)
        member = SimpleNamespace(action="join", root=linked, workspace=None)
        with patch.dict(os.environ, self.env, clear=True):
            store = Store(ROOT)
            store.bind(linked)
            with worktree.shared_scope(store, linked, member) as scope:
                saved = history.save(scope, "review", "save", CURRENT, "合成复核", None)
        args = ["draft", "--from-note", "--scope", "shared", "--project-root", linked,
                "--topic", "review", "--record-id", saved["record"]["id"], "--source-basis", BASIS,
                "--revision-rationale", "沉淀共享经验", "--limitations", "仅本项目", "--reviewed-at", "2026-12-27"]
        before = github.inventory(self.lab.folder)
        self.assertEqual(self.p3(*args)["origin_audit"]["scope"], "shared")
        self.assertEqual(github.inventory(self.lab.folder), before)
        with patch.dict(os.environ, self.env, clear=True):
            member.action = "leave"
            with worktree.shared_scope(store, linked, member):
                pass
        self.p3(*args, error="invalid_scope")

    def test_update_rollback_then_save_and_push_to_local_bare_remote(self):
        self.update_wiki()
        lab = self.lab
        saved = lab._p1_save()
        push = dict(remote_repo=lab.remote_repo, env=lab.env)
        preview = lab._run_guarded_inproc(lab._push_args(), **push)
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["files"][0]["path"], PAGE)
        self.assertEqual(preview["count"], 1)
        pushed = lab._run_guarded_inproc(lab._push_args(approve=preview["digest"]), **push)
        self.assertEqual(pushed["status"], "pushed")
        self.assertEqual(github._read_bare_refs(lab.remote_repo, base_env=lab.env),
                         {"refs/heads/wiki": saved["commit"]})
        self.assertEqual(self.git(lab.remote_repo, "show", "wiki:files/" + PAGE),
                         (lab.source / PAGE).read_bytes())
        self.assert_protected()

    @unittest.skipUnless(os.name == "nt" and os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
    def test_native_wsl_update_and_alias_isolation(self):
        lab = self.lab
        with tempfile.TemporaryDirectory(dir=r"\\wsl.localhost\Ubuntu\tmp", prefix="exo-curated-") as folder:
            root = Path(folder)
            alias = Path(r"\\wsl$\Ubuntu\tmp") / root.name
            original = b"# Old\r\n"
            (root / "a.md").write_bytes(original)
            lab.pages.write_bytes(b"a.md\n")
            edited = lab.folder / "edited.md"
            edited.write_text(UPDATE, encoding="utf-8")
            page = lab.folder / "clean.md"
            self.p3("draft", "--from-file", edited, "--title", "更新", "--source-basis", BASIS,
                    "--limitations", "仅本机", "--reviewed-at", "2026-12-27", "--revision", "1",
                    "--revision-rationale", "修正", "--out", page)
            (root / "unlisted.md").write_bytes(page.read_bytes())
            args = ["write", "--mode", "update", "--source", "sample", "--wiki-root", root,
                    "--target-path", "a.md", "--allowlist", lab.pages, "--backup-dir", self.backups, "--draft"]
            self.p3(*args, alias / "unlisted.md", error="overlap")
            reply = self.approve(*args, page)
            self.assertEqual((alias / "a.md").read_bytes(), page.read_bytes())
            self.approve("rollback", "--source", "sample", "--wiki-root", alias,
                         "--backup-snapshot", reply["backup_snapshot"])
            self.assertEqual((root / "a.md").read_bytes(), original)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["a.md", "unlisted.md"])

    @unittest.skipUnless(os.name == "nt" and os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
    def test_updated_wiki_frozen_and_read_by_source(self):
        self.update_wiki()
        lab = self.lab
        env = dict(self.env, EXO_GBRAIN_BIN=os.environ["EXO_GBRAIN_BIN"])
        with patch.dict(os.environ, env, clear=True):
            inspection = wiki_ctl.inspect_wiki(lab.source, lab.pages)
            self.assertTrue(inspection["ok"], inspection)
            snap = wiki_ctl.build_snapshot(lab.source, lab.pages, "sample", self.snapshots,
                                           lab.folder / "catalog.json")
            page, = snap["pages"]
            args = snap["snapshot"], "sample", snap["pages"]
            self.assertEqual(wiki_runtime.invoke(*args, "search", UPDATE), [page["id"]])
            reply = wiki_runtime.invoke(*args, "read", page["id"])
            self.assertEqual(reply["source_id"], "sample")
            for expected in (CURRENT, UPDATE, "出处：" + BASIS):
                self.assertIn(expected, reply["body"])
            for private in self.private:
                self.assertNotIn(private, reply["body"])
            with self.assertRaises(ValueError):
                wiki_runtime.invoke(snap["snapshot"], "other", snap["pages"], "read", page["id"])
        self.assert_protected()
