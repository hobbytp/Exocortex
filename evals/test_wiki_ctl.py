"""Offline tests for adapters/wiki_ctl.py and full real-mode lifecycle."""
from __future__ import annotations

from contextlib import chdir, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

_EVALS = Path(__file__).resolve().parent
if str(_EVALS) not in sys.path:
    sys.path.insert(0, str(_EVALS))

from support import EPUB_PY, ROOT, run
from test_files import junction
from test_packages import sandbox_source

for _p in (str(ROOT), str(ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from adapters import publish as installer
from adapters import wiki_ctl
from exo.launcher import deliver_wiki
from exo.protocol import check_result
from exo.release import WIKI, verify_installed


BODY_1 = (
    "# Active/Active 组网\n\n"
    "示例路径 `/root/sdwan/tunnel.conf`、`C:\\lab\\net\\config.ini` 与 `\\\\filesrv\\share\\topo`。\n"
    "SECRET_BODY_SENTINEL_1\n"
)
BODY_2 = (
    "# BGP/MPLS 切换流程\n\n"
    "检查 `/root/bgp.cfg` 和 `C:\\ops\\switch.ps1`，不要泄露 `SECRET_BODY_SENTINEL_2`。\n"
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sample_catalog() -> dict:
    return {
        "source": "sdwan-pilot",
        "snapshot": "e" * 64,
        "pages": [
            {
                "id": 1,
                "slug": "concepts/active-active",
                "title": "Active/Active 组网",
                "content_hash": "1" * 64,
                "body_sha256": _sha(BODY_1),
            },
            {
                "id": 2,
                "slug": "concepts/bgp-mpls-switch",
                "title": "BGP/MPLS 切换流程",
                "content_hash": "2" * 64,
                "body_sha256": _sha(BODY_2),
            },
        ],
        "source_files": [
            {"slug": "concepts/active-active", "relative_path": "concepts/active-active.md", "sha256": "3" * 64},
            {"slug": "concepts/bgp-mpls-switch", "relative_path": "concepts/bgp-mpls-switch.md", "sha256": "4" * 64},
        ],
        "warnings": [],
    }


def _invoke_cli(argv: list[str], *, root: Path | None = None, state: Path | None = None) -> tuple[int, dict]:
    buf = io.StringIO()
    buf.buffer = io.BytesIO()
    orig_dispatch = wiki_ctl.dispatch

    def _patched_dispatch(args):
        return orig_dispatch(
            args,
            root=root if root is not None else wiki_ctl.ROOT,
            state=state,
        )

    with patch.object(wiki_ctl, "dispatch", side_effect=_patched_dispatch), \
            redirect_stdout(buf):
        try:
            wiki_ctl.main(argv)
            code = 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    payload = json.loads(buf.buffer.getvalue().decode("utf-8"))
    return code, payload


class TestAllowlist(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows drive and UNC paths")
    def test_remote_paths_fail_before_filesystem_access(self):
        from exo import wiki_snapshot, wiki_runtime

        paths = [
            Path(r"\\example.invalid\share\input"),
            Path(r"\\wsl.localhost.example.invalid\Ubuntu\input"),
            Path(r"\\wsl.localhost\Ubuntu.invalid\input"),
            Path(r"\\wsl.localhost\Ubuntu\mnt\z\input"),
            Path(r"\\?\UNC\example.invalid\share\input"),
            Path(r"\\.\C:\input"),
            Path(r"Z:\input"),
        ]
        import ctypes
        with patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=4), \
                patch.object(Path, "stat", side_effect=AssertionError("unexpected stat")), \
                patch.object(Path, "resolve", side_effect=AssertionError("unexpected resolve")):
            for path in paths:
                for call in (wiki_ctl.load_allowlist, lambda p: wiki_snapshot.inspect_allowlist(p, ["a.md"]),
                             lambda p: wiki_ctl._validate_output_file(p, "config_out"), wiki_runtime._linux):
                    with self.subTest(path=path, call=call), self.assertRaises(ValueError):
                        call(path)

    @unittest.skipUnless(os.name == "nt", "Local WSL UNC paths")
    def test_local_wsl_input_reaches_normal_file_validation(self):
        for host in ("wsl.localhost", "wsl$"):
            path = Path(rf"\\{host}\Ubuntu\tmp\allowlist.txt")
            with self.subTest(host=host), patch.object(Path, "lstat", side_effect=FileNotFoundError):
                with self.assertRaises(FileNotFoundError):
                    wiki_ctl.load_allowlist(path)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-al-"))).resolve()

    def test_line_based_with_bom_comments_and_blanks(self):
        path = self.folder / "allow.txt"
        path.write_bytes(
            "\ufeff# header comment\r\n\r\n  concepts/active-active.md  \r\n"
            "  # indented comment\r\nentities/节点 A.md\r\n\r\n".encode("utf-8")
        )
        self.assertEqual(
            wiki_ctl.load_allowlist(path),
            ["concepts/active-active.md", "entities/节点 A.md"],
        )

    def test_json_list_with_and_without_bom(self):
        path = self.folder / "allow.json"
        path.write_bytes(
            "\ufeff[\n  \"concepts/a.md\",\n  \"entities/b c.md\"\n]\n".encode("utf-8")
        )
        self.assertEqual(wiki_ctl.load_allowlist(path), ["concepts/a.md", "entities/b c.md"])

    def test_rejects_invalid_allowlists_and_links(self):
        bad_cases = [
            b"",
            b"# only comments\n   \n",
            b"[]",
            b'["concepts/a.md", ""]',
            b'["concepts/a.md", "   "]',
            b'["concepts/a.md", 123]',
            b'["concepts/a.md",]',
            b"concepts/a.md\x00concepts/b.md",
            b"\xff\xfeinvalid",
        ]
        for idx, raw in enumerate(bad_cases):
            with self.subTest(case=idx):
                p = self.folder / f"bad-{idx}.txt"
                p.write_bytes(raw)
                with self.assertRaises((ValueError, UnicodeError)):
                    wiki_ctl.load_allowlist(p)
        subdir = self.folder / "dir"
        subdir.mkdir()
        with self.assertRaises(ValueError):
            wiki_ctl.load_allowlist(subdir)
        target_dir = self.folder / "real_dir"
        target_dir.mkdir()
        link_dir = self.folder / "link_dir"
        junction(target_dir, link_dir)
        with self.assertRaises(ValueError):
            wiki_ctl.load_allowlist(link_dir)


class TestInspectAndBuild(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-ib-"))).resolve()
        self.wiki_root = self.folder / "wiki"
        self.wiki_root.mkdir()
        self.allowlist = self.folder / "allowlist.txt"
        self.allowlist.write_text("concepts/active-active.md\nconcepts/bgp-mpls-switch.md\n", encoding="utf-8")
        self.snapshots_dir = self.folder / "snapshots"
        self.snapshots_dir.mkdir()
        self.catalog_out = self.folder / "catalog.json"

    def test_inspect_wiki_strips_staged_and_bodies(self):
        fake_report = {
            "wiki_root": str(self.wiki_root),
            "ok": True,
            "pages": [
                {
                    "relative_path": "concepts/active-active.md",
                    "slug": "concepts/active-active",
                    "title": "Active/Active 组网",
                    "sha256": "1" * 64,
                    "body": "LEAKED_IF_NOT_STRIPPED",
                }
            ],
            "blockers": [],
            "warnings": [{"relative_path": "concepts/active-active.md", "reason": "example path"}],
            "staged": [{"slug": "concepts/active-active", "body": BODY_1}],
        }
        mock_mod = Mock(inspect_allowlist=Mock(return_value=fake_report))
        with patch.dict(sys.modules, {"exo.wiki_snapshot": mock_mod}):
            code, payload = _invoke_cli([
                "inspect-wiki",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
            ])
        self.assertEqual(code, 0)
        self.assertEqual(set(payload), {"wiki_root", "ok", "page_count", "pages", "blockers", "warnings"})
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["page_count"], 1)
        dumped = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("staged", payload)
        self.assertNotIn("SECRET_BODY_SENTINEL_1", dumped)
        self.assertNotIn("LEAKED_IF_NOT_STRIPPED", dumped)
        mock_mod.inspect_allowlist.assert_called_once_with(
            self.wiki_root, ["concepts/active-active.md", "concepts/bgp-mpls-switch.md"]
        )

    def test_inspect_wiki_exits_1_when_blockers_present(self):
        fake_report = {
            "wiki_root": str(self.wiki_root),
            "ok": False,
            "pages": [],
            "blockers": [{"relative_path": "raw/secret.md", "reason": "forbidden directory"}],
            "warnings": [],
            "staged": [{"slug": "x", "body": "NEVER_EMIT_THIS_BODY"}],
        }
        mock_mod = Mock(inspect_allowlist=Mock(return_value=fake_report))
        with patch.dict(sys.modules, {"exo.wiki_snapshot": mock_mod}):
            code, payload = _invoke_cli([
                "inspect-wiki",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
            ])
        self.assertEqual(code, 1)
        self.assertFalse(payload["ok"])
        self.assertEqual(len(payload["blockers"]), 1)
        self.assertNotIn("NEVER_EMIT_THIS_BODY", json.dumps(payload, ensure_ascii=False))

    def test_build_snapshot_forwards_flags_and_projects_metadata(self):
        catalog = _sample_catalog()
        catalog["warnings"] = [{"relative_path": "concepts/active-active.md", "reason": "external link"}]
        mock_freeze = Mock(return_value=catalog)
        mock_mod = Mock(freeze_snapshot=mock_freeze)
        with patch.dict(sys.modules, {"exo.wiki_snapshot": mock_mod}):
            code, payload = _invoke_cli([
                "build-snapshot",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
                "--source", "sdwan-pilot",
                "--snapshots-dir", str(self.snapshots_dir),
                "--catalog-out", str(self.catalog_out),
                "--accept-warnings",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(
            set(payload),
            {"source", "snapshot", "page_count", "catalog_path", "pages", "warnings"},
        )
        self.assertEqual(payload["source"], "sdwan-pilot")
        self.assertEqual(payload["snapshot"], "e" * 64)
        self.assertEqual(payload["page_count"], 2)
        self.assertEqual(payload["catalog_path"], str(self.catalog_out.resolve()))
        for page in payload["pages"]:
            self.assertEqual(set(page), {"id", "slug", "title", "content_hash", "body_sha256"})
        self.assertNotIn("source_files", payload)
        mock_freeze.assert_called_once_with(
            self.wiki_root,
            ["concepts/active-active.md", "concepts/bgp-mpls-switch.md"],
            "sdwan-pilot",
            self.snapshots_dir,
            self.catalog_out,
            accept_warnings=True,
        )

    def test_build_snapshot_failure_emits_error_json(self):
        mock_mod = Mock(freeze_snapshot=Mock(side_effect=ValueError("unaccepted warnings")))
        with patch.dict(sys.modules, {"exo.wiki_snapshot": mock_mod}):
            code, payload = _invoke_cli([
                "build-snapshot",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
                "--source", "sdwan-pilot",
                "--snapshots-dir", str(self.snapshots_dir),
                "--catalog-out", str(self.catalog_out),
            ])
        self.assertEqual(code, 1)
        self.assertIn("unaccepted warnings", payload["error"])

    def test_inspect_wiki_real_wiki_snapshot_offline(self):
        concepts = self.wiki_root / "concepts"
        concepts.mkdir()
        (concepts / "active-active.md").write_text(BODY_1, encoding="utf-8")
        (concepts / "bgp-mpls-switch.md").write_text(BODY_2, encoding="utf-8")

        code, payload = _invoke_cli([
            "inspect-wiki",
            "--wiki-root", str(self.wiki_root),
            "--allowlist", str(self.allowlist),
        ])
        self.assertEqual(code, 0, payload)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["page_count"], 2)
        self.assertTrue(payload["warnings"])
        dumped = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("staged", payload)
        self.assertNotIn("SECRET_BODY_SENTINEL_1", dumped)
        self.assertNotIn("SECRET_BODY_SENTINEL_2", dumped)

        # Private key triggers blocker -> exit 1, zero body or key text leaked
        (concepts / "secret.md").write_text(
            "# Secret\n-----BEGIN PRIVATE KEY-----\nNEVER_LEAK_KEY_MATERIAL\n-----END PRIVATE KEY-----\n",
            encoding="utf-8",
        )
        bad_al = self.folder / "bad-allow.txt"
        bad_al.write_text("concepts/secret.md\n", encoding="utf-8")
        bad_code, bad_payload = _invoke_cli([
            "inspect-wiki",
            "--wiki-root", str(self.wiki_root),
            "--allowlist", str(bad_al),
        ])
        self.assertEqual(bad_code, 1)
        self.assertFalse(bad_payload["ok"])
        self.assertTrue(any(b["code"] == "private_key" for b in bad_payload["blockers"]))
        self.assertNotIn("NEVER_LEAK_KEY_MATERIAL", json.dumps(bad_payload, ensure_ascii=False))

    def test_inspect_wiki_never_echoes_link_targets_in_warnings(self):
        concepts = self.wiki_root / "concepts"
        concepts.mkdir()
        (concepts / "active-active.md").write_text("[blocked](./password=FAKE_LINK_CREDENTIAL.md)", encoding="utf-8")
        (concepts / "bgp-mpls-switch.md").write_text("[other](./PRIVATE%20TARGET.md)", encoding="utf-8")
        inputs = ["--wiki-root", str(self.wiki_root), "--allowlist", str(self.allowlist)]
        code, payload = _invoke_cli(["inspect-wiki", *inputs])
        self.assertEqual(code, 1)
        self.assertEqual([b["code"] for b in payload["blockers"]], ["credential_pattern"])
        dumped = json.dumps(payload, ensure_ascii=False)
        for target in ("FAKE_LINK_CREDENTIAL", "PRIVATE%20TARGET", "PRIVATE TARGET"):
            with self.subTest(target=target):
                self.assertNotIn(target, dumped)
        self.assertEqual(
            {w["relative_path"] for w in payload["warnings"] if w["code"] == "outside_link"},
            {"concepts/active-active.md", "concepts/bgp-mpls-switch.md"},
        )

        with patch("exo.wiki_runtime.build_snapshot") as build:
            code, payload = _invoke_cli([
                "build-snapshot", *inputs, "--source", "sdwan-pilot",
                "--snapshots-dir", str(self.snapshots_dir), "--catalog-out", str(self.catalog_out),
                "--accept-warnings",
            ])
            self.assertEqual(code, 1)
            self.assertIn("credential_pattern", payload["error"])
            build.assert_not_called()
            self.assertFalse(self.catalog_out.exists())

    def test_build_snapshot_real_freeze_snapshot_into_init_session(self):
        concepts = self.wiki_root / "concepts"
        concepts.mkdir()
        (concepts / "active-active.md").write_text(BODY_1, encoding="utf-8")
        (concepts / "bgp-mpls-switch.md").write_text(BODY_2, encoding="utf-8")

        fake_built = {
            "source": "sdwan-pilot",
            "snapshot": "f" * 64,
            "pages": _sample_catalog()["pages"],
        }
        import exo.wiki_runtime as wiki_runtime

        with patch.object(wiki_runtime, "build_snapshot", return_value=fake_built) as mock_build:
            # Unaccepted generic_local_path warning blocks build
            code_fail, err_payload = _invoke_cli([
                "build-snapshot",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
                "--source", "sdwan-pilot",
                "--snapshots-dir", str(self.snapshots_dir),
                "--catalog-out", str(self.catalog_out),
            ])
            self.assertEqual(code_fail, 1)
            self.assertIn("warnings", err_payload["error"])
            self.assertFalse(self.catalog_out.exists())
            mock_build.assert_not_called()

            # --accept-warnings succeeds and writes real catalog.json
            code_ok, ok_payload = _invoke_cli([
                "build-snapshot",
                "--wiki-root", str(self.wiki_root),
                "--allowlist", str(self.allowlist),
                "--source", "sdwan-pilot",
                "--snapshots-dir", str(self.snapshots_dir),
                "--catalog-out", str(self.catalog_out),
                "--accept-warnings",
            ])
            self.assertEqual(code_ok, 0, ok_payload)
            self.assertEqual(ok_payload["page_count"], 2)
            self.assertEqual(ok_payload["snapshot"], "f" * 64)
            self.assertTrue(self.catalog_out.is_file())
            dumped = json.dumps(ok_payload, ensure_ascii=False)
            self.assertNotIn("SECRET_BODY_SENTINEL_1", dumped)
            self.assertNotIn("SECRET_BODY_SENTINEL_2", dumped)
            mock_build.assert_called_once()

        # Verify init-session directly consumes the real catalog.json produced by freeze_snapshot
        root = self.folder / "checkout"
        sandbox_source(root)
        home = self.folder / "home"
        home.mkdir()
        project = self.folder / "project"
        project.mkdir()
        session = self.folder / "session"
        codex_home = self.folder / "codex-home"
        config_out = self.folder / "targets.json"
        init_res = wiki_ctl.init_session(
            self.catalog_out,
            session,
            project,
            "sdwan",
            home,
            config_out,
            codex_home=codex_home,
            snapshots_dir=self.snapshots_dir,
            root=root,
            state=self.folder / "state",
        )
        self.assertEqual(init_res["snapshot"], "f" * 64)
        self.assertEqual(init_res["page_count"], 2)
        self.assertTrue(init_res["codex_memories_disabled"])
        manifest_text = (session / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn("source_files", manifest_text)
        self.assertNotIn("SECRET_BODY_SENTINEL_1", manifest_text)


class TestInitSession(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-init-"))).resolve()
        self.root = self.folder / "checkout"
        sandbox_source(self.root)
        self.home = self.folder / "home"
        self.home.mkdir()
        self.project = self.folder / "project"
        self.project.mkdir()
        self.state = self.folder / "state"
        self.session = self.folder / "session"
        self.codex_home = self.folder / "codex-isolated"
        self.snapshots = self.folder / "snapshots"
        self.snapshots.mkdir()
        self.gbrain = self.folder / "gbrain.bin"
        self.gbrain.write_bytes(b"placeholder")
        self.catalog = self.folder / "catalog.json"
        self.catalog.write_text(json.dumps(_sample_catalog(), ensure_ascii=False), encoding="utf-8")
        self.config_out = self.folder / "targets.json"

    def test_targets_cannot_overwrite_input_or_existing_files(self):
        existing = self.folder / "existing.json"
        existing.write_bytes(b"preserve")
        for output in (self.catalog, self.gbrain, existing, self.home / ".gbrain" / "config.json"):
            with self.subTest(output=output):
                before = output.read_bytes() if output.exists() else None
                with self.assertRaises(ValueError):
                    wiki_ctl.init_session(self.catalog, self.session, self.project, "sdwan", self.home,
                                          output, codex_home=self.codex_home, gbrain_bin=self.gbrain,
                                          root=self.root, state=self.state)
                self.assertEqual(output.read_bytes() if output.exists() else None, before)
                self.assertFalse(self.session.exists())
                self.assertFalse(self.codex_home.exists())

    def test_init_session_creates_memory_disabled_codex_config_and_never_auto_publishes(self):
        result = wiki_ctl.init_session(
            self.catalog,
            self.session,
            self.project,
            "sdwan",
            self.home,
            self.config_out,
            codex_home=self.codex_home,
            snapshots_dir=self.snapshots,
            gbrain_bin=self.gbrain,
            root=self.root,
            state=self.state,
        )
        self.assertEqual(
            set(result),
            {
                "manifest_path",
                "config_path",
                "codex_config_path",
                "codex_memories_disabled",
                "task",
                "alias",
                "source",
                "snapshot",
                "page_count",
                "env",
                "next_steps",
                "boundary_notice",
            },
        )
        self.assertTrue(result["codex_memories_disabled"])
        self.assertEqual(result["page_count"], 2)
        self.assertEqual(result["alias"], "sdwan")
        self.assertEqual(result["source"], "sdwan-pilot")
        self.assertEqual(result["snapshot"], "e" * 64)

        # Verify exact memory-disabled config.toml
        cfg_toml = self.codex_home / "config.toml"
        self.assertEqual(result["codex_config_path"], str(cfg_toml))
        self.assertEqual(cfg_toml.read_text(encoding="utf-8"), wiki_ctl.CODEX_CONFIG_TEMPLATE)
        self.assertTrue(wiki_ctl.codex_memories_disabled(self.codex_home))

        # Verify manifest.json is synthetic: False and has no source_files or bodies
        manifest = json.loads((self.session / "manifest.json").read_text(encoding="utf-8"))
        self.assertIs(manifest["synthetic"], False)
        self.assertEqual(manifest["receiver"], "codex")
        self.assertEqual(manifest["task"], result["task"])
        self.assertNotIn("source_files", manifest)
        self.assertNotIn("concepts/active-active.md", json.dumps(manifest))

        # Verify targets.json matches publish.py contract
        targets = json.loads(self.config_out.read_text(encoding="utf-8"))
        self.assertEqual(
            targets,
            {
                "home": str(self.home),
                "project": str(self.project),
                "wiki_session": str(self.session),
                "codex_home": str(self.codex_home),
                "locations": [
                    {
                        "host": "codex",
                        "directory": str(self.codex_home / "skills"),
                        "skills": [WIKI],
                    }
                ],
            },
        )

        # Verify env, next_steps, and boundary_notice
        self.assertEqual(result["env"]["CODEX_HOME"], str(self.codex_home))
        self.assertEqual(result["env"]["EXOCORTEX_WIKI_SESSION"], str(self.session))
        self.assertEqual(result["env"]["EXOCORTEX_WIKI_TASK"], manifest["task"])
        self.assertEqual(result["env"]["EXOCORTEX_WIKI_RECEIVER"], "codex")
        self.assertEqual(result["env"]["EXO_WIKI_SNAPSHOTS"], str(self.snapshots))
        self.assertEqual(result["env"]["EXO_GBRAIN_BIN"], str(self.gbrain))
        self.assertIn("preview", result["next_steps"])
        self.assertIn("publish", result["next_steps"])
        self.assertIn("model endpoint", result["boundary_notice"].lower())
        self.assertIn("allowlist", result["boundary_notice"].lower())

        # Verify ZERO auto-publish occurred
        self.assertFalse((self.codex_home / "skills" / WIKI).exists())
        self.assertFalse((self.state / "active.json").exists())

    def test_existing_safe_codex_config_is_preserved_without_clobbering(self):
        self.codex_home.mkdir()
        existing = (
            "# custom user model config\n"
            'model = "gpt-5-mini"\n\n'
            "[features]\n"
            "memories = false\n\n"
            "[memories]\n"
            "generate_memories = false\n"
            "use_memories = false\n"
        )
        cfg_toml = self.codex_home / "config.toml"
        cfg_toml.write_text(existing, encoding="utf-8")

        result = wiki_ctl.init_session(
            self.catalog,
            self.session,
            self.project,
            "sdwan",
            self.home,
            self.config_out,
            codex_home=self.codex_home,
            root=self.root,
            state=self.state,
        )
        self.assertTrue(result["codex_memories_disabled"])
        self.assertEqual(cfg_toml.read_text(encoding="utf-8"), existing)

    def test_existing_unsafe_codex_config_is_refused_without_clobbering(self):
        unsafe_configs = [
            "[features]\nmemories = true\n[memories]\ngenerate_memories = false\nuse_memories = false\n",
            "[features]\nmemories = false\n[memories]\ngenerate_memories = true\nuse_memories = false\n",
            "[features]\nmemories = false\n[memories]\ngenerate_memories = false\nuse_memories = true\n",
            "[features]\nmemories = false\n",
            "[memories]\ngenerate_memories = false\nuse_memories = false\n",
            '[features]\nmemories = "false"\n[memories]\ngenerate_memories = false\nuse_memories = false\n',
            "# [features]\n# memories = false\n",
            "[features\nbroken toml",
            "",
        ]
        self.codex_home.mkdir()
        cfg_toml = self.codex_home / "config.toml"
        for idx, content in enumerate(unsafe_configs):
            with self.subTest(case=idx):
                cfg_toml.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    wiki_ctl.init_session(
                        self.catalog,
                        self.session,
                        self.project,
                        "sdwan",
                        self.home,
                        self.config_out,
                        codex_home=self.codex_home,
                        root=self.root,
                        state=self.state,
                    )
                # Existing config.toml must NEVER be clobbered, and manifest/config must not be written.
                self.assertEqual(cfg_toml.read_text(encoding="utf-8"), content)
                self.assertFalse((self.session / "manifest.json").exists())
                self.assertFalse(self.config_out.exists())

    def test_skills_dir_mode_accepts_codex_exclusive_and_rejects_shared_agents(self):
        for valid_dir in (self.home / ".codex" / "skills", self.project / ".codex" / "skills"):
            with self.subTest(skills_dir=valid_dir):
                sess = self.folder / f"sess-{valid_dir.parent.parent.name}"
                cfg = self.folder / f"targets-{valid_dir.parent.parent.name}.json"
                res = wiki_ctl.init_session(
                    self.catalog,
                    sess,
                    self.project,
                    "sdwan",
                    self.home,
                    cfg,
                    skills_dir=valid_dir,
                    root=self.root,
                    state=self.state,
                )
                self.assertIsNone(res["codex_config_path"])
                self.assertIsNone(res["codex_memories_disabled"])
                self.assertNotIn("CODEX_HOME", res["env"])
                targets = json.loads(cfg.read_text(encoding="utf-8"))
                self.assertNotIn("codex_home", targets)
                self.assertEqual(targets["locations"][0]["directory"], str(valid_dir))

        for bad_dir in (
            self.home / ".agents" / "skills",
            self.project / ".agents" / "skills",
            self.folder / "random" / "skills",
        ):
            with self.subTest(bad_skills_dir=bad_dir):
                with self.assertRaises(ValueError):
                    wiki_ctl.init_session(
                        self.catalog,
                        self.session,
                        self.project,
                        "sdwan",
                        self.home,
                        self.config_out,
                        skills_dir=bad_dir,
                        root=self.root,
                        state=self.state,
                    )

    def test_refuses_inflight_overlaps_and_links(self):
        # Blocked by wiki.inflight
        self.session.mkdir()
        (self.session / "wiki.inflight").write_text("", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "wiki.inflight"):
            wiki_ctl.init_session(
                self.catalog,
                self.session,
                self.project,
                "sdwan",
                self.home,
                self.config_out,
                codex_home=self.codex_home,
                root=self.root,
                state=self.state,
            )
        (self.session / "wiki.inflight").unlink()

        # Overlapping session paths
        for bad_session in (
            self.project,
            self.project / "nested-session",
            self.home,
            self.home / "nested-session",
            self.root,
            self.root / "nested-session",
            self.state / "nested-session",
            self.codex_home,
            self.snapshots,
        ):
            with self.subTest(bad_session=bad_session):
                with self.assertRaises(ValueError):
                    wiki_ctl.init_session(
                        self.catalog,
                        bad_session,
                        self.project,
                        "sdwan",
                        self.home,
                        self.config_out,
                        codex_home=self.codex_home,
                        snapshots_dir=self.snapshots,
                        root=self.root,
                        state=self.state,
                    )

        # Junction rejected
        link_sess = self.folder / "link-session"
        junction(self.session, link_sess)
        with self.assertRaises(ValueError):
            wiki_ctl.init_session(
                self.catalog,
                link_sess,
                self.project,
                "sdwan",
                self.home,
                self.config_out,
                codex_home=self.codex_home,
                root=self.root,
                state=self.state,
            )

        # Collision with manifest.json or config.toml
        for bad_out in (self.session / "manifest.json", self.codex_home / "config.toml"):
            with self.subTest(bad_out=bad_out):
                with self.assertRaises(ValueError):
                    wiki_ctl.init_session(
                        self.catalog,
                        self.session,
                        self.project,
                        "sdwan",
                        self.home,
                        bad_out,
                        codex_home=self.codex_home,
                        root=self.root,
                        state=self.state,
                    )


class TestEndToEndLifecycle(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-ctl-e2e-"))).resolve()
        self.root = self.folder / "checkout"
        sandbox_source(self.root)
        # Place a copy of wiki_ctl inside sandboxed checkout for subprocess CLI verification too.
        (self.root / "adapters").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "adapters" / "wiki_ctl.py", self.root / "adapters" / "wiki_ctl.py")
        shutil.copyfile(ROOT / "adapters" / "publish.py", self.root / "adapters" / "publish.py")
        self.execute = runpy.run_path(str(self.root / "tools/run_tool.py"))["execute"]

        self.home = self.folder / "home"
        self.home.mkdir()
        self.project = self.folder / "project"
        self.project.mkdir()
        self.state = self.folder / "state"
        self.session = self.folder / "session"
        self.codex_home = self.folder / "codex-home"
        self.skills_dir = self.codex_home / "skills"
        self.skill = self.skills_dir / WIKI
        self.memory_dir = self.folder / "memory-coexist"
        self.memory_dir.mkdir()
        self.catalog = self.folder / "catalog.json"
        self.catalog.write_text(json.dumps(_sample_catalog(), ensure_ascii=False), encoding="utf-8")
        self.config_out = self.folder / "targets.json"

        self.invoke = Mock(return_value=[2, 1])
        self.enterContext(patch.dict(sys.modules, {"exo.wiki_runtime": Mock(invoke=self.invoke)}))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "EXOCORTEX_HOME": str(self.root),
                    "EXOCORTEX_STATE_DIR": str(self.state),
                    "EXOCORTEX_SKILL_SOURCE": str(self.skill),
                    "EXOCORTEX_MEMORY_DIR": str(self.memory_dir),
                },
            )
        )
        # Ensure EXOCORTEX_TEST_MODE is absent for real-mode tests
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        os.environ.pop("EXOCORTEX_TEST_MODE", None)
        self.enterContext(chdir(self.project))

    def _deliver(self, argv: list[str], msg: dict) -> dict:
        out = io.StringIO()
        out.buffer = io.BytesIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as exited:
            check_result(
                argv[1],
                msg["exit_code"],
                json.dumps(msg, ensure_ascii=False),
                tool=WIKI,
                argv=argv,
                installation=verify_installed(self.root, WIKI, self.skill),
                home=self.root,
                cwd=self.project,
                wiki_delivery=deliver_wiki,
            )
        self.assertEqual(exited.exception.code, 0)
        delivered = json.loads(out.buffer.getvalue().decode("utf-8"))
        self.assertEqual(delivered, msg)
        return delivered

    def test_full_real_mode_lifecycle_inflight_block_revoke_and_reset(self):
        # 1. init-session (never auto-publishes)
        init_res = wiki_ctl.init_session(
            self.catalog,
            self.session,
            self.project,
            "sdwan",
            self.home,
            self.config_out,
            codex_home=self.codex_home,
            root=self.root,
            state=self.state,
        )
        self.assertTrue(init_res["codex_memories_disabled"])
        self.assertFalse(self.skill.exists())

        # 2. status before publish
        st0 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertIsNone(st0["active_release_id"])
        self.assertFalse(st0["blocked_inflight"])
        self.assertTrue(st0["manifest_valid"])
        self.assertFalse(st0["manifest_matches_active"])
        self.assertFalse(st0["has_grant"])
        self.assertEqual(st0["pending_search_ids"], [])
        self.assertEqual(st0["used_read_ids"], [])
        self.assertTrue(st0["codex_memories_disabled"])

        # grant-search must fail before publish
        with self.assertRaises(ValueError):
            wiki_ctl.grant_search(self.session, self.skills_dir, "BGP 切换", root=self.root, state=self.state)

        # 3. manual preview + publish via adapters/publish.py
        targets = json.loads(self.config_out.read_text(encoding="utf-8"))
        plan = installer.preview(self.root, targets, self.state)
        self.assertFalse(plan["blocked"])
        self.assertFalse(plan["shadows"])
        self.assertIs(plan["targets"][0]["wiki"]["synthetic"], False)
        rid = installer.publish(self.root, targets, self.state, plan["approval"])["release_id"]

        st1 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertEqual(st1["active_release_id"], rid)
        self.assertTrue(st1["manifest_matches_active"])
        self.assertFalse(st1["has_grant"])

        # 4. grant-search refuses invalid queries
        for bad_q in ("--help", "-x", "../a", "a/b", "C:\\x", "http://x", "  bgp  ", "", "a\nb"):
            with self.subTest(bad_query=bad_q), self.assertRaises(ValueError):
                wiki_ctl.grant_search(self.session, self.skills_dir, bad_q, root=self.root, state=self.state)

        # 5. grant-search -> execute -> deliver
        query_text = "BGP 切换"
        s_grant = wiki_ctl.grant_search(
            self.session, self.skills_dir, query_text, root=self.root, state=self.state
        )
        self.assertEqual(s_grant["action"], "search")
        self.assertEqual(s_grant["release_id"], rid)
        self.assertEqual(s_grant["alias"], "sdwan")
        self.assertEqual(s_grant["argv"], ["--run-id", s_grant["run_id"], "--alias", "sdwan", "--query", query_text])

        # grant-read before search delivery must fail
        with self.assertRaises((ValueError, FileNotFoundError)):
            wiki_ctl.grant_read(
                self.session, self.skills_dir, s_grant["run_id"], 1, root=self.root, state=self.state
            )

        with patch.dict(os.environ, s_grant["env"]):
            s_msg = self.execute([WIKI, *s_grant["argv"]])
        self.assertEqual(s_msg["exit_code"], 0, s_msg)
        self.assertEqual(
            s_msg["result"],
            {
                "alias": "sdwan",
                "items": [
                    {"number": 1, "title": "BGP/MPLS 切换流程"},
                    {"number": 2, "title": "Active/Active 组网"},
                ],
                "more": "unknown",
            },
        )
        with patch.dict(os.environ, s_grant["env"]):
            self._deliver(s_grant["argv"], s_msg)

        # status shows pending search id, NEVER raw query
        st2 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertTrue(st2["has_grant"])
        self.assertEqual(st2["pending_search_ids"], [s_grant["run_id"]])
        self.assertEqual(st2["used_read_ids"], [])
        self.assertNotIn(query_text, json.dumps(st2, ensure_ascii=False))

        # 6. grant-read rejects out-of-range select and invalid values
        for bad_sel in (0, 3, 6, True):
            with self.subTest(bad_select=bad_sel), self.assertRaises(ValueError):
                wiki_ctl.grant_read(
                    self.session, self.skills_dir, s_grant["run_id"], bad_sel, root=self.root, state=self.state
                )

        # 7. grant-read -> execute -> deliver (page 2 with slash title & path code blocks)
        r_grant = wiki_ctl.grant_read(
            self.session, self.skills_dir, s_grant["run_id"], 1, root=self.root, state=self.state
        )
        self.assertEqual(r_grant["action"], "read")
        self.assertEqual(r_grant["search_run_id"], s_grant["run_id"])
        self.assertEqual(r_grant["select"], 1)
        self.assertEqual(r_grant["argv"], ["--run-id", r_grant["run_id"], "--alias", "sdwan", "--select", "1"])

        self.invoke.return_value = dict(source_id="sdwan-pilot", id=2, slug="concepts/bgp-mpls-switch",
                                        resolved_slug=None, content_hash="2" * 64, body=BODY_2)
        with patch.dict(os.environ, r_grant["env"]):
            r_msg = self.execute([WIKI, *r_grant["argv"]])
        self.assertEqual(r_msg["exit_code"], 0, r_msg)
        self.assertEqual(r_msg["result"]["title"], "BGP/MPLS 切换流程")
        self.assertEqual(r_msg["result"]["body"], BODY_2)
        with patch.dict(os.environ, r_grant["env"]):
            self._deliver(r_grant["argv"], r_msg)

        st3 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertEqual(st3["pending_search_ids"], [])
        self.assertEqual(st3["used_read_ids"], [r_grant["run_id"]])
        st3_json = json.dumps(st3, ensure_ascii=False)
        self.assertNotIn("SECRET_BODY_SENTINEL_2", st3_json)
        self.assertNotIn(query_text, st3_json)

        # Consumed search cannot be re-granted for read
        with self.assertRaises((ValueError, FileNotFoundError)):
            wiki_ctl.grant_read(
                self.session, self.skills_dir, s_grant["run_id"], 2, root=self.root, state=self.state
            )

        # 8. Simulate runtime crash leaving wiki.inflight
        crash_grant = wiki_ctl.grant_search(
            self.session, self.skills_dir, "触发异常", root=self.root, state=self.state
        )
        self.invoke.side_effect = RuntimeError("RAW_RUNTIME_SECRET_ERR")
        with patch.dict(os.environ, crash_grant["env"]):
            failed_msg = self.execute([WIKI, *crash_grant["argv"]])
        self.assertEqual(failed_msg["exit_code"], 1)
        self.assertTrue((self.session / "wiki.inflight").exists())

        st4 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertTrue(st4["blocked_inflight"])

        # Fresh grants blocked while wiki.inflight exists
        grant_before = (self.session / "grant.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "wiki.inflight"):
            wiki_ctl.grant_search(self.session, self.skills_dir, "续查", root=self.root, state=self.state)
        self.assertEqual((self.session / "grant.json").read_bytes(), grant_before)

        # 9. reset-session MUST refuse while release is still active (even with dummy skills_dir!)
        with self.assertRaisesRegex(ValueError, "revoked"):
            wiki_ctl.reset_session(
                self.session, self.skills_dir, confirm_clean=True, root=self.root, state=self.state
            )
        dummy_skills = self.folder / "dummy-skills"
        dummy_skills.mkdir()
        with self.assertRaisesRegex(ValueError, "revoked"):
            wiki_ctl.reset_session(
                self.session, dummy_skills, confirm_clean=True, root=self.root, state=self.state
            )
        other_state = self.folder / "other-state"
        other_state.mkdir()
        (other_state / "active.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            wiki_ctl.reset_session(self.session, self.skills_dir, confirm_clean=True,
                                   root=self.root, state=other_state)
        self.assertEqual((self.session / "grant.json").read_bytes(), grant_before)
        self.assertTrue((self.session / "wiki.inflight").exists())

        # Losing the active entry is not evidence that the installed release was revoked.
        active = self.state / "active.json"
        saved = active.read_bytes()
        active.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "revoked"):
            wiki_ctl.reset_session(self.session, self.skills_dir, confirm_clean=True,
                                   root=self.root, state=self.state)
        active.write_bytes(saved)

        # 10. Revoke release via adapters/publish.py
        rev_plan = installer.preview_revoke(self.state, rid, targets)
        self.assertFalse(rev_plan["conflicts"])
        rev_res = installer.revoke(self.state, rid, targets, rev_plan["approval"])
        self.assertFalse(rev_res["conflicts"])
        self.assertFalse(self.skill.exists())

        # 11. reset-session requires --confirm-clean
        with self.assertRaisesRegex(ValueError, "--confirm-clean"):
            wiki_ctl.reset_session(
                self.session, self.skills_dir, confirm_clean=False, root=self.root, state=self.state
            )
        self.assertTrue((self.session / "wiki.inflight").exists())

        active.rename(self.state / "lost.json")
        with self.assertRaises(ValueError):
            wiki_ctl.reset_session(self.session, self.skills_dir, confirm_clean=True,
                                   root=self.root, state=self.state)
        (self.state / "lost.json").rename(active)
        marker = self.session / "wiki.inflight"
        original = marker.read_bytes()
        for bad_marker in (b"", b"{", b"{}", original.replace(rid.encode(), str(uuid.uuid4()).encode())):
            marker.write_bytes(bad_marker)
            with self.subTest(marker=bad_marker), self.assertRaises(ValueError):
                wiki_ctl.reset_session(self.session, self.skills_dir, confirm_clean=True,
                                       root=self.root, state=self.state)
            self.assertEqual((self.session / "grant.json").read_bytes(), grant_before)
            self.assertEqual(marker.read_bytes(), bad_marker)
        marker.write_bytes(original)

        # 12. reset-session --confirm-clean succeeds after revoke
        reset_res = wiki_ctl.reset_session(
            self.session, self.skills_dir, confirm_clean=True, root=self.root, state=self.state
        )
        self.assertEqual(
            reset_res,
            {
                "session": str(self.session),
                "reset": True,
                "removed": ["wiki.inflight", "grant.json"],
            },
        )
        self.assertFalse((self.session / "wiki.inflight").exists())
        self.assertFalse((self.session / "grant.json").exists())
        self.assertTrue((self.session / "manifest.json").exists())

        st5 = wiki_ctl.status(
            self.session, self.skills_dir, codex_home=self.codex_home, root=self.root, state=self.state
        )
        self.assertIsNone(st5["active_release_id"])
        self.assertFalse(st5["blocked_inflight"])
        self.assertFalse(st5["has_grant"])
        self.assertTrue(st5["manifest_valid"])
        self.assertFalse(st5["manifest_matches_active"])
        self.assertTrue(st5["codex_memories_disabled"])

        # 13. Check the fixture markers in the four managed directories after reset.
        for root_scan in (self.session, self.state, self.codex_home, self.memory_dir):
            for path in root_scan.rglob("*"):
                if path.is_file():
                    raw = path.read_bytes()
                    for secret in (
                        b"SECRET_BODY_SENTINEL_1",
                        b"SECRET_BODY_SENTINEL_2",
                        b"RAW_RUNTIME_SECRET_ERR",
                    ):
                        self.assertNotIn(secret, raw, f"secret leaked in {path}")

        # manifest.json contains no relative source file paths
        manifest_text = (self.session / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn(".md", manifest_text)
        self.assertNotIn(str(self.folder), manifest_text)

    def test_tampered_manifest_blocks_grants_and_is_reported_by_status(self):
        wiki_ctl.init_session(
            self.catalog,
            self.session,
            self.project,
            "sdwan",
            self.home,
            self.config_out,
            codex_home=self.codex_home,
            root=self.root,
            state=self.state,
        )
        targets = json.loads(self.config_out.read_text(encoding="utf-8"))
        plan = installer.preview(self.root, targets, self.state)
        installer.publish(self.root, targets, self.state, plan["approval"])

        # Modify manifest.json after publish
        mpath = self.session / "manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["alias"] = "tampered"
        mpath.write_text(json.dumps(mdata, ensure_ascii=False), encoding="utf-8")

        st = wiki_ctl.status(self.session, self.skills_dir, root=self.root, state=self.state)
        self.assertTrue(st["manifest_valid"])
        self.assertFalse(st["manifest_matches_active"])
        self.assertIsNone(st["codex_memories_disabled"])

        with self.assertRaisesRegex(ValueError, "digest"):
            wiki_ctl.grant_search(self.session, self.skills_dir, "BGP", root=self.root, state=self.state)

    def test_cli_subprocess_strict_json_and_no_abbreviations(self):
        ctl = self.root / "adapters" / "wiki_ctl.py"
        pub = self.root / "adapters" / "publish.py"
        env = {"EXOCORTEX_STATE_DIR": str(self.state)}

        # Abbreviated option must fail closed with strict JSON error
        bad_proc = run(
            [EPUB_PY, "-IB", "-X", "utf8", ctl, "status", "--sess", str(self.session), "--skills-dir", str(self.skills_dir)],
            self.project,
            env=env,
        )
        self.assertEqual(bad_proc.returncode, 1)
        self.assertIn("error", json.loads(bad_proc.stdout))

        # init-session via subprocess
        p_init = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", ctl, "init-session",
                "--catalog", str(self.catalog),
                "--session", str(self.session),
                "--project", str(self.project),
                "--alias", "sdwan",
                "--home", str(self.home),
                "--codex-home", str(self.codex_home),
                "--config-out", str(self.config_out),
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_init.returncode, 0, (p_init.stdout, p_init.stderr))
        init_json = json.loads(p_init.stdout)
        self.assertTrue(init_json["codex_memories_disabled"])

        # preview & publish via subprocess
        p_prev = run(
            [EPUB_PY, "-IB", "-X", "utf8", pub, "preview", "--config", str(self.config_out)],
            self.project,
            env=env,
        )
        self.assertEqual(p_prev.returncode, 0, (p_prev.stdout, p_prev.stderr))
        approval = json.loads(p_prev.stdout)["approval"]

        p_pub = run(
            [EPUB_PY, "-IB", "-X", "utf8", pub, "publish", "--config", str(self.config_out), "--approve", approval],
            self.project,
            env=env,
        )
        self.assertEqual(p_pub.returncode, 0, (p_pub.stdout, p_pub.stderr))
        rid = json.loads(p_pub.stdout)["release_id"]

        # grant-search via subprocess
        p_gs = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", ctl, "grant-search",
                "--session", str(self.session),
                "--skills-dir", str(self.skills_dir),
                "--query", "Active",
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_gs.returncode, 0, (p_gs.stdout, p_gs.stderr))
        gs_json = json.loads(p_gs.stdout)
        self.assertEqual(gs_json["action"], "search")
        self.assertEqual(gs_json["release_id"], rid)

        # status via subprocess
        p_st = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", ctl, "status",
                "--session", str(self.session),
                "--skills-dir", str(self.skills_dir),
                "--codex-home", str(self.codex_home),
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_st.returncode, 0, (p_st.stdout, p_st.stderr))
        st_json = json.loads(p_st.stdout)
        self.assertEqual(st_json["active_release_id"], rid)
        self.assertTrue(st_json["manifest_matches_active"])
        self.assertTrue(st_json["has_grant"])
        self.assertTrue(st_json["codex_memories_disabled"])
        self.assertNotIn("Active", p_st.stdout)

        # reset-session refused while active
        p_rst_fail = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", ctl, "reset-session",
                "--session", str(self.session),
                "--skills-dir", str(self.skills_dir),
                "--confirm-clean",
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_rst_fail.returncode, 1)
        self.assertIn("revoked", json.loads(p_rst_fail.stdout)["error"])

        # revoke & reset-session via subprocess
        p_pr = run(
            [EPUB_PY, "-IB", "-X", "utf8", pub, "preview-revoke", "--config", str(self.config_out), "--release", rid],
            self.project,
            env=env,
        )
        self.assertEqual(p_pr.returncode, 0, (p_pr.stdout, p_pr.stderr))
        rev_approval = json.loads(p_pr.stdout)["approval"]

        p_rv = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", pub, "revoke",
                "--config", str(self.config_out),
                "--release", rid,
                "--approve", rev_approval,
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_rv.returncode, 0, (p_rv.stdout, p_rv.stderr))

        p_rst = run(
            [
                EPUB_PY, "-IB", "-X", "utf8", ctl, "reset-session",
                "--session", str(self.session),
                "--skills-dir", str(self.skills_dir),
                "--confirm-clean",
            ],
            self.project,
            env=env,
        )
        self.assertEqual(p_rst.returncode, 0, (p_rst.stdout, p_rst.stderr))
        self.assertTrue(json.loads(p_rst.stdout)["reset"])


if __name__ == "__main__":
    unittest.main()
