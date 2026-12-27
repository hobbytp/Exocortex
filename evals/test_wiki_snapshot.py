"""Offline and WSL integration tests for read-only local Wiki snapshot freezing."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "evals"), str(ROOT / "tools")]

from test_files import junction
from exo import wiki_guest, wiki_runtime, wiki_snapshot


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot_tree_state(root: Path) -> dict[str, tuple[int, str]]:
    state = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            state[path.relative_to(root).as_posix()] = (len(data), _sha256_bytes(data))
    return state


class DeriveSlugTests(unittest.TestCase):
    def test_valid_paths_and_unicode(self):
        cases = [
            ("concepts/sd-wan-architecture.md", "concepts/sd-wan-architecture"),
            ("concepts/01.概览 v2.md", "concepts/01-概览-v2"),
            ("README.md", "README"),
            ("概念/SD-WAN 架构 1.0.md", "概念/SD-WAN-架构-1-0"),
            ("a/b/c_d-e.md", "a/b/c_d-e"),
            ("concepts/Active & Passive (v1.2).md", "concepts/Active-Passive-v1-2"),
            ("concepts/--leading-and-trailing--.md", "concepts/leading-and-trailing"),
            ("docs/UPPER.MD", "docs/UPPER"),
        ]
        for rel, expected in cases:
            with self.subTest(rel=rel):
                self.assertEqual(wiki_snapshot.derive_slug(rel), expected)

    def test_invalid_paths_rejected(self):
        bad_paths = [
            "",
            "   ",
            " concepts/a.md",
            "concepts/a.md ",
            ".md",
            "..md",
            "concepts/.md",
            "concepts/---.md",
            "concepts/....md",
            "../escape.md",
            "./local.md",
            "concepts/../other.md",
            "/abs/path.md",
            "concepts/a.md/",
            "concepts//a.md",
            r"concepts\a.md",
            "C:/concepts/a.md",
            "concepts/a:stream.md",
            "concepts/a.txt",
            "concepts/a.mdx",
            "concepts/a\nb.md",
        ]
        for bad in bad_paths:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                wiki_snapshot.derive_slug(bad)


class InspectAllowlistTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-snap-"))).resolve()
        self.wiki = self.folder / "wiki"
        self.wiki.mkdir()
        (self.wiki / "concepts").mkdir()

    def write_doc(self, rel: str, content: str | bytes) -> Path:
        target = self.wiki / Path(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_bytes(content.encode("utf-8"))
        return target

    def test_clean_allowlist_and_read_only(self):
        self.write_doc("concepts/01.概览 v2.md", "# 概览\n\n参考 [架构](./arch.md#sec) 说明。\n")
        self.write_doc("concepts/arch.md", "# Active/Active 组网\n\n纯技术说明。\n")
        before = _snapshot_tree_state(self.wiki)

        report = wiki_snapshot.inspect_allowlist(
            self.wiki,
            ["concepts/01.概览 v2.md", "concepts/arch.md"],
        )

        self.assertTrue(report["ok"])
        self.assertEqual(report["wiki_root"], str(self.wiki))
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual([p["slug"] for p in report["pages"]], ["concepts/01-概览-v2", "concepts/arch"])
        self.assertEqual(len(report["staged"]), 2)
        self.assertEqual(report["staged"][0]["slug"], "concepts/01-概览-v2")
        self.assertEqual(_snapshot_tree_state(self.wiki), before)

    def test_rejects_bad_wiki_root_and_allowlist_shapes(self):
        self.write_doc("concepts/a.md", "# A\n\nok\n")
        for bad_root in (Path("relative/wiki"), self.folder / "missing", self.wiki / "concepts" / "a.md"):
            with self.subTest(bad_root=bad_root), self.assertRaises(ValueError):
                wiki_snapshot.inspect_allowlist(bad_root, ["concepts/a.md"])

        linked_root = self.folder / "wiki-link"
        junction(self.wiki, linked_root)
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(linked_root, ["concepts/a.md"])

        for bad_allow in ([], "concepts/a.md", [123], [f"p{i}.md" for i in range(wiki_snapshot.MAX_PAGES + 1)]):
            with self.subTest(bad_allow=type(bad_allow)), self.assertRaises(ValueError):
                wiki_snapshot.inspect_allowlist(self.wiki, bad_allow)  # type: ignore[arg-type]

    def test_rejects_bad_paths_forbidden_dirs_and_duplicates(self):
        self.write_doc("concepts/a.md", "# A\n\nok\n")
        self.write_doc("concepts/a b.md", "# AB\n\nok\n")
        self.write_doc("concepts/a-b.md", "# A-B\n\nok\n")
        self.write_doc("concepts/note.txt", "plain text")
        for forbidden in ("raw", "RAW", "attachments", ".git", ".gbrain", ".obsidian", "node_modules"):
            self.write_doc(f"{forbidden}/secret.md", "# Secret\n\nno\n")

        bad_entries = [
            "",
            " concepts/a.md",
            "concepts/a.md ",
            "../outside.md",
            "./concepts/a.md",
            "concepts/../concepts/a.md",
            "/concepts/a.md",
            "concepts/a.md/",
            r"concepts\a.md",
            "C:/concepts/a.md",
            "concepts/a.md:ads",
            "concepts/note.txt",
            "concepts/missing.md",
            "raw/secret.md",
            "RAW/secret.md",
            "attachments/secret.md",
            ".git/secret.md",
            ".gbrain/secret.md",
            ".obsidian/secret.md",
            "node_modules/secret.md",
        ]
        for entry in bad_entries:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                wiki_snapshot.inspect_allowlist(self.wiki, [entry])

        # Duplicate normalized path
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/a.md", "concepts/a.md"])

        # Duplicate derived slug ("concepts/a b.md" and "concepts/a-b.md" both -> "concepts/a-b")
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/a b.md", "concepts/a-b.md"])

        if os.name == "nt":
            with self.assertRaises(ValueError):
                wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/nul.md"])

    def test_rejects_junctions_symlinks_and_hardlinks(self):
        outside = self.folder / "outside"
        outside.mkdir()
        outside_doc = outside / "leak.md"
        outside_doc.write_text("# Leak\n\ncontent\n", encoding="utf-8")

        # Directory junction inside wiki_root
        linked_dir = self.wiki / "linked"
        junction(outside, linked_dir)
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["linked/leak.md"])

        # Hard link inside wiki_root
        hard = self.wiki / "concepts" / "hard.md"
        os.link(outside_doc, hard)
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/hard.md"])

        # File symlink if permitted by OS policy
        sym = self.wiki / "concepts" / "sym.md"
        try:
            sym.symlink_to(outside_doc)
        except OSError:
            pass
        else:
            with self.assertRaises(ValueError):
                wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/sym.md"])

    def test_rejects_empty_file_oversized_file_and_batch_limit(self):
        self.write_doc("concepts/zero.md", b"")
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/zero.md"])

        self.write_doc("concepts/huge.md", b"a" * (wiki_snapshot.MAX_FILE_BYTES + 1))
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/huge.md"])

        # Each file is small enough, but together they exceed 10 MiB.
        batch = []
        chunk = b"# H\n\n" + (b"x" * (500 * 1024))
        for i in range(21):
            rel = f"concepts/p{i:02d}.md"
            self.write_doc(rel, chunk)
            batch.append(rel)
        with self.assertRaises(ValueError):
            wiki_snapshot.inspect_allowlist(self.wiki, batch)

    def test_hard_blockers_and_redacted_details(self):
        self.write_doc("concepts/nulbyte.md", b"# Nul\n\nabc\x00def\n")
        self.write_doc("concepts/badutf8.md", b"# Bad\n\n\xff\xfe\xfd")
        self.write_doc("concepts/blank.md", "   \n\t\r\n  ")
        self.write_doc("concepts/key.md", "# Key\n\n-----BEGIN RSA PRIVATE KEY-----\nabc\n")
        self.write_doc("concepts/cred1.md", "# Cred\n\napi_key: supersecretvalue123\n")
        self.write_doc("concepts/cred2.md", "# Tok\n\nToken sk-proj1234567890abcdef here\n")
        self.write_doc("concepts/cred3.md", "# GH\n\nToken ghp_1234567890abcdefghij here\n")
        self.write_doc("concepts/cred4.md", "# AWS\n\nKey AKIA1234567890ABCDEF here\n")

        secret_root = Path(r"Z:\corp-secret-vault") if os.name == "nt" else Path("/opt/corp-secret-vault")
        home_path = Path.home()
        self.write_doc("concepts/homepath.md", f"# Home\n\nSee {home_path.as_posix()}/private\n")
        self.write_doc("concepts/rootpath.md", f"# Root\n\nSee {secret_root}\\file.txt\n")
        if os.name == "nt":
            wsl_secret = "/mnt/z/corp-secret-vault"
        else:
            wsl_secret = str(secret_root)
        self.write_doc("concepts/wslpath.md", f"# WSL\n\nSee {wsl_secret}/sub\n")

        cases = [
            ("concepts/nulbyte.md", "binary_or_nul"),
            ("concepts/badutf8.md", "invalid_utf8"),
            ("concepts/blank.md", "empty_content"),
            ("concepts/key.md", "private_key"),
            ("concepts/cred1.md", "credential_pattern"),
            ("concepts/cred2.md", "credential_pattern"),
            ("concepts/cred3.md", "credential_pattern"),
            ("concepts/cred4.md", "credential_pattern"),
            ("concepts/homepath.md", "host_sensitive_path"),
            ("concepts/rootpath.md", "host_sensitive_path"),
            ("concepts/wslpath.md", "host_sensitive_path"),
        ]
        for rel, expected_code in cases:
            with self.subTest(rel=rel):
                report = wiki_snapshot.inspect_allowlist(
                    self.wiki,
                    [rel],
                    sensitive_roots=[secret_root],
                )
                self.assertFalse(report["ok"])
                self.assertEqual(report["staged"], [])
                codes = [b["code"] for b in report["blockers"]]
                self.assertIn(expected_code, codes)
                # Ensure sensitive values and paths are redacted in blocker details
                serialized = json.dumps(report["blockers"], ensure_ascii=False)
                for secret in (
                    "supersecretvalue123",
                    "sk-proj1234567890abcdef",
                    "ghp_1234567890abcdefghij",
                    "AKIA1234567890ABCDEF",
                    str(home_path),
                    home_path.as_posix(),
                    str(secret_root),
                    secret_root.as_posix(),
                    wsl_secret,
                ):
                    self.assertNotIn(secret, serialized)

    def test_json_credentials_in_markdown_are_blocked(self):
        for key in ("password", "secret", "secret_key", "api_key"):
            with self.subTest(key=key):
                example = json.dumps({key: "FAKE_JSON_CREDENTIAL"})
                self.write_doc("example.md", f"# Example\n\n```json\n{example}\n```\n")
                report = wiki_snapshot.inspect_allowlist(self.wiki, ["example.md"])
                self.assertFalse(report["ok"])
                self.assertEqual([b["code"] for b in report["blockers"]], ["credential_pattern"])
                self.assertEqual(report["staged"], [])
                self.assertNotIn("FAKE_JSON_CREDENTIAL", json.dumps(report))

    def test_host_sensitive_env_vars_blocked_and_word_boundary_no_false_positive(self):
        fake_bin = self.folder / "gbrain-bin"
        fake_bin.write_bytes(b"bin")
        self.write_doc("concepts/envleak.md", f"# Env\n\nBinary at {fake_bin}\n")
        self.write_doc("concepts/normal.md", "# Mask\n\nnetmask-1234567890abcdef0123 and task-1234567890abcdef0123\n")

        with patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}):
            leak_report = wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/envleak.md"])
            self.assertFalse(leak_report["ok"])
            self.assertIn("host_sensitive_path", [b["code"] for b in leak_report["blockers"]])
            self.assertNotIn(str(fake_bin), json.dumps(leak_report["blockers"], ensure_ascii=False))

            clean_report = wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/normal.md"])
            self.assertTrue(clean_report["ok"])
            self.assertEqual(clean_report["blockers"], [])

    def test_reviewable_warnings(self):
        self.write_doc(
            "concepts/warn.md",
            "# Active/Active 组网\n\n"
            "示例路径 `/root/sdwan.conf` 和 `C:\\Program Files\\tool`。\n"
            "参考 https://example.com/docs/bgp 。\n"
            "拓扑 ![topo](../attachments/topo.png) 与 [未获准](./other.md) 与 [已获准](./ok.md)。\n",
        )
        self.write_doc("concepts/ok.md", "# OK\n\nClean page.\n")

        report = wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/warn.md", "concepts/ok.md"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["blockers"], [])
        warn_codes = {w["code"] for w in report["warnings"] if w["relative_path"] == "concepts/warn.md"}
        self.assertEqual(warn_codes, {"generic_local_path", "external_url", "outside_link"})
        # Clean page has no warnings
        self.assertEqual([w for w in report["warnings"] if w["relative_path"] == "concepts/ok.md"], [])
        # Count the two unapproved targets without echoing any destination.
        outside_details = [w["detail"] for w in report["warnings"] if w["code"] == "outside_link"]
        self.assertEqual(outside_details, ["2 target(s) outside allowlist"])

    def test_mixed_case_urls_and_reference_definitions_require_review(self):
        self.write_doc(
            "concepts/guide.md",
            "[web](HtTpS://example.invalid/docs) [other][ref] [local][ok]\n\n"
            '[ref]: <../private/other page.md> "Example"\n'
            "[ok]: ./guide.md#local\n",
        )
        report = wiki_snapshot.inspect_allowlist(self.wiki, ["concepts/guide.md"])
        self.assertTrue(report["ok"])
        self.assertEqual(
            {w["code"]: w["detail"] for w in report["warnings"]},
            {"external_url": "1 external URL(s) detected", "outside_link": "1 target(s) outside allowlist"},
        )


class FreezeSnapshotOfflineTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-freeze-"))).resolve()
        self.wiki = self.folder / "wiki"
        self.wiki.mkdir()
        (self.wiki / "concepts").mkdir()
        self.snapshots = self.folder / "snapshots"
        self.snapshots.mkdir()
        self.catalog_out = self.folder / "catalog.json"

    def test_protected_or_existing_catalog_fails_before_build(self):
        (self.wiki / "page.md").write_text("# Page\n\nSample", encoding="utf-8")
        daily = self.folder / ".gbrain"
        daily.mkdir()
        self.catalog_out.write_bytes(b"preserve")
        with patch.object(wiki_runtime, "build_snapshot") as build:
            for output in (daily / "config.json", self.catalog_out):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    wiki_snapshot.freeze_snapshot(self.wiki, ["page.md"], "demo", self.snapshots, output)
            build.assert_not_called()
        self.assertEqual(self.catalog_out.read_bytes(), b"preserve")
        self.assertFalse(list(daily.iterdir()))

    def test_catalog_created_during_build_is_preserved(self):
        (self.wiki / "page.md").write_text("# Page\n\nSample", encoding="utf-8")

        def build(*_):
            self.catalog_out.write_bytes(b"other writer")
            return dict(source="demo", snapshot="a" * 64, pages=[
                dict(id=1, slug="page", title="Page", content_hash="b" * 64, body_sha256="c" * 64)
            ])

        with patch.object(wiki_runtime, "build_snapshot", side_effect=build), self.assertRaises(FileExistsError):
            wiki_snapshot.freeze_snapshot(self.wiki, ["page.md"], "demo", self.snapshots, self.catalog_out)
        self.assertEqual(self.catalog_out.read_bytes(), b"other writer")
        self.assertFalse(list(self.folder.glob(".exo-*")))

    def test_blocks_warnings_unless_accepted_and_rejects_bad_paths(self):
        doc = self.wiki / "concepts" / "guide.md"
        doc.write_text("# Active/Active 组网\n\nConfig `/root/sdwan.conf`.\n", encoding="utf-8")

        # Default source rejected
        with self.assertRaises(ValueError):
            wiki_snapshot.freeze_snapshot(
                self.wiki, ["concepts/guide.md"], "default", self.snapshots, self.catalog_out, accept_warnings=True
            )

        # Invalid source rejected
        with self.assertRaises(ValueError):
            wiki_snapshot.freeze_snapshot(
                self.wiki, ["concepts/guide.md"], "Bad Source!", self.snapshots, self.catalog_out, accept_warnings=True
            )

        # catalog_out inside snapshots_dir rejected
        with self.assertRaises(ValueError):
            wiki_snapshot.freeze_snapshot(
                self.wiki,
                ["concepts/guide.md"],
                "sdwan",
                self.snapshots,
                self.snapshots / "catalog.json",
                accept_warnings=True,
            )

        # catalog_out inside wiki_root rejected
        with self.assertRaises(ValueError):
            wiki_snapshot.freeze_snapshot(
                self.wiki,
                ["concepts/guide.md"],
                "sdwan",
                self.snapshots,
                self.wiki / "catalog.json",
                accept_warnings=True,
            )

        # Warnings block unless accept_warnings=True
        with patch.object(wiki_runtime, "build_snapshot") as mock_build:
            with self.assertRaises(ValueError):
                wiki_snapshot.freeze_snapshot(
                    self.wiki, ["concepts/guide.md"], "sdwan", self.snapshots, self.catalog_out
                )
            mock_build.assert_not_called()
        self.assertFalse(self.catalog_out.exists())

    def test_mocked_freeze_writes_catalog_atomically_and_leaves_wiki_untouched(self):
        body_text = "# Active/Active 组网与 BGP/MPLS\n\nConfig `/root/sdwan.conf` and `C:\\Program Files\\tool`.\n"
        doc = self.wiki / "concepts" / "01.双活 指南.md"
        doc.write_bytes(body_text.encode("utf-8"))
        before = _snapshot_tree_state(self.wiki)

        built_return = {
            "source": "wiki-sd-wan",
            "snapshot": "f" * 64,
            "pages": [
                {
                    "id": 1,
                    "slug": "concepts/01-双活-指南",
                    "title": "Active/Active 组网与 BGP/MPLS",
                    "content_hash": "a" * 64,
                    "body_sha256": _sha256_bytes(body_text.encode("utf-8")),
                }
            ],
        }
        with patch.object(wiki_runtime, "build_snapshot", return_value=built_return) as mock_build:
            catalog = wiki_snapshot.freeze_snapshot(
                self.wiki,
                ["concepts/01.双活 指南.md"],
                "wiki-sd-wan",
                self.snapshots,
                self.catalog_out,
                accept_warnings=True,
            )

        mock_build.assert_called_once_with(
            "wiki-sd-wan",
            [{"slug": "concepts/01-双活-指南", "content": body_text}],
            self.snapshots,
        )
        self.assertEqual(catalog["source"], "wiki-sd-wan")
        self.assertEqual(catalog["snapshot"], "f" * 64)
        self.assertEqual(catalog["pages"], built_return["pages"])
        self.assertEqual(
            catalog["source_files"],
            [
                {
                    "slug": "concepts/01-双活-指南",
                    "relative_path": "concepts/01.双活 指南.md",
                    "sha256": _sha256_bytes(body_text.encode("utf-8")),
                }
            ],
        )
        self.assertTrue(catalog["warnings"])
        self.assertTrue(self.catalog_out.is_file())
        self.assertEqual(json.loads(self.catalog_out.read_text(encoding="utf-8")), catalog)
        # No leftover staged temp files in catalog directory
        self.assertEqual(
            [p.name for p in self.folder.iterdir() if p.name.startswith(".exo-")],
            [],
        )
        self.assertEqual(_snapshot_tree_state(self.wiki), before)

    def test_rejects_invalid_title_returned_from_build(self):
        doc = self.wiki / "concepts" / "bad.md"
        doc.write_text("# /etc/passwd\n\ncontent\n", encoding="utf-8")
        built_return = {
            "source": "wiki-sd-wan",
            "snapshot": "e" * 64,
            "pages": [
                {
                    "id": 1,
                    "slug": "concepts/bad",
                    "title": "/etc/passwd",
                    "content_hash": "a" * 64,
                    "body_sha256": _sha256_bytes(b"content"),
                }
            ],
        }
        with patch.object(wiki_runtime, "build_snapshot", return_value=built_return):
            with self.assertRaises(ValueError):
                wiki_snapshot.freeze_snapshot(
                    self.wiki, ["concepts/bad.md"], "wiki-sd-wan", self.snapshots, self.catalog_out
                )
        self.assertFalse(self.catalog_out.exists())


class WikiGuestAndRuntimeUnitTests(unittest.TestCase):
    def test_body_sha256_verification_and_synthetic_compat(self):
        truth = "# Active/Active 组网\n\nPath /root/sdwan.conf and C:\\Program Files\\tool and \\\\\n"
        digest = _sha256_bytes(truth.encode("utf-8"))
        row = {
            "id": 7,
            "source_id": "sdwan",
            "slug": "concepts/active-active",
            "resolved_slug": None,
            "content_hash": "a" * 64,
            "compiled_truth": truth,
        }

        # Synthetic page without body_sha256 remains backward-compatible
        synthetic_page = {"id": 7, "slug": "concepts/active-active", "title": "Active", "content_hash": "a" * 64}
        self.assertEqual(wiki_guest.body(row, "sdwan", synthetic_page), truth)

        # Real page with matching body_sha256 succeeds
        real_page = dict(synthetic_page, body_sha256=digest)
        self.assertEqual(wiki_guest.body(row, "sdwan", real_page), truth)
        upper = dict(row, content_hash="A" * 64)
        self.assertEqual(wiki_guest.body(upper, "sdwan", dict(real_page, content_hash="A" * 64)), truth)
        with self.assertRaises(ValueError):
            wiki_guest.body(upper, "sdwan", real_page)

        # Mismatched or malformed body_sha256 fails
        for bad_hash in ("0" * 64, digest.upper(), "not-hex", "", None, 123):
            with self.subTest(bad_hash=bad_hash), self.assertRaises(ValueError):
                wiki_guest.body(row, "sdwan", dict(synthetic_page, body_sha256=bad_hash))

        # Tampered compiled_truth fails body_sha256 check
        with self.assertRaises(ValueError):
            wiki_guest.body(dict(row, compiled_truth=truth + "tampered"), "sdwan", real_page)

    def test_build_archive_unit_packs_manifest_and_gbrain(self):
        with tempfile.TemporaryDirectory(prefix="exo-guest-build-") as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            out_archive = Path(tmp) / "out.tar.gz"
            truth = "# Active/Active 组网\n\nBody text\n"
            row = {
                "id": 1,
                "source_id": "sdwan",
                "slug": "concepts/01-概览",
                "resolved_slug": None,
                "title": "Active/Active 组网",
                "content_hash": "b" * 64,
                "compiled_truth": truth,
            }
            calls = []

            def fake_cli(*args, data=b""):
                calls.append((args, data))
                if args[0] == "init":
                    (work / ".gbrain" / "brain.pglite").mkdir(parents=True)
                    (work / ".gbrain" / "migrations").mkdir(parents=True)
                    (work / ".gbrain" / "config.json").write_text("{}", encoding="utf-8")
                    (work / ".gbrain" / "brain.pglite" / "PG_VERSION").write_text("16", encoding="utf-8")
                return b"", b""

            def fake_checked(*args):
                calls.append((args, b""))
                return row

            old_cwd = Path.cwd()
            try:
                os.chdir(work)
                with (
                    patch.object(wiki_guest.os, "getpid", return_value=1),
                    patch.object(wiki_guest.socket, "if_nameindex", return_value=[(1, "lo")]),
                    patch.object(wiki_guest, "cli", side_effect=fake_cli),
                    patch.object(wiki_guest, "checked", side_effect=fake_checked),
                    patch.object(wiki_guest.os, "fdopen", side_effect=lambda fd, mode: out_archive.open(mode)),
                ):
                    # Ensure /mnt and /root checks pass on host OS by mocking Path.exists selectively
                    orig_exists = Path.exists

                    def fake_exists(self_path: Path) -> bool:
                        if str(self_path) in ("/mnt", "/root"):
                            return False
                        return orig_exists(self_path)

                    with patch.object(Path, "exists", fake_exists):
                        pages = wiki_guest.build_archive(
                            {
                                "source": "sdwan",
                                "pages": [{"slug": "concepts/01-概览", "content": truth}],
                            }
                        )
            finally:
                os.chdir(old_cwd)

            self.assertEqual(len(pages), 1)
            self.assertEqual(
                pages[0],
                {
                    "id": 1,
                    "slug": "concepts/01-概览",
                    "title": "Active/Active 组网",
                    "content_hash": "b" * 64,
                    "body_sha256": _sha256_bytes(truth.encode("utf-8")),
                },
            )
            self.assertEqual(calls[0][0][:2], ("init", "--pglite"))
            self.assertEqual(calls[1][0][:3], ("sources", "add", "sdwan"))
            self.assertEqual(calls[2][0], ("put", "concepts/01-概览", "--source-id", "sdwan"))
            self.assertEqual(calls[2][1], truth.encode("utf-8"))
            self.assertEqual(calls[3][0], ("get", "concepts/01-概览", "--source-id", "sdwan", "--json"))

            with tarfile.open(out_archive, "r:gz") as tar:
                names = set(tar.getnames())
                self.assertIn("manifest", names)
                self.assertIn(".gbrain/config.json", names)
                self.assertIn(".gbrain/brain.pglite", names)
                self.assertIn(".gbrain/migrations", names)
                manifest_data = json.loads(tar.extractfile("manifest").read().decode("utf-8"))
                self.assertEqual(manifest_data, ["sdwan", pages])

    def test_runtime_run_passes_at_build_without_linux_mapping(self):
        with tempfile.TemporaryDirectory(prefix="exo-rt-") as tmp:
            root = Path(tmp).resolve()
            fake_bin = root / "gbrain"
            fake_bin.write_bytes(b"bin")
            fake_arch = root / "stage.tar.gz"
            captured = {}

            def fake_subproc(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["kwargs"] = kwargs

                class Done:
                    stdout = b"[]"

                return Done()

            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime.subprocess, "run", side_effect=fake_subproc),
            ):
                if os.name == "nt":
                    result = wiki_runtime._run({"source": "s", "pages": []}, fake_arch, "@build", timeout=420)
                    self.assertEqual(result, [])
                    self.assertEqual(captured["cmd"][-1], "@build")
                    self.assertIn("420", captured["cmd"])
                    self.assertEqual(captured["kwargs"]["timeout"], 430)

    def test_build_snapshot_stages_outside_snapshots_dir_and_commits_readonly(self):
        with tempfile.TemporaryDirectory(prefix="exo-bs-") as tmp:
            root = Path(tmp).resolve()
            snapshots_dir = root / "snapshots"
            snapshots_dir.mkdir()
            fake_bin = root / "gbrain"
            fake_bin.write_bytes(b"bin")
            archive_bytes = b"fake-tar-gz-bytes-for-testing"
            expected_sha = _sha256_bytes(archive_bytes)
            built_pages = [
                {
                    "id": 1,
                    "slug": "concepts/arch",
                    "title": "Active/Active",
                    "content_hash": "a" * 64,
                    "body_sha256": _sha256_bytes(b"# Active/Active\n\nok\n"),
                }
            ]

            def fake_run(request, archive, lab, *, timeout=None):
                # Archive must be staged outside snapshots_dir
                self.assertEqual(lab, "@build")
                self.assertEqual(timeout, 300)
                self.assertFalse(Path(archive).is_relative_to(snapshots_dir))
                self.assertEqual(Path(archive).parent.parent, snapshots_dir.parent)
                Path(archive).write_bytes(archive_bytes)
                return built_pages

            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime, "_run", side_effect=fake_run),
            ):
                result = wiki_runtime.build_snapshot(
                    "sdwan",
                    [{"slug": "concepts/arch", "content": "# Active/Active\n\nok\n"}],
                    snapshots_dir,
                )

                self.assertEqual(result, {"source": "sdwan", "snapshot": expected_sha, "pages": built_pages})
                dest = snapshots_dir / expected_sha
                self.assertEqual(list(snapshots_dir.iterdir()), [dest])
                self.assertEqual(dest.read_bytes(), archive_bytes)
                # Read-only bit set (no write permission)
                self.assertEqual(stat.S_IMODE(dest.stat().st_mode) & 0o222, 0)

                # Re-building identical snapshot succeeds without clobbering read-only file
                again = wiki_runtime.build_snapshot(
                    "sdwan",
                    [{"slug": "concepts/arch", "content": "# Active/Active\n\nok\n"}],
                    snapshots_dir,
                )
                self.assertEqual(again["snapshot"], expected_sha)

                # Clean up read-only bit before TemporaryDirectory teardown on Windows
                dest.chmod(0o600)

            # Failure during _run leaves snapshots_dir empty and cleans staging dir
            snapshots_fail = root / "snapshots_fail"
            snapshots_fail.mkdir()
            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime, "_run", side_effect=RuntimeError("boom")),
            ):
                with self.assertRaises(ValueError):
                    wiki_runtime.build_snapshot(
                        "sdwan",
                        [{"slug": "concepts/arch", "content": "# Active/Active\n\nok\n"}],
                        snapshots_fail,
                    )
            self.assertEqual(list(snapshots_fail.iterdir()), [])
            self.assertEqual([p for p in root.iterdir() if p.name.startswith(".exo-snap-stage-")], [])

            # Dynamic timeout scaling check: 25 pages -> 120 + 250 = 370s
            seen_timeout = []

            def capture_timeout(request, archive, lab, *, timeout=None):
                seen_timeout.append(timeout)
                Path(archive).write_bytes(archive_bytes)
                return [
                    {
                        "id": i + 1,
                        "slug": item["slug"],
                        "title": f"Page {i + 1}",
                        "content_hash": "a" * 64,
                        "body_sha256": _sha256_bytes(item["content"].encode("utf-8")),
                    }
                    for i, item in enumerate(request["pages"])
                ]

            many_pages = [{"slug": f"concepts/p{i}", "content": f"# P{i}\n\nbody {i}\n"} for i in range(25)]
            snapshots_many = root / "snapshots_many"
            snapshots_many.mkdir()
            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime, "_run", side_effect=capture_timeout),
            ):
                res_many = wiki_runtime.build_snapshot("sdwan", many_pages, snapshots_many)
                (snapshots_many / res_many["snapshot"]).chmod(0o600)
            self.assertEqual(seen_timeout, [370])

            # Invalid title returned from guest is rejected BEFORE committing into snapshots_dir
            snapshots_bad_title = root / "snapshots_bad_title"
            snapshots_bad_title.mkdir()

            def bad_title_run(request, archive, lab, *, timeout=None):
                Path(archive).write_bytes(archive_bytes)
                return [
                    {
                        "id": 1,
                        "slug": "concepts/arch",
                        "title": "/etc/passwd",
                        "content_hash": "a" * 64,
                        "body_sha256": _sha256_bytes(b"x"),
                    }
                ]

            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime, "_run", side_effect=bad_title_run),
            ):
                with self.assertRaises(ValueError):
                    wiki_runtime.build_snapshot(
                        "sdwan",
                        [{"slug": "concepts/arch", "content": "# /etc/passwd\n\nx\n"}],
                        snapshots_bad_title,
                    )
            self.assertEqual(list(snapshots_bad_title.iterdir()), [])

            # Existing destination file with mismatched digest is rejected and preserved
            snapshots_clash = root / "snapshots_clash"
            snapshots_clash.mkdir()
            clash_file = snapshots_clash / expected_sha
            clash_file.write_bytes(b"corrupted-existing-content")
            with (
                patch.dict(os.environ, {"EXO_GBRAIN_BIN": str(fake_bin)}),
                patch.object(wiki_runtime, "_run", side_effect=fake_run),
            ):
                with self.assertRaises(ValueError):
                    wiki_runtime.build_snapshot(
                        "sdwan",
                        [{"slug": "concepts/arch", "content": "# Active/Active\n\nok\n"}],
                        snapshots_clash,
                    )
            self.assertEqual(clash_file.read_bytes(), b"corrupted-existing-content")

            # Missing EXO_GBRAIN_BIN rejected before launching
            with patch.dict(os.environ, {"EXO_GBRAIN_BIN": ""}):
                with self.assertRaises(ValueError):
                    wiki_runtime.build_snapshot(
                        "sdwan",
                        [{"slug": "concepts/arch", "content": "# A\n\nok\n"}],
                        snapshots_fail,
                    )

    def test_build_archive_rejects_unisolated_and_mismatched_rows(self):
        # Not PID 1 -> rejected immediately
        with patch.object(wiki_guest.os, "getpid", return_value=42):
            with self.assertRaises(ValueError):
                wiki_guest.build_archive({"source": "sdwan", "pages": [{"slug": "a", "content": "# A\n\nx"}]})

        # resolved_slug present -> rejected
        with tempfile.TemporaryDirectory(prefix="exo-guest-bad-") as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            old_cwd = Path.cwd()
            try:
                os.chdir(work)
                orig_exists = Path.exists

                def fake_exists(self_path: Path) -> bool:
                    if str(self_path) in ("/mnt", "/root"):
                        return False
                    return orig_exists(self_path)

                bad_row = {
                    "id": 1,
                    "source_id": "sdwan",
                    "slug": "a",
                    "resolved_slug": "alias-a",
                    "title": "A",
                    "content_hash": "b" * 64,
                    "compiled_truth": "body",
                }
                with (
                    patch.object(wiki_guest.os, "getpid", return_value=1),
                    patch.object(wiki_guest.socket, "if_nameindex", return_value=[(1, "lo")]),
                    patch.object(Path, "exists", fake_exists),
                    patch.object(wiki_guest, "cli", return_value=(b"", b"")),
                    patch.object(wiki_guest, "checked", return_value=bad_row),
                ):
                    with self.assertRaises(ValueError):
                        wiki_guest.build_archive({"source": "sdwan", "pages": [{"slug": "a", "content": "# A\n\nbody"}]})
            finally:
                os.chdir(old_cwd)


@unittest.skipUnless(os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
class WikiSnapshotWSLIntegrationTests(unittest.TestCase):
    def test_real_markdown_fixture_end_to_end(self):
        with tempfile.TemporaryDirectory(prefix="exo-wiki-wsl-snap-") as tmp:
            root = Path(tmp).resolve()
            wiki_dir = root / "wiki"
            (wiki_dir / "concepts").mkdir(parents=True)
            (wiki_dir / "raw").mkdir(parents=True)
            snapshots_dir = root / "snapshots"
            snapshots_dir.mkdir()
            catalog_out = root / "catalog.json"

            approved_rel = "concepts/01.双活 组网指南.md"
            approved_text = (
                "---\n"
                "tags: [sd-wan, bgp, mpls]\n"
                "status: reviewed\n"
                "---\n\n"
                "# Active/Active 组网与 BGP/MPLS\n\n"
                "本页记录双活切换验证要点，特征词 SDWAN_REAL_FIXTURE_TOKEN。\n\n"
                "```bash\n"
                "cat /root/sdwan.conf\n"
                "echo 'C:\\Program Files\\tool\\agent.exe'\n"
                "echo '\\\\unc\\path\\example'\n"
                "```\n"
            )
            (wiki_dir / Path(*approved_rel.split("/"))).write_text(approved_text, encoding="utf-8")
            (wiki_dir / "raw" / "secret.md").write_text(
                "# Raw Secret\n\nUNALLOWLISTED_RAW_SECRET_MARKER\n",
                encoding="utf-8",
            )
            before = _snapshot_tree_state(wiki_dir)

            # Without accept_warnings, generic local paths in code block block freeze
            with self.assertRaises(ValueError):
                wiki_snapshot.freeze_snapshot(
                    wiki_dir,
                    [approved_rel],
                    "wiki-sd-wan",
                    snapshots_dir,
                    catalog_out,
                )

            catalog = wiki_snapshot.freeze_snapshot(
                wiki_dir,
                [approved_rel],
                "wiki-sd-wan",
                snapshots_dir,
                catalog_out,
                accept_warnings=True,
            )
            snapshot = catalog["snapshot"]
            archive = snapshots_dir / snapshot
            try:
                self.assertEqual(catalog["source"], "wiki-sd-wan")
                self.assertEqual(len(catalog["pages"]), 1)
                page = catalog["pages"][0]
                self.assertEqual(page["slug"], "concepts/01-双活-组网指南")
                self.assertIn("/", page["title"])
                self.assertRegex(page["body_sha256"], r"^[0-9a-f]{64}$")
                self.assertEqual(list(snapshots_dir.iterdir()), [archive])
                self.assertEqual(stat.S_IMODE(archive.stat().st_mode) & 0o222, 0)

                with patch.dict(os.environ, {"EXO_WIKI_SNAPSHOTS": str(snapshots_dir)}):
                    # Unallowlisted raw/secret.md must NOT be indexed
                    self.assertEqual(
                        wiki_runtime.invoke(snapshot, "wiki-sd-wan", catalog["pages"], "search", "UNALLOWLISTED_RAW_SECRET_MARKER"),
                        [],
                    )
                    # Approved page is searchable and readable with body_sha256 verified
                    hits = wiki_runtime.invoke(
                        snapshot, "wiki-sd-wan", catalog["pages"], "search", "SDWAN_REAL_FIXTURE_TOKEN"
                    )
                    self.assertEqual(hits, [page["id"]])
                    response = wiki_runtime.invoke(snapshot, "wiki-sd-wan", catalog["pages"], "read", page["id"])
                    body = response["body"]
                    self.assertEqual(response, dict(
                        source_id="wiki-sd-wan", id=page["id"], slug=page["slug"],
                        resolved_slug=None, content_hash=page["content_hash"], body=body,
                    ))
                    self.assertEqual(_sha256_bytes(body.encode("utf-8")), page["body_sha256"])
                    self.assertIn("SDWAN_REAL_FIXTURE_TOKEN", body)
                    self.assertIn("/root/sdwan.conf", body)
                    self.assertIn(r"C:\Program Files\tool", body)
                    self.assertNotIn("UNALLOWLISTED_RAW_SECRET_MARKER", body)

                    # Tampering with body_sha256 in pages list causes lookup failure
                    bad_pages = [dict(page, body_sha256="0" * 64)]
                    with self.assertRaises(ValueError):
                        wiki_runtime.invoke(snapshot, "wiki-sd-wan", bad_pages, "read", page["id"])

                self.assertEqual(_snapshot_tree_state(wiki_dir), before)
            finally:
                if archive.exists():
                    archive.chmod(0o600)


if __name__ == "__main__":
    unittest.main()
