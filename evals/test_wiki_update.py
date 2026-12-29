from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from test_files import junction
from support import ROOT

UPDATE_CLI = ROOT / "adapters/wiki_update.py"
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from adapters import wiki_update as update, wiki_update_draft as draft, wiki_version_files as files
from adapters.wiki_version_files import Refused
from exo import history, storage
from exo.scope import Scope, Store


class Draft(unittest.TestCase):
    def setUp(self):
        temp = os.environ.get("EXOCORTEX_EVAL_OUTSIDE", ROOT.parent)
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=temp))).resolve()
        self.memory = self.base / "memory"
        self.state = self.base / "state"
        self.project = self.base / "project"
        for path in (self.memory, self.state, self.project):
            path.mkdir()
        self.enterContext(patch.dict(os.environ, EXOCORTEX_MEMORY_DIR=str(self.memory),
                                     EXOCORTEX_STATE_DIR=str(self.state)))
        os.environ.pop("EXOCORTEX_TEST_MODE", None)
        source = self.base / "draft.md"
        source.write_bytes("## 指南\n离线冻结与索引复核\n".encode())
        self.args = SimpleNamespace(from_file=source, from_note=False, scope=None, topic=None,
                                    record_id=None, project_root=None, out=None,
                                    title="测试 Wiki", source_basis="手工核对", limitations="仅合成库",
                                    revision_rationale="修正步骤", reviewed_at="2024-02-29",
                                    tags="wiki,离线", revision="1")

    def rejected(self, code, fn, *args):
        with self.assertRaises(Refused) as caught:
            fn(*args)
        report = caught.exception.report
        self.assertEqual(report["error"], code, report)
        self.assertNotIn("CANARY", json.dumps(report))
        return report

    def test_roundtrip_and_strict_fields(self):
        raw, report = draft.prepare(self.args)
        self.assertEqual(report, dict(warnings=[], revision=1))
        self.assertIn(b'source_kind: "maintainer_draft"', raw)
        self.assertIn('tags: ["wiki", "离线"]'.encode(), raw)
        self.args.revision = None
        self.rejected("missing_provenance", draft.prepare, self.args)
        self.args.from_file.write_bytes(raw)
        self.args.title = self.args.tags = None
        self.assertEqual(draft.prepare(self.args)[0], raw)
        self.args.reviewed_at = "2026-12-27T01:23:00+08:00"
        self.assertIn(self.args.reviewed_at.encode(), draft.prepare(self.args)[0])
        for bad in [b'revision: 1\nrevision: 2', b'revision: &id 1', b'revision: "1"',
                    b'revision: 0', b'revision: true', b'revision: 1\nother: unsafe',
                    b'revision: 1\nsource_scope: project', b'revision: 1\ntitle: !!str CANARY']:
            with self.subTest(bad=bad):
                self.rejected("invalid_provenance", draft.analyze, raw.replace(b"revision: 1", bad),
                              "a.md", "create", {}, {}, ())
        self.rejected("missing_provenance", draft.analyze, b"# CANARY", "a.md", "create", {}, {}, ())
        for key, value in [("tags", "a," * 10 + "b"), ("reviewed_at", "2024-02-31"),
                           ("reviewed_at", "2024-12-01T08:00:00"), ("revision", "01")]:
            self.rejected("invalid_provenance", draft.prepare,
                          SimpleNamespace(**(vars(self.args) | {key: value})))

    def test_dlp_before_export_and_write_no_echo(self):
        raw, _ = draft.prepare(self.args)
        secrets = ["-----BEGIN RSA PRIVATE KEY-----", "password=CANARY123", "<div>CANARY</div>",
                   "![[" + "CANARY]]", "https://CANARY@example.org", "EXOCORTEX_TEST_MODE",
                   str(self.memory), str(Path.home()), "正文github_pat_" + "a_" * 15,
                   "password=%20CANARY", "%67ho_" + "x" * 22, "ｇｈｏ＿" + "x" * 22,
                   "Authorization: Bearer CANARY123456789", "token=CANARY123456789",
                   "api_token: CANARY123456789", "[[CANARY.md]]",
                   "gho_" + "a" * 20 + "_backup", "prefix_gho_" + "a" * 20,
                   *["正文gh" + prefix + "_" + "x" * 22 for prefix in "pousr"]]
        for value in secrets:
            with self.subTest(kind=value[:5]):
                self.args.from_file.write_bytes((value + " CANARY").encode())
                report = self.rejected("blocked", draft.prepare, self.args)
                self.assertTrue(report["issues"][0]["count"])
                self.rejected("blocked", draft.analyze, raw + self.args.from_file.read_bytes(),
                              "a.md", "create", {}, {}, ())
        self.rejected("blocked", draft.analyze, raw.replace(b"Wiki", br"\u0067ho_" + b"a" * 24),
                      "a.md", "create", {}, {}, ())
        for path in [r"D:\private\copies", "D:/private/copies", "/mnt/d/private/copies"]:
            self.rejected("blocked", draft.analyze, raw + path.encode(), "a.md", "create",
                          {}, {}, (Path("D:/private/copies"),))
        self.args.from_file.write_bytes(b"body")
        self.args.title = "../CANARY"
        self.rejected("blocked", draft.prepare, self.args)
        self.args.title = "CANARY\tTitle"
        self.rejected("blocked", draft.prepare, self.args)

    def test_wsl_sensitive_root_in_all_spellings(self):
        raw, _ = draft.prepare(self.args)
        root = Path(r"\\wsl.localhost\Ubuntu\home\private")
        for path in [str(root), r"\\wsl$\Ubuntu\home\private", "/home/private"]:
            with self.subTest(path=path):
                self.rejected("blocked", draft.analyze, raw + path.encode(), "a.md",
                              "create", {}, {}, (root,))

    def test_existing_unrecognized_metadata_cannot_bypass_dlp(self):
        raw, _ = draft.prepare(self.args)
        for legacy in (
            b"---\ntitle: Old\nmaintainer: gho_" + b"x" * 22 + b"\n---\n# Old\n",
            b'---\ntitle: Old\nmaintainer: "\\u0067ho_' + b"x" * 22 + b'"\n---\n# Old\n',
            b"---\ntitle: Old\nheader: Authorization: Bearer CANARY123456789\n---\n# Old\n",
        ):
            with self.subTest(legacy=legacy[:40]):
                self.rejected("blocked", draft.analyze, raw, "new.md", "create", {"old.md": legacy}, {}, ())

    @unittest.skipUnless(os.name == "nt", "Windows WSL UNC aliases")
    def test_wsl_alias_isolation_rejects_overlap_and_allows_siblings(self):
        root = Path(r"\\wsl.localhost\Ubuntu\tmp\exo-wiki")
        alias = Path(r"\\wsl$\Ubuntu\tmp\exo-wiki")
        self.rejected("overlap", draft.isolated, root, alias / "unlisted.md")
        self.rejected("overlap", draft.isolated, alias, root / "pages.txt")
        self.rejected("overlap", draft.isolated, Path(r"\\wsl.localhost\ubuntu\tmp\exo-wiki"),
                      alias / "sub" / "a.md")
        draft.isolated(root, Path(r"\\wsl$\Ubuntu\tmp\other\a.md"))

    def test_unsafe_link_before_export_and_protocol_relative_warning(self):
        for target in ["javascript:CANARY", "file:///CANARY", "data:text/html,CANARY", "%2fCANARY"]:
            self.args.from_file.write_bytes(f"[x]({target})".encode())
            self.rejected("unapproved_link", draft.prepare, self.args)
        self.args.from_file.write_bytes(b"[x][ref]\n\n[ref]: //example.org/test")
        raw, report = draft.prepare(self.args)
        self.assertEqual(report["warnings"], ["external_url"])
        self.assertEqual(draft.analyze(raw, "x.md", "create", {}, {}, ())["warnings"], ["external_url"])

    def note(self, scope):
        self.args.revision = None
        self.args.from_note, self.args.from_file = True, None
        self.args.scope, self.args.topic = scope.name, "topic"
        self.args.project_root = scope.root
        self.args.record_id = history.save(scope, "topic", "save", "旧文 CANARY", "来源", None)["record"]["id"]
        return self.args.record_id

    def test_read_only_current_project_and_rejections(self):
        scope = Store(ROOT).bind(self.project)
        old = self.note(scope)
        record = history.save(scope, "topic", "correct", "当前有效", "来源 CANARY", None)["record"]
        self.rejected("note_not_active_or_changed", draft.prepare, self.args)
        self.args.record_id = record["id"]
        (self.memory / "feedback").write_bytes(b"\xffCANARY")
        before = {p: p.read_bytes() for p in self.memory.rglob("*") if p.is_file()}
        raw, report = draft.prepare(self.args)
        self.assertEqual(before, {p: p.read_bytes() for p in self.memory.rglob("*") if p.is_file()})
        self.assertIn("当前有效", raw.decode())
        self.assertIn(report["export_limitations"], raw.decode())
        self.assertIn("无法", report["export_limitations"])
        self.assertEqual(report["origin_audit"]["record_id"], record["id"])
        for excluded in ("CANARY", old, scope.project_id, record["id"], str(self.project), "replaces"):
            self.assertNotIn(excluded, raw.decode())
        self.args.out = self.project / "export.md"
        self.rejected("overlap", draft.prepare, self.args)
        self.args.out = None
        history.save(scope, "topic", "withdraw", None, "撤回", None)
        self.rejected("note_not_active_or_changed", draft.prepare, self.args)
        self.args.topic = history.WIDTH
        self.rejected("tool_preference_forbidden", draft.prepare, self.args)

    def test_K8_long_note_export_only_current_and_still_scanned(self):
        scope = Scope(Store(ROOT))
        self.note(scope)
        text = "合成条件\n" + "字" * 18000 + "\n末段"
        current = history.save(scope, "topic", "correct", text, "S", None)
        self.rejected("note_not_active_or_changed", draft.prepare, self.args)
        self.args.record_id = current["record"]["id"]
        raw, _ = draft.prepare(self.args)
        self.assertIn(text, raw.decode())
        self.assertNotIn("CANARY", raw.decode())
        unsafe = history.save(scope, "topic", "correct", text + "\n[[CANARY]]", "S", current["version"])
        self.args.record_id = unsafe["record"]["id"]
        self.rejected("blocked", draft.prepare, self.args)

    def test_personal_conflict_and_visible_rejected(self):
        scope = Scope(Store(ROOT))
        self.note(scope)
        self.assertIn(b'source_scope: "personal"', draft.prepare(self.args)[0])
        row = history.read(scope, "topic").current()
        (scope.directory("topic") / "history.md").write_bytes(history.encode("topic", [
            row, dict(row, id=str(uuid.uuid4()), value="另一个 CANARY")]))
        self.rejected("note_conflict", draft.prepare, self.args)
        self.args.scope = "visible"
        self.rejected("invalid_scope", draft.prepare, self.args)

    def test_shared_identity_no_subprocess_or_test_probe(self):
        store = Store(ROOT)
        member = store.bind(self.project)
        common = self.base / "repository" / ".git"
        private = common / "worktrees" / "sample"
        private.mkdir(parents=True)
        (common / "objects").mkdir()
        (common / "refs").mkdir()
        (common / "HEAD").write_bytes(b"ref: refs/heads/main\n")
        (private / "HEAD").write_bytes(b"ref: refs/heads/sample\n")
        (private / "commondir").write_bytes(b"../..\n")
        marker = self.project / ".git"
        marker.write_text("gitdir: " + private.as_posix(), encoding="utf-8")
        (private / "gitdir").write_text(marker.as_posix(), encoding="utf-8")
        digest = storage.key(common)
        scope = Scope(store, self.project, str(uuid.uuid4()), digest)
        folder = self.memory / "shared" / digest
        folder.mkdir(parents=True)
        members = dict(identity=storage.directory_id(common), project_id=scope.project_id, members=[member.project_id])
        (folder / "members.json").write_text(json.dumps(members))
        self.note(scope)
        (self.state / "memory-test.json").write_text(json.dumps(storage.test_identity(ROOT, self.memory)))
        os.environ["EXOCORTEX_TEST_MODE"] = "1"
        original = Path.open

        def readonly(path, mode="r", *args, **kwargs):
            self.assertFalse(set(mode) & set("awx+"))
            return original(path, mode, *args, **kwargs)

        with patch("subprocess.Popen", side_effect=AssertionError), patch.object(Path, "open", readonly):
            self.assertIn(b'source_scope: "shared"', draft.prepare(self.args)[0])
        with patch.dict(os.environ, GIT_DIR=str(common)):
            self.rejected("invalid_scope", draft.prepare, self.args)
        marker.write_text("gitdir: " + os.path.relpath(private, self.project), encoding="utf-8")
        (private / "gitdir").write_text(os.path.relpath(marker, private), encoding="utf-8")
        self.assertIn(b'source_scope: "shared"', draft.prepare(self.args)[0])
        (private / "gitdir").write_text("foreign")
        self.rejected("invalid_scope", draft.prepare, self.args)
        (private / "gitdir").write_text(marker.as_posix(), encoding="utf-8")
        with patch.dict(os.environ, EXOCORTEX_TEST_MODE="0"):
            self.rejected("invalid_scope", draft.prepare, self.args)
        (folder / "members.json").write_text(json.dumps(dict(members, members=[])))
        self.rejected("invalid_scope", draft.prepare, self.args)

    def test_shared_main_and_invalid_test_identity(self):
        store = Store(ROOT)
        member = store.bind(self.project)
        common = self.project / ".git"
        common.mkdir()
        digest = storage.key(common)
        scope = Scope(store, self.project, str(uuid.uuid4()), digest)
        folder = self.memory / "shared" / digest
        folder.mkdir(parents=True)
        members = dict(identity=storage.directory_id(common), project_id=scope.project_id, members=[member.project_id])
        (folder / "members.json").write_text(json.dumps(members))
        self.note(scope)
        self.rejected("invalid_scope", draft.prepare, self.args)
        (common / "HEAD").write_bytes(b"ref: refs/heads/main\n")
        (common / "objects").mkdir()
        (common / "refs").mkdir()
        self.assertIn(b'source_scope: "shared"', draft.prepare(self.args)[0])
        (self.state / "memory-test.json").write_text("{}")
        os.environ["EXOCORTEX_TEST_MODE"] = "1"
        self.rejected("invalid_scope", draft.prepare, self.args)

    def test_collision_similarity_and_revision(self):
        raw, _ = draft.prepare(self.args)
        for old, code in [("a b.md", "slug_collision"), ("x.md", "duplicate_title")]:
            self.rejected(code, draft.analyze, raw, "a-b.md", "create",
                          {old: "# 测试   ＷＩＫＩ\nCANARY".encode()}, {}, ())
        other = raw.replace(b"Wiki", b"Exo")
        pages = {"b.md": other, "a.md": other}
        report = draft.analyze(raw, "c.md", "create", pages, {}, ())
        self.assertEqual(report["warnings"], ["high_similarity"])
        self.assertEqual([p["path"] for p in report["dedup_candidates"]], ["a.md", "b.md"])
        self.assertFalse("离线冻结" in str(report))
        self.rejected("invalid_provenance", draft.analyze, raw, "a.md", "update", pages, {}, ())
        new = raw.replace(b"revision: 1", b"revision: 2")
        self.rejected("invalid_provenance", draft.analyze, new, "c.md", "create", pages, {}, ())
        self.assertEqual(draft.analyze(new, "a.md", "update", {"a.md": raw}, {}, ())["warnings"], [])

    def test_links_images_and_warnings(self):
        raw, _ = draft.prepare(self.args)
        pages = {"other.md": b"# Other\nCANARY"}
        raw += b"\n[page](other.md) ![pic](attachments/a.png) https://example.org C:/sample/path"
        self.rejected("unapproved_link", draft.analyze, raw, "a.md", "create", pages, {}, ())
        self.rejected("image_signature", draft.analyze, raw, "a.md", "create", pages,
                      {"attachments/a.png": b"CANARY"}, ())
        result = draft.analyze(raw, "a.md", "create", pages, {"attachments/a.png": b"\x89PNG\r\n\x1a\n"}, ())
        self.assertEqual(result["warnings"], ["external_url", "generic_local_path"])
        self.assertNotIn("CANARY", str(result))


class WikiWrite(unittest.TestCase):
    def setUp(self):
        temp = os.environ.get("EXOCORTEX_EVAL_OUTSIDE", ROOT.parent)
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory(dir=temp))).resolve()
        self.root = self.lab / "source"
        self.backup = self.lab / "backups"
        self.root.mkdir()
        self.backup.mkdir()
        self.page = self.root / "é.md"
        self.old = b"\xef\xbb\xbf# Old\r\nLegacy text.\r\n"
        self.page.write_bytes(self.old)
        self.pages = self.lab / "pages.txt"
        self.pages.write_bytes(self.page.name.encode())
        self.out = self.lab / "after.txt"
        self.draft = self.lab / "new.md"
        self.raw = (b'---\ntitle: "Edited"\nsource_kind: "maintainer_draft"\n'
                    b'source_basis: "Test records"\nrevision_rationale: "First review"\n'
                    b'limitations: "Offline"\nreviewed_at: "2026-12-27"\nrevision: 1\n---\n'
                    b'# Edited\nFresh details on making tea.\n')
        self.draft.write_bytes(self.raw)
        self.base = ["--source", "demo", "--wiki-root", self.root]
        self.write = ["write", *self.base, "--draft", self.draft, "--target-path"]
        self.create = [*self.write, "文档/a.md", "--mode", "create", "--allowlist", self.pages]
        self.change = [*self.write, self.page.name, "--mode", "update", "--allowlist", self.pages,
                       "--backup-dir", self.backup]

    def call(self, *args, error=None):
        with patch.object(update, "emit") as emit:
            update.main(list(map(str, args)))
        report, code = emit.call_args.args
        self.assertEqual((code, report["ok"]), (int(bool(error)), not error), report)
        if isinstance(error, str):
            self.assertEqual(report["error"], error, report)
        return report

    def confirm(self, args):
        return [*args, "--approve", self.call(*args)["digest"]]

    def test_draft_preview_and_exclusive_publish(self):
        args = ["draft", "--from-file", self.draft]
        self.assertEqual(self.call(*args)["status"], "preview")
        self.assertFalse(self.out.exists())
        self.assertEqual(self.call(*args, "--out", self.out)["status"], "drafted")
        first = self.out.read_bytes()
        self.assertIn(b"Fresh details", first)
        self.call(*args, "--out", self.out, error=True)
        self.assertEqual(self.out.read_bytes(), first)

    def test_read_only_selected_files(self):
        for name in ("raw", ".gbrain", ".git", ".obsidian"):
            (self.root / name).mkdir()
            (self.root / name / "secret").write_bytes(b"hidden")
        (self.root / "private.md").write_bytes(b"hidden")
        opened = Path.open

        def guarded(path, *args, **kwargs):
            if path.is_relative_to(self.root):
                self.assertEqual(path, self.page)
            return opened(path, *args, **kwargs)

        with patch.object(Path, "open", guarded), patch("os.scandir", side_effect=AssertionError):
            first = self.call(*self.create)
            self.assertEqual(first["status"], "preview")
            self.assertEqual(first, self.call(*self.create))
            self.assertFalse((self.root / "文档").exists())
            self.call(*self.change[:-2], error=True)
            self.call(*self.create, "--new-wiki", error=True)
            self.call(*self.change[:11], "--new-wiki", "--backup-dir", self.backup, error=True)
            self.call(*self.create, "--source=demo", error="duplicate_option")
            for target in ("../a.md", ".git/a.md", "raw/a.md", "attachments/a.md", "a.jpg"):
                self.call(*self.write, target, *self.create[9:], error=True)
            for target in ("É.md", "e\u0301.md"):
                self.call(*self.write, target, *self.create[9:], error="path_collision")
            self.call(*self.write, self.page.name, *self.create[9:], error="target_exists")
            self.call(*self.write, "private.md", *self.change[9:], error=True)
            self.pages.write_bytes(b"raw/x.md")
            self.call(*self.create, error=True)

    def test_unsafe_paths(self):
        token = "_gho_" + "x" * 21
        result = self.call(*self.write, token + ".md", *self.create[9:], error=True)
        self.assertNotIn(token, str(result))
        for dest in (self.root / "list", self.pages, ROOT / "list", self.lab / ".ssh/key",
                     Path("//invalid.example/share/out")):
            self.call(*self.create, "--allowlist-out", dest, error=True)
        (self.backup / ".git").mkdir()
        self.call(*self.change, error=True)
        with patch.object(files, "path_too_long", return_value=True):
            self.call(*self.create, error="path_too_long")
        junction(self.backup, self.root / "文档")
        self.call(*self.create, error=True)
        os.link(self.page, self.lab / "alias")
        self.call(*self.change[:-1], self.lab / "other", error=True)
        self.call(*self.write, "other.md", *self.create[9:], error=True)

    @unittest.skipUnless(os.name == "nt", "Windows case aliases")
    def test_create_requires_existing_parent_spelling(self):
        (self.root / "Docs").mkdir()
        self.call(*self.write, "docs/sub/a.md", *self.create[9:], error="path_alias")
        self.assertFalse((self.root / "Docs/sub").exists())
        (self.root / "Docs" / "Sub").mkdir()
        self.call(*self.write, "Docs/sub/deep/a.md", *self.create[9:], error="path_alias")
        self.assertFalse((self.root / "Docs/Sub/deep").exists())
        (self.root / "plain").write_bytes(b"file")
        self.call(*self.write, "plain/a.md", *self.create[9:], error="unsafe_path")

    def test_capacity_before_publication(self):
        with patch.dict(files.V1_LIMITS, markdown=(1, 512, 512)):
            self.call(*self.create, error=True)
        with patch.dict(files.V1_LIMITS, markdown=(2, 512, len(self.raw) + len(self.old) - 1)):
            self.call(*self.create, error=True)
            self.call(*self.change)
        self.draft.write_bytes(b"x" * (512 * 1024 + 1))
        self.call(*self.change, error=True)

    def test_digest_binds_all_inputs(self):
        args = self.confirm(self.change)
        other = self.lab / "other"
        other.mkdir()
        self.call(*self.change[:-1], other, *args[-2:], error="preview_changed")
        for path in (self.pages, self.page, self.draft):
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            self.call(*args, error="preview_changed")
            path.write_bytes(original)
            args = self.confirm(self.change)
        self.assertEqual(list(self.backup.iterdir()), [])
        self.assertEqual(self.page.read_bytes(), self.old)

    def test_warning_confirmation(self):
        self.call(*self.create, "--accept-warnings", error=True)
        self.call(*self.confirm(self.create), "--accept-warnings", error="remove_accept_warnings")
        self.draft.write_bytes(self.raw + b"[Example](https://example.org)\n")
        args = self.confirm(self.create)
        self.call(*args, error="accept_warnings_required")
        self.call(*args, "--accept-warnings")
        self.assertEqual((self.root / "文档/a.md").read_bytes(), self.draft.read_bytes())

    def test_first_page_and_sorted_new_list(self):
        args = [*self.write, "aaa.md", "--mode", "create", "--new-wiki", "--allowlist-out", self.out]
        self.call(*self.confirm(args))
        self.assertEqual(files.load_allowlist(self.out), ["aaa.md"])
        dest = self.lab / "pages2"
        args = [*self.write, "bbb.md", *self.create[9:], "--allowlist-out", dest]
        self.call(*self.confirm(args))
        self.assertEqual(files.load_allowlist(dest), ["bbb.md", self.page.name])
        self.assertEqual(self.pages.read_bytes(), self.page.name.encode())

    def test_create_list_failure_never_removes_foreign_file(self):
        args = self.confirm([*self.create, "--allowlist-out", self.out])
        publish = update._publish_new
        target = self.root / "文档/a.md"

        def fail_list(stage, path):
            if path == self.out:
                if interfere:
                    target.write_bytes(b"raced")
                raise PermissionError
            publish(stage, path)

        with patch.object(update, "_publish_new", fail_list):
            interfere = False
            self.call(*args, error=True)
            self.assertEqual(list(self.root.iterdir()), [self.page])
            self.assertFalse(self.out.exists())
            interfere = True
            self.call(*args, error="verify_target")
        self.assertEqual(target.read_bytes(), b"raced")

    def test_create_list_readback_failure_cleans_verified_or_reports_both(self):
        args = self.confirm([*self.create, "--allowlist-out", self.out])
        target = self.root / "文档/a.md"
        original_read = update.read
        calls = []

        def fail_once(path, limit):
            if path == self.out:
                calls.append(path)
                if len(calls) == 1:
                    raise PermissionError
            return original_read(path, limit)

        with patch.object(update, "read", fail_once):
            self.call(*args, error="verify_target")
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.iterdir()), [self.page])

        def tamper_and_fail(path, limit):
            if path == self.out:
                path.write_bytes(b"tampered\n")
                return original_read(path, limit)
            return original_read(path, limit)

        with patch.object(update, "read", tamper_and_fail):
            report = self.call(*args, error="verify_target")
        self.assertEqual(report["target_path"], "文档/a.md")
        self.assertEqual(report["allowlist_out"], str(self.out))
        self.assertEqual(self.out.read_bytes(), b"tampered\n")
        self.assertEqual(target.read_bytes(), self.raw)

    def test_failed_backup_and_failed_replace(self):
        args = self.confirm(self.change)
        with patch("os.fsync", side_effect=OSError):
            self.call(*args, error=True)
        self.assertEqual(self.page.read_bytes(), self.old)
        with patch("os.replace", side_effect=PermissionError):
            result = self.call(*args, error="write_failed_previous_preserved")
        snapshot = Path(result["backup_snapshot"])
        self.assertEqual((snapshot / "previous.md").read_bytes(), self.old)
        self.assertEqual(self.page.read_bytes(), self.old)
        self.assertEqual(list(self.root.iterdir()), [self.page])

    def test_backup_rechecked_before_replacing_target(self):
        args = self.confirm(self.change)
        publish = update._publish_new

        def change_backup(stage, path):
            publish(stage, path)
            if path.name == "rollback.json":
                (path.parent / "previous.md").write_bytes(b"tampered")

        with patch.object(update, "_publish_new", change_backup):
            self.call(*args, error=True)
        self.assertEqual(self.page.read_bytes(), self.old)

    def test_failed_cleanup_identifies_residual_stage(self):
        args = self.confirm(self.change)
        unlink = Path.unlink

        def busy(path, **kwargs):
            if path.parent == self.root:
                raise PermissionError
            unlink(path, **kwargs)

        with patch("os.replace", side_effect=PermissionError), patch.object(Path, "unlink", busy):
            result = self.call(*args, error="verify_stage")
        self.assertEqual(Path(result["stage"]).parent, self.root)
        self.assertEqual(Path(result["stage"]).read_bytes(), self.raw)
        self.assertEqual(self.page.read_bytes(), self.old)

    def test_does_not_remove_replaced_stage(self):
        args = self.confirm(self.change)

        def swap(stage, path):
            stage.rename(self.lab / "displaced")
            stage.write_bytes(b"foreign")
            raise PermissionError

        with patch("os.replace", swap):
            report = self.call(*args, error="verify_stage")
        self.assertEqual(Path(report["stage"]).read_bytes(), b"foreign")
        self.assertEqual(self.page.read_bytes(), self.old)

    def test_one_retry_and_read_back(self):
        args = self.confirm(self.change)
        replace = os.replace

        def busy(stage, dest):
            if not retried:
                retried.append(True)
                error = PermissionError()
                error.winerror = 5
                raise error
            replace(stage, dest)

        retried = []
        with patch("os.replace", busy):
            self.call(*args)
        self.assertEqual(self.page.read_bytes(), self.raw)

    def test_retry_rechecks_page(self):
        args = self.confirm(self.change)
        replace = os.replace

        def busy(stage, dest):
            if self.page.read_bytes() == self.old:
                self.page.write_bytes(b"external edit")
                error = PermissionError()
                error.winerror = 32
                raise error
            replace(stage, dest)

        with patch("os.replace", busy):
            self.call(*args, error=True)
        self.assertEqual(self.page.read_bytes(), b"external edit")
        self.assertEqual(list(self.root.iterdir()), [self.page])

    def test_two_writers(self):
        args = self.confirm(self.change)

        def worker(_):
            result = subprocess.run([sys.executable, "-IB", "-X", "utf8", UPDATE_CLI, *args],
                                    capture_output=True, timeout=60)
            self.assertEqual(result.stderr, b"")
            return json.loads(result.stdout).get("status")

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(worker, range(2)), ["written", None])
        self.assertEqual(self.page.read_bytes(), self.raw)
        self.assertEqual(len(list(self.backup.iterdir())), 1)

    def test_rollback_tamper_wrong_source_wrong_wiki_and_concurrent_change(self):
        result = self.call(*self.confirm(self.change))
        self.assertTrue(result["next_steps"])
        snapshot = Path(result["backup_snapshot"])
        self.assertEqual(snapshot.parent, self.backup)
        self.assertEqual((snapshot / "previous.md").read_bytes(), self.old)
        args = ["rollback", *self.base, "--backup-snapshot", snapshot]
        self.call("rollback", "--source", "other", *args[3:], error=True)
        clone = self.lab / "clone"
        clone.mkdir()
        (clone / self.page.name).write_bytes(self.raw)
        self.call(*args[:4], clone, *args[5:], error=True)
        manifest = snapshot / "rollback.json"
        raw = manifest.read_bytes()
        alias = self.root / "alias.md"
        alias.write_bytes(self.raw)
        manifest.write_bytes(files.encode(dict(json.loads(raw), target_path=alias.name)))
        self.call(*args, error=True)
        manifest.write_bytes(raw)
        alias.unlink()
        for name in ("previous.md", "rollback.json"):
            path = snapshot / name
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            self.call(*args, error=True)
            path.write_bytes(original)
        approved = self.confirm(args)
        self.page.write_bytes(self.raw + b"\n")
        self.call(*approved, error="preview_changed")
        self.assertEqual(self.page.read_bytes(), self.raw + b"\n")
        self.page.write_bytes(self.raw)
        restored = self.call(*self.confirm(args))
        self.assertEqual(restored["status"], "rolled_back")
        self.assertEqual(self.page.read_bytes(), self.old)
        self.assertEqual(list(self.root.iterdir()), [self.page])
        self.assertEqual((snapshot / "previous.md").read_bytes(), self.old)
