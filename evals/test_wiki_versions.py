from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from test_files import junction

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "adapters/wiki_versions.py"

sys.path.insert(0, str(ROOT))
from adapters import wiki_versions as versions
from adapters import wiki_version_files as files


class Versions(unittest.TestCase):
    def setUp(self):
        temp = os.environ.get("EXOCORTEX_EVAL_OUTSIDE", ROOT.parent)
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir=temp))).resolve()
        self.wiki = self.home / "原库"
        self.repo = self.home / "history.git"
        self.dest = self.home / "恢复"
        self.dest.mkdir()
        self.wiki.mkdir()
        self.page = self.wiki / "首页.md"
        self.page.write_bytes(b"\xef\xbb\xbf# Home\r\n")
        self.pages = self.home / "pages"
        self.pages.write_text(self.page.name, encoding="utf-8")
        self.save = ["save", "--source", "demo", "--wiki-root", self.wiki,
                     "--repo", self.repo, "--allowlist", self.pages]

    def cli(self, *args, ok=True):
        with patch.object(versions, "emit") as emit:
            versions.main(list(map(str, args)))
        report, code = emit.call_args.args
        self.assertEqual((code, report["ok"]), (0 if ok else 1, ok), report)
        return report

    def external(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-IB", "-X", "utf8", CLI, *args],
                                capture_output=True, timeout=60)
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual((result.returncode, report["ok"]), (0 if ok else 1, ok), report)
        return report

    def test_preview(self):
        (self.wiki / "private.md").write_bytes(b"\xff")
        preview = self.external(*self.save)
        self.assertEqual(preview, self.cli(*self.save))
        self.assertFalse(self.repo.exists())
        raw = self.page.read_bytes()
        self.assertEqual(preview["files"], [dict(path=self.page.name, type="markdown",
                                                 bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())])
        self.assertIsNone(preview["base"])
        self.assertRegex(preview["digest"], "^[0-9a-f]{64}$")

    def test_unsafe_names_and_aliases(self):
        for files in [["../other.md"], ["raw/a.md"], ["aux.md"], ["NUL .md"], ["a*.md"],
                      ["a\\b.md"], ["Foo/a.md", "foo/b.md"], ["a.md", "A.md/b.md"],
                      ["é.md", "e\u0301.md"], ["longna~1.md"], ["a.md", "a.md"]]:
            with self.subTest(files=files):
                self.pages.write_text(json.dumps(files), encoding="utf8")
                self.cli(*self.save, ok=False)

    def test_roots(self):
        for path in [self.wiki / "x", ROOT / "x", self.home / ".gbrain" / "x",
                     self.home]:
            self.cli(*self.save[:6], path, *self.save[7:], ok=False)
        remote = Path("//invalid.example/share/x")
        original = Path.lstat

        def local_only(path):
            self.assertNotEqual(path.anchor, remote.anchor)
            return original(path)

        with patch.object(Path, "lstat", local_only):
            self.cli(*self.save[:6], remote, *self.save[7:], ok=False)
            self.cli(*self.save[:4], remote, *self.save[5:], ok=False)
        os.link(self.page, self.home / "alias")
        self.cli(*self.save, ok=False)

    def test_images_links_and_encoding(self):
        images = self.home / "images"
        image = self.wiki / "attachments" / "样 本.png"
        image.parent.mkdir()
        image.write_bytes(b"\x89PNG\r\n\x1a\nx")
        images.write_text("attachments/样 本.png", encoding="utf8")
        page = self.wiki / "文" / "正文.md"
        page.parent.mkdir()
        self.pages.write_text("首页.md\n文/正文.md", encoding="utf8")
        page.write_text("[p](../首页.md?x#页)\n![图][id]\n[id]: <../attachments/样%20本.png>\n"
                        "[外](//invalid.example/secret)", encoding="utf8")
        self.cli(*self.save, ok=False)
        args = [*self.save, "--images", images]
        view = self.cli(*args)
        self.assertEqual(view["warnings"], [dict(path="文/正文.md", code="external_url", count=1)])
        self.assertEqual(view["count"], 3)
        for data in [b"\xff\xd8\xff", b"bad", b"\0" * (10 * 1024 * 1024 + 1)]:
            image.write_bytes(data)
            self.cli(*args, ok=False)
        image.unlink()
        self.assertEqual(self.cli(*args, ok=False)["issues"][0]["code"], "missing")
        for name in ["raw/x.jpg", "attachments/../x.jpg", ".obsidian/x.jpg", "x.svg"]:
            images.write_text(name)
            self.cli(*args, ok=False)

    def test_sanitized_blockers(self):
        for text in ["![private][ref]", "[private][ref]", "![private][]",
                     "<https://private:fakepass@example.invalid/>",
                     "https://private:fakepass@example.invalid/",
                     "[x](https://private:fakepass@example.invalid/)",
                     "[x](https://example.invalid/{private})", "[x](private.md)", "[x](../private)", "[x](file:///private)",
                     "[x](%zzprivate)", "[x](%FFprivate)", "[x](%252e/private)",
                     "![x]({{private}})", "<img src='private'>", "![[private]]",
                     "password=private008", "[private]: /foo", "[a](//x) [b](private)"]:
            self.page.write_text(text, encoding="utf8")
            report = self.cli(*self.save, ok=False)
            self.assertNotIn("private", json.dumps(report))
            self.assertTrue(report["issues"])

    def commit(self, *extra):
        args = [*self.save, *extra]
        preview = self.cli(*args)
        return self.cli(*args, "--approve", preview["digest"])["commit"]

    def test_warning_matrix(self):
        flag = "--accept-warnings"
        digest = self.cli(*self.save)["digest"]
        self.cli(*self.save, "--approve", digest, flag, ok=False)
        self.page.write_text("[x](https://invalid.example/secret)")
        digest = self.cli(*self.save)["digest"]
        self.cli(*self.save, flag, ok=False)
        self.cli(*self.save, "--approve", digest, ok=False)
        self.page.write_text("[x](https://invalid.example/y)")
        self.cli(*self.save, "--approve", digest, flag, ok=False)
        self.assertFalse(self.repo.exists())
        digest = self.cli(*self.save)["digest"]
        with patch("time.time", return_value=0):
            self.cli(*self.save, "--approve", digest, flag)

    def test_acceptance_never_releases_blockers(self):
        safe = "[link](https://example.invalid/private)"
        self.page.write_text(safe)
        approval = self.external(*self.save)["digest"]
        for blocked in ("password=private-1234", "[secret](private.md)"):
            self.page.write_text(safe + "\n" + blocked)
            reply = self.external(*self.save, "--approve", approval, "--accept-warnings", ok=False)
            self.assertEqual(reply["error"], "blocked")
            self.assertNotIn("private", json.dumps(reply))
            self.assertFalse(self.repo.exists())

    def test_race_and_unchanged(self):
        for content in ("first", "second"):
            self.page.write_text(content)
            args = [*self.save, "--approve", self.cli(*self.save)["digest"]]
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda _: subprocess.run(
                    [sys.executable, "-IB", "-X", "utf8", CLI, *args], capture_output=True, timeout=90
                ), range(2)))
            self.assertEqual(sorted(r.returncode for r in results), [0, 1], results)
            commit = next(json.loads(r.stdout)["commit"] for r in results if not r.returncode)
            self.assertEqual(self.commit(), commit)
            self.cli(*args, ok=False)

    def test_unchanged_must_still_be_recoverable(self):
        commit = self.commit()
        digest = self.cli(*self.save)["digest"]
        blob = versions.git.git(self.repo, "rev-parse", f"{commit}:files/{self.page.name}")
        path = self.repo / "objects" / blob[:2] / blob[2:]
        os.chmod(path, 0o600)
        path.write_bytes(b"corrupt")
        self.cli(*self.save, "--approve", digest, ok=False)
        self.cli(*self.restore(commit), ok=False)

    def test_replaced_repository_does_not_receive_commit(self):
        original = self.commit()
        self.page.write_text("next")
        digest = self.cli(*self.save)["digest"]
        git = versions.git.git

        def swap(repo, command, *args, **kwargs):
            result = git(repo, command, *args, **kwargs)
            if command == "commit-tree":
                old = repo.rename(self.home / "prior")
                shutil.copytree(old, repo)
            return result

        with patch.object(versions.git, "git", swap):
            self.cli(*self.save, "--approve", digest, ok=False)
        self.assertEqual(versions.git.head(self.repo), original)

    def test_approval_checks_bytes_even_if_size_and_mtime_match(self):
        original = self.commit()
        self.page.write_bytes(b"version A")
        digest = self.cli(*self.save)["digest"]
        info = self.page.stat()
        self.page.write_bytes(b"version B")
        os.utime(self.page, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.page.stat().st_mtime_ns, info.st_mtime_ns)
        denied = self.cli(*self.save, "--approve", digest, ok=False)
        self.assertEqual(denied["error"], "preview_changed")
        self.assertEqual(versions.git.head(self.repo), original)

    def test_failure_before_first_publish_and_before_ref_update(self):
        preview = self.cli(*self.save)
        with patch.object(versions, "publish", side_effect=OSError):
            self.cli(*self.save, "--approve", preview["digest"], ok=False)
        self.assertFalse(self.repo.exists())
        self.assertFalse(list(self.home.glob(".wiki-*")))
        first = self.commit()
        raw = self.page.read_bytes()
        self.page.write_text("next")
        approval = self.cli(*self.save)["digest"]
        git = versions.git.git

        def fail_update(repo, command, *args, **kwargs):
            if command == "update-ref":
                raise OSError("interrupted")
            return git(repo, command, *args, **kwargs)

        with patch.object(versions.git, "git", fail_update):
            failure = self.cli(*self.save, "--approve", approval, ok=False)
        self.assertEqual(failure["state"], "unchanged")
        self.assertEqual(versions.git.head(self.repo), first)
        self.cli(*self.restore(failure["commit"]), ok=False)
        args = self.restore(first)
        self.cli(*args, "--approve", self.cli(*args)["digest"])
        self.assertEqual((self.dest / first / self.page.name).read_bytes(), raw)
        self.assertNotEqual(self.commit(), first)

    def test_removed_and_readded_page_is_new(self):
        (self.wiki / "b.md").write_bytes(b"b")
        both = self.page.name + "\nb.md"
        self.pages.write_text(both, encoding="utf8")
        first = self.commit()
        self.pages.write_text(self.page.name, encoding="utf8")
        remove = self.home / "removed"
        remove.write_text("b.md")
        second = self.commit("--remove", remove)
        self.assertEqual(self.cli(*self.restore(second))["count"], 1)
        self.pages.write_text(both, encoding="utf8")
        restored = self.cli(*self.save)
        self.assertEqual(restored["changes"]["added"], ["b.md"])
        third = self.commit()
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual(self.commit(), third)

    def test_unrepresentable_component(self):
        with self.assertRaises(files.Refused):
            files.validate_names(["a" * 253 + ".md"])

    @unittest.skipUnless(os.name == "nt", "Windows path budget")
    def test_restore_checks_actual_delivery_path_before_writing(self):
        length = 260 - len(str(self.dest / ("a" * 40) / ".md"))
        name = "x" * length + ".md"
        self.page.rename(self.wiki / name)
        self.pages.write_text(name)
        commit = self.commit()
        with patch("ctypes.windll.ntdll.RtlAreLongPathsEnabled", return_value=False, create=True):
            failure = self.cli(*self.restore(commit), ok=False)
        self.assertEqual(failure["issues"][0]["path"], name)
        self.assertFalse(list(self.dest.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows path budget")
    def test_first_save_rejects_unreadable_git_object_paths(self):
        repo = self.home / ("x" * (212 - len(str(self.home))))
        with patch("ctypes.windll.ntdll.RtlAreLongPathsEnabled", return_value=False, create=True):
            failure = self.cli(*self.save[:6], repo, *self.save[7:], ok=False)
        self.assertEqual(failure["error"], "repository_path_too_long")
        self.assertFalse(repo.exists())

    def test_capacity_diagnostics(self):
        for suffix, limit, code in ((".md", 512 * 1024, "markdown_size"),
                                    (".png", 10 * 1024 * 1024, "image_size")):
            (self.wiki / ("huge" + suffix)).write_bytes(b"x" * (limit + 1))
            extra = self.home / "large"
            extra.write_text("huge" + suffix)
            args = [*self.save[:-1], extra] if suffix == ".md" else [*self.save, "--images", extra]
            self.assertEqual(self.cli(*args, ok=False)["issues"][0]["code"], code)

    def test_closed_repo(self):
        commit = self.commit()
        self.page.write_text("next")
        digest = self.cli(*self.save)["digest"]
        for path in ("config", "objects/info/alternates", "objects/pack/x.promisor",
                     "refs/tags/other", "commondir", "hooks/reference-transaction"):
            file = self.repo / path
            file.parent.mkdir(parents=True, exist_ok=True)
            original = file.read_bytes() if file.exists() else None
            file.write_bytes(b"[remote \"x\"]\nurl=https://invalid.example\n")
            with patch("subprocess.run", side_effect=AssertionError("Git invoked")):
                self.cli(*self.save, "--approve", digest, ok=False)
            if original is None:
                file.unlink()
                if path.startswith("hooks/"):
                    file.parent.rmdir()
            else:
                file.write_bytes(original)
        self.assertEqual(self.cli(*self.save)["base"], commit)

    def test_git_path_cannot_alias_source(self):
        tools = self.wiki / "bin"
        tools.mkdir()
        (tools / ("git.exe" if os.name == "nt" else "git")).write_bytes(b"placeholder")
        alias = self.home / "alias"
        junction(tools, alias)
        with patch.dict(os.environ, PATH=str(alias)), self.assertRaises(files.Refused):
            versions.git.find_git(self.repo, self.wiki)

    def test_rename_and_remove(self):
        old = self.commit()
        self.pages.write_text("new.md")
        (self.wiki / "new.md").write_text("new")
        self.page.write_bytes(b"\xff")
        missing = self.cli(*self.save, ok=False)
        self.assertEqual(missing["removed"], [self.page.name])
        remove = self.home / "remove"
        remove.write_text("extra.md")
        self.cli(*self.save, "--remove", remove, ok=False)
        remove.write_text(self.page.name, encoding="utf8")
        new = self.commit("--remove", remove)
        self.assertNotEqual(old, new)
        self.assertTrue(self.page.exists())

    def test_removing_a_referenced_image_blocks_save(self):
        images = self.home / "images"
        images.write_text("photo.jpg")
        (self.wiki / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0")
        self.page.write_text("![image](photo.jpg)")
        first = self.commit("--images", images)
        report = self.cli(*self.save, "--remove", images, ok=False)
        self.assertEqual(report["issues"][0]["code"], "unapproved")
        self.assertEqual(versions.git.head(self.repo), first)

    def test_detritus_and_bad_identity(self):
        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=0o100644, st_nlink=0, st_ino=1)):
            with self.assertRaises(files.Refused):
                files.regular(self.page)
        with patch("subprocess.run", side_effect=AssertionError("not dedicated")):
            self.repo.mkdir()
            self.cli(*self.save, ok=False)

    def restore(self, commit):
        return ["restore", "--source", "demo", "--repo", self.repo,
                "--commit", commit, "--dest", self.dest]

    def test_restore_approval(self):
        first = self.commit()
        restore = self.restore(first)
        digest = self.cli(*restore)["digest"]
        self.assertFalse(list(self.dest.iterdir()))
        self.cli(*self.save, "--approve", digest, ok=False)
        self.cli(*restore, "--approve", digest, "--accept-warnings", ok=False)
        self.cli(*restore, "--approve", self.cli(*self.save)["digest"], ok=False)
        self.dest.rename(self.home / "old")
        self.dest.mkdir()
        self.cli(*restore, "--approve", digest, ok=False)
        (self.dest / "unrelated").write_text("keep")
        self.cli(*restore, ok=False)

    def test_wrong_source_and_unreachable_commit(self):
        first = self.commit()
        self.page.write_text("next")
        second = self.commit()
        args = self.restore(first)
        self.cli(*args[:2], "other", *args[3:], ok=False)
        (self.repo / "refs/heads/wiki").write_bytes(first.encode() + b"\n")
        for oid in [first[:8], "HEAD", second, "0" * 40]:
            self.cli(*self.restore(oid), ok=False)
        self.cli(*args)

    def test_failure_and_occupied_target(self):
        args = self.restore(self.commit())
        digest = self.cli(*args)["digest"]
        with patch.object(versions, "publish", side_effect=FileExistsError):
            self.cli(*args, "--approve", digest, ok=False)
        self.assertFalse(list(self.dest.iterdir()))
        with patch.object(versions, "publish", side_effect=FileExistsError), \
                patch("shutil.rmtree", side_effect=OSError):
            failure = self.cli(*args, "--approve", digest, ok=False)
        self.assertTrue(Path(failure["stage"]).is_dir())
        self.assertFalse(list(self.dest.iterdir()))

    def test_failure_during_write_and_sibling_created_during_verification(self):
        (self.wiki / "a.md").write_bytes(b"new")
        self.pages.write_text("a.md\n" + self.page.name, encoding="utf8")
        args = self.restore(self.commit())
        approval = self.cli(*args)["digest"]
        original = Path.open

        def fail_second(path, mode="r", *a, **kw):
            if mode == "xb" and path.name == self.page.name:
                raise OSError("synthetic write failure")
            return original(path, mode, *a, **kw)

        with patch.object(Path, "open", fail_second):
            self.cli(*args, "--approve", approval, ok=False)
        self.assertFalse(list(self.dest.iterdir()))
        self.assertFalse(list(self.home.glob(".wiki-*")))
        read = files.read_local

        def occupy(root, name, limit):
            (self.dest / "unrelated").write_bytes(b"keep")
            return read(root, name, limit)

        with patch.object(files, "read_local", occupy):
            self.cli(*args, "--approve", approval, ok=False)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / "unrelated"])
        self.assertFalse(list(self.home.glob(".wiki-*")))

    def test_reparse_and_ancestor(self):
        shortcut = self.wiki / "sub"
        junction(self.dest, shortcut)
        (self.dest / "x.md").write_text("x")
        self.pages.write_text("sub/x.md")
        self.cli(*self.save, ok=False)
        self.pages.write_text(self.page.name, encoding="utf8")
        (self.home / ".git").mkdir()
        self.cli(*self.save, ok=False)

    def test_file_spelling(self):
        (self.wiki / "B.md").write_text("live")
        self.pages.write_text("b.md")
        self.cli(*self.save, ok=False)

    def test_unknown_commit_content(self):
        commit = self.commit()
        git = versions.git
        tree = git.history(self.repo, commit, commit)
        objects = git.tree(self.repo, tree, 2)
        version, data = git.read_version(self.repo, commit, commit, "demo")
        for changed in [dict(format=2), dict(limits=0), dict(files=[]),
                        dict(files=[dict(version["files"][0], sha256="0" * 64)]),
                        dict(files=[dict(version["files"][0], path="../x.md")])]:
            raw = files.encode(version | changed)
            oid = git.git(self.repo, "hash-object", "--stdin", "-w", data=raw)
            self.inject(f"100644 blob {oid}\tmanifest.json\n040000 tree {objects['files'][1]}\tfiles\n")
        prefix = f"100644 blob {objects['manifest.json'][1]}\tmanifest.json\n"
        for extra in ["100644 blob", "120000 blob"]:
            self.inject(prefix + f"040000 tree {objects['files'][1]}\tfiles\n"
                        + f"{extra} {objects['manifest.json'][1]}\textra\n")
        oid = next(iter(git.tree(self.repo, objects["files"][1], 2).values()))[1]
        path = self.repo / "objects" / oid[:2] / oid[2:]
        (self.repo / "refs/heads/wiki").write_bytes(commit.encode() + b"\n")
        os.chmod(path, 0o600)
        path.write_bytes(zlib.compress(b"blob 600000\0" + b"a" * 600000))
        self.cli(*self.restore(commit), ok=False)

    def inject(self, rows):
        git = versions.git.git
        root = git(self.repo, "mktree", data=rows.encode())
        oid = git(self.repo, "commit-tree", root, data=b"bad\n")
        (self.repo / "refs/heads/wiki").write_bytes(oid.encode() + b"\n")
        self.cli(*self.restore(oid), ok=False)

    def test_wrong_references_and_expected_approval(self):
        self.cli(*self.save, "--source", "other", ok=False)
        self.cli(*self.save, "--approve", "a", "--approve=b", ok=False)
        self.cli(*self.save, "--accept-warnings", ok=False)
        digest = self.cli(*self.save)["digest"]
        self.cli(*self.save[:6], self.home / "wrong", *self.save[7:], "--approve", digest, ok=False)
        self.page.write_text("new")
        self.cli(*self.save, "--approve", digest, ok=False)

    def test_interruption_after_update(self):
        first = self.commit()
        self.page.write_text("next")
        digest = self.cli(*self.save)["digest"]
        original = versions.git.git

        def delayed(repo, command, *args, **kwargs):
            result = original(repo, command, *args, **kwargs)
            if command == "update-ref":
                raise KeyboardInterrupt
            return result

        with patch.object(versions.git, "git", delayed):
            report = self.cli(*self.save, "--approve", digest, ok=False)
        self.assertEqual(report["error"], "verify_repository")
        self.assertNotEqual(first, report["commit"])
        self.assertEqual(report["commit"], self.cli(*self.save)["base"])
        self.cli(*self.save, "--approve", digest, ok=False)

    def test_staging_extras(self):
        args = self.restore(self.commit())
        digest = self.cli(*args)["digest"]
        original = files.read_local

        def inject_extra(root, name, limit):
            (root / "unexpected").write_bytes(b"x")
            return original(root, name, limit)

        with patch.object(files, "read_local", inject_extra):
            self.cli(*args, "--approve", digest, ok=False)
        self.assertFalse(list(self.dest.iterdir()))

    def test_staging_replaced(self):
        args = self.restore(self.commit())
        digest = self.cli(*args)["digest"]
        original = files.read_local

        def swap(root, name, limit):
            raw = original(root, name, limit)
            root.rename(self.home / "stage-old")
            root.mkdir()
            (root / name).write_bytes(raw)
            return raw

        with patch.object(files, "read_local", swap):
            failure = self.cli(*args, "--approve", digest, ok=False)
        self.assertTrue((Path(failure["stage"]) / self.page.name).exists())
        self.assertFalse(list(self.dest.iterdir()))

    def test_immutable_input(self):
        preview = self.cli(*self.save)
        original = versions.git.append
        expected = self.page.read_bytes()

        def replace(*args):
            self.page.write_text("unapproved")
            return original(*args)

        with patch.object(versions.git, "append", replace):
            commit = self.cli(*self.save, "--approve", preview["digest"])["commit"]
        args = self.restore(commit)
        self.cli(*args, "--approve", self.cli(*args)["digest"])
        self.assertEqual((self.dest / commit / self.page.name).read_bytes(), expected)

    def test_no_probe_or_revoked_read(self):
        self.page.write_text("[x](private.md)", encoding="utf8")
        original = Path.lstat

        def guard(path):
            self.assertNotEqual(path.name, "private.md")
            return original(path)

        with patch.object(Path, "lstat", guard):
            self.cli(*self.save, ok=False)
        self.page.write_text("allowed")
        self.commit()
        self.pages.write_text("other.md")
        (self.wiki / "other.md").write_text("new")
        retired = self.home / "retired"
        retired.write_text(self.page.name, encoding="utf8")
        raw = self.page.read_bytes()
        oid = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        denied = [self.page, self.repo / "objects" / oid[:2] / oid[2:]]
        original_open = Path.open

        def read(path, *args, **kwargs):
            self.assertNotIn(path, denied)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", read):
            self.commit("--remove", retired)

    def test_exclusive_delivery(self):
        args = self.restore(self.commit())
        digest = self.cli(*args)["digest"]
        original = versions.publish

        def occupy(stage, dest):
            dest.mkdir()
            original(stage, dest)

        with patch.object(versions, "publish", occupy):
            self.cli(*args, "--approve", digest, ok=False)
        self.assertEqual(list(next(self.dest.iterdir()).iterdir()), [])

    def test_explicit_images_only(self):
        self.page.write_text("![diagram](<file name.JPG>)")
        name = "file name.JPG"
        (self.wiki / name).write_bytes(b"\xff\xd8\xff\xe0")
        images = self.home / "images"
        images.write_text(name)
        args = [*self.save, "--images", images]
        self.cli(*args)
        self.pages.write_text(name)
        self.cli(*self.save, ok=False)
        self.pages.write_text(self.page.name, encoding="utf8")
        self.page.write_text("![diagram](file%20name.JPG)")
        images.write_text("raw/diagram.png")
        self.cli(*args, ok=False)

    def test_reserved_source_and_secret_path(self):
        self.cli(*self.save[:2], "default", *self.save[3:], ok=False)
        token = "sk-" + "x" * 20
        self.cli(*self.save[:2], token, *self.save[3:], ok=False)
        name = token + ".md"
        (self.wiki / name).write_text("private")
        self.pages.write_text(name)
        self.assertNotIn(token, json.dumps(self.external(*self.save, ok=False)))

    def test_reference_ambiguity(self):
        for text in ["[foo](a%2Fb.md)", "[foo](../a)", "[foo][id]\n[id]:",
                     "![foo]", "<script src='x'>", "[a](//x:private@invalid.test)"]:
            self.page.write_text(text)
            self.cli(*self.save, ok=False)

    def test_original_destination(self):
        commit = self.commit()
        dest = self.wiki / "empty"
        dest.mkdir()
        self.cli(*self.restore(commit)[:-1], dest, ok=False)
        self.wiki.rename(self.home / "moved")
        self.cli(*self.restore(commit)[:-1], self.home / "moved/empty", ok=False)
