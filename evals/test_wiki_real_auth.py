"""Real-mode wiki authorization, Codex-exclusive binding, and Windows swap retry tests."""
from contextlib import chdir, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "evals"), str(ROOT / "tools")]

from test_files import junction
from test_packages import sandbox_source
from test_publish import create_old, installer, location
from exo.launcher import deliver_wiki
from exo.protocol import check_result
from exo.release import verify_installed
from exo.wiki import denied, lab_binding, real_binding, validate_manifest_data, validate_page, wiki_binding


NAME = "exo-wiki"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestManifestAndPageValidation(unittest.TestCase):
    def setUp(self):
        self.uid = str(uuid.uuid4())
        self.body_a = "# Active/Active 组网\n\n配置路径：`/root/sdwan.conf` 和 `C:\\Program Files\\app` 以及 `\\\\srv\\share`。\n"
        self.body_b = "# BGP/MPLS 切换\n\n步骤说明。\n"
        self.real_pages = [
            dict(id=1, slug="concepts/active-active", title="Active/Active 组网",
                 content_hash="a" * 64, body_sha256=_sha256_text(self.body_a)),
            dict(id=2, slug="concepts/中文_页-1", title="BGP/MPLS 切换",
                 content_hash="B" * 64, body_sha256=_sha256_text(self.body_b)),
        ]
        self.real_manifest = dict(
            synthetic=False, task=self.uid, receiver="codex", alias="sdwan-试点",
            source="wiki-sd-wan", snapshot="c" * 64, pages=self.real_pages,
        )
        self.synth_page = dict(id=1, slug="topic/p1", title="合成页1", content_hash="a" * 64)

    def test_real_manifest_and_pages_valid(self):
        self.assertEqual(validate_manifest_data(self.real_manifest), self.real_manifest)
        for page in self.real_pages:
            self.assertEqual(validate_page(page, synthetic=False), page)
        self.assertEqual(validate_page(self.synth_page, synthetic=True), self.synth_page)

    def test_synthetic_flag_must_be_strict_bool(self):
        for bad_flag in (1, 0, "true", "false", None, [], {}):
            with self.subTest(flag=bad_flag):
                with self.assertRaises(ValueError):
                    validate_manifest_data(dict(self.real_manifest, synthetic=bad_flag))
                with self.assertRaises(ValueError):
                    validate_page(self.real_pages[0], synthetic=bad_flag)

    def test_body_sha256_requirements(self):
        # Real mode requires lowercase 64-hex body_sha256.
        missing = {k: v for k, v in self.real_pages[0].items() if k != "body_sha256"}
        with self.assertRaises(ValueError):
            validate_page(missing, synthetic=False)
        for bad_hash in ("A" * 64, "a" * 63, "a" * 65, "g" * 64, "", 123, None):
            with self.subTest(body_sha256=bad_hash), self.assertRaises(ValueError):
                validate_page(dict(self.real_pages[0], body_sha256=bad_hash), synthetic=False)
        # Extra key rejected in both modes.
        with self.assertRaises(ValueError):
            validate_page(dict(self.real_pages[0], extra="x"), synthetic=False)
        with self.assertRaises(ValueError):
            validate_page(dict(self.synth_page, body_sha256="a" * 64), synthetic=True)

    def test_real_slug_validation(self):
        for good in ("intro", "concepts/active-active", "a/b_2/c-3", "目录/子页_1"):
            with self.subTest(good=good):
                validate_page(dict(self.real_pages[0], slug=good), synthetic=False)
        for bad in ("", "-bad", "concepts/-bad", "concepts//a", "../a", "a/..", "a b", "a:b", "a\\b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_page(dict(self.real_pages[0], slug=bad), synthetic=False)

    def test_real_title_slash_vs_forbidden_paths(self):
        for good in ("Active/Active 组网", "BGP/MPLS 切换", "TCP/IP 协议栈", "L2/L3 转发"):
            with self.subTest(good=good):
                validate_page(dict(self.real_pages[0], title=good), synthetic=False)
                with self.assertRaises(ValueError):
                    validate_page(dict(self.synth_page, title=good), synthetic=True)

        forbidden = (
            "C:\\RAW", "foo\\bar", "C:/a", "c:/x", "说明 C:/a",
            "/root/x", "路径 /root/x", "/home/x", "路径 /home/x",
            "/Users/x", "路径 /Users/x", "~/x", "路径 ~/x",
            "../x", "a/../x", "a/..", "/etc", " /etc",
            "a\nb", "a\x00b", "a\x1fb", "a\x7fb", "", "   ", "a" * 161,
        )
        for bad in forbidden:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_page(dict(self.real_pages[0], title=bad), synthetic=False)

    def test_manifest_uniqueness_and_field_checks(self):
        dup_id = [self.real_pages[0], dict(self.real_pages[1], id=1)]
        dup_slug = [self.real_pages[0], dict(self.real_pages[1], slug=self.real_pages[0]["slug"])]
        for bad in (
            dict(pages=dup_id), dict(pages=dup_slug), dict(pages=[]),
            dict(source="default"), dict(source="BadCase"), dict(source="--all"),
            dict(receiver="claude"), dict(alias="--help"), dict(alias="a/b"),
            dict(snapshot="A" * 64), dict(snapshot="abc"), dict(task="not-a-uuid"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_manifest_data(dict(self.real_manifest, **bad))
        with self.assertRaises(ValueError):
            validate_manifest_data(dict(self.real_manifest, extra=1))
        missing = {k: v for k, v in self.real_manifest.items() if k != "snapshot"}
        with self.assertRaises(ValueError):
            validate_manifest_data(missing)


class RealWikiBase(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-real-wiki-"))).resolve()
        self.fake_temp = self.folder / "fake-temp"
        self.fake_temp.mkdir()
        self.workspace = self.folder / "outside-temp"
        self.workspace.mkdir()
        self.enterContext(patch.object(tempfile, "tempdir", str(self.fake_temp)))

        self.uid = str(uuid.uuid4())
        self.root = self.workspace / "checkout"
        sandbox_source(self.root)
        self.execute = runpy.run_path(str(self.root / "tools/run_tool.py"))["execute"]

        self.profile = self.workspace / "profile"
        self.profile.mkdir()
        self.project = self.workspace / "project"
        self.project.mkdir()
        self.session = self.workspace / "session"
        self.session.mkdir()
        self.codex_home = self.workspace / "codex-home"
        self.codex_home.mkdir()
        self.state = self.workspace / "state"
        self.snapshots = self.workspace / "snapshots"
        self.snapshots.mkdir()
        self.memory = self.workspace / "memory"
        self.memory.mkdir()

        self.body_1 = (
            "# Active/Active 组网\n\n"
            "Linux 配置位于 `/root/sdwan.conf`，Windows 路径为 `C:\\Program Files\\app`，"
            "UNC 示例为 `\\\\fileserver\\share`。\n"
        )
        self.body_2 = "# BGP/MPLS 切换\n\n主备切换步骤。\n"
        self.pages = [
            dict(id=1, slug="concepts/active-active", title="Active/Active 组网",
                 content_hash="a" * 64, body_sha256=_sha256_text(self.body_1)),
            dict(id=2, slug="concepts/bgp-mpls", title="BGP/MPLS 切换",
                 content_hash="b" * 64, body_sha256=_sha256_text(self.body_2)),
        ]
        self.manifest = dict(
            synthetic=False, task=self.uid, receiver="codex", alias="sdwan",
            source="wiki-sd-wan", snapshot="c" * 64, pages=self.pages,
        )
        self.save_manifest()

        self.skill = self.codex_home / "skills" / NAME
        self.config = dict(
            home=str(self.profile), project=str(self.project),
            wiki_session=str(self.session), codex_home=str(self.codex_home),
            locations=[location("codex", self.skill.parent, NAME)],
        )

    def save_manifest(self):
        (self.session / "manifest.json").write_text(
            json.dumps(self.manifest, ensure_ascii=False), encoding="utf-8"
        )


class TestRealBindingAndPublish(RealWikiBase):
    def setUp(self):
        super().setUp()
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ("EXOCORTEX_TEST_MODE", "EXOCORTEX_MEMORY_DIR", "EXO_WIKI_SNAPSHOTS")}
        self.enterContext(patch.dict(os.environ, clean_env, clear=True))

    @unittest.skipUnless(os.name == "nt", "Windows UNC paths")
    def test_wiki_preview_rejects_remote_locations_before_resolution(self):
        remote = Path(r"\\example.invalid\share\tools")
        resolve = Path.resolve

        def local_only(path, *args, **kwargs):
            if path.drive == remote.drive:
                raise AssertionError("attempted to resolve a remote path")
            return resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", local_only):
            for key in ("project", "home", "codex_home", "wiki_session", "memory_dir"):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    installer.preview(self.root, dict(self.config, **{key: str(remote)}), self.state)
            with patch.dict(os.environ, {"EXOCORTEX_STATE_DIR": str(remote)}), self.assertRaises(ValueError):
                verify_installed(self.root, NAME, self.root / "skills" / NAME)

    def test_accepts_codex_exclusive_targets_outside_temp(self):
        # Confirm our workspace is truly outside tempfile.gettempdir(), so lab_binding rejects it.
        with self.assertRaises(ValueError):
            lab_binding(self.root, self.config, self.state, self.profile / ".codex" / "skills")

        child_codex = self.profile / "isolated-codex"
        cases = (
            ("codex_home_sibling", dict(self.config)),
            ("codex_home_under_profile", dict(
                home=str(self.profile), project=str(self.project),
                wiki_session=str(self.session), codex_home=str(child_codex),
                locations=[location("codex", child_codex / "skills", NAME)],
            )),
            ("home_dot_codex", dict(
                home=str(self.profile), project=str(self.project),
                wiki_session=str(self.session),
                locations=[location("codex", self.profile / ".codex" / "skills", NAME)],
            )),
            ("project_dot_codex", dict(
                home=str(self.profile), project=str(self.project),
                wiki_session=str(self.session),
                locations=[location("codex", self.project / ".codex" / "skills", NAME)],
            )),
        )
        for label, cfg in cases:
            with self.subTest(label=label):
                state = self.workspace / f"state-{label}"
                plan = installer.preview(self.root, cfg, state)
                self.assertFalse(plan["blocked"] or plan["shadows"])
                self.assertIs(plan["targets"][0]["wiki"]["synthetic"], False)
                rid = installer.publish(self.root, cfg, state, plan["approval"])["release_id"]
                rev = installer.preview_revoke(state, rid, cfg)
                res = installer.revoke(state, rid, cfg, rev["approval"])
                self.assertFalse(res["conflicts"])

    def test_rejects_shared_agents_and_arbitrary_directories(self):
        for bad_dir in (
            self.profile / ".agents" / "skills",
            self.project / ".agents" / "skills",
            self.workspace / "custom" / "skills",
            self.project / "other" / "skills",
        ):
            with self.subTest(bad_dir=bad_dir), self.assertRaises(ValueError):
                cfg = dict(
                    home=str(self.profile), project=str(self.project),
                    wiki_session=str(self.session),
                    locations=[location("codex", bad_dir, NAME)],
                )
                installer.preview(self.root, cfg, self.state)

        # Junction from codex_home/skills -> .agents/skills must be rejected.
        agents = self.profile / ".agents" / "skills"
        agents.mkdir(parents=True)
        junc_home = self.workspace / "junc-codex-home"
        junc_home.mkdir()
        junction(agents, junc_home / "skills")
        cfg = dict(
            home=str(self.profile), project=str(self.project),
            wiki_session=str(self.session), codex_home=str(junc_home),
            locations=[location("codex", junc_home / "skills", NAME)],
        )
        with self.assertRaises(ValueError):
            installer.preview(self.root, cfg, self.state)

    def test_rejects_directory_overlaps_and_non_canonical_paths(self):
        # Overlapping session with project / root / state / codex_home / profile
        nested_in_project = self.project / "nested-session"
        nested_in_project.mkdir()
        (nested_in_project / "manifest.json").write_bytes((self.session / "manifest.json").read_bytes())
        nested_in_root = self.root / "nested-session"
        nested_in_root.mkdir()
        (nested_in_root / "manifest.json").write_bytes((self.session / "manifest.json").read_bytes())
        nested_in_codex = self.codex_home / "nested-session"
        nested_in_codex.mkdir()
        (nested_in_codex / "manifest.json").write_bytes((self.session / "manifest.json").read_bytes())
        (self.profile / "manifest.json").write_bytes((self.session / "manifest.json").read_bytes())

        for label, cfg, st in (
            ("session_in_project", dict(self.config, wiki_session=str(nested_in_project)), self.state),
            ("session_in_root", dict(self.config, wiki_session=str(nested_in_root)), self.state),
            ("session_in_codex", dict(self.config, wiki_session=str(nested_in_codex)), self.state),
            ("session_is_profile", dict(self.config, wiki_session=str(self.profile)), self.state),
            ("project_is_profile", dict(self.config, project=str(self.profile)), self.state),
            ("state_in_session", dict(self.config), self.session / "state"),
            ("state_in_project", dict(self.config), self.project / "state"),
            ("codex_is_profile", dict(self.config, codex_home=str(self.profile)), self.state),
            ("codex_is_project", dict(self.config, codex_home=str(self.project)), self.state),
            ("codex_in_root", dict(self.config, codex_home=str(self.root / "ch")), self.state),
            ("codex_in_project", dict(self.config, codex_home=str(self.project / "ch")), self.state),
            ("codex_in_state", dict(self.config, codex_home=str(self.state / "ch")), self.state),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                installer.preview(self.root, cfg, st)

        # Session overlapping EXO_WIKI_SNAPSHOTS or EXOCORTEX_MEMORY_DIR
        for env_key in ("EXO_WIKI_SNAPSHOTS", "EXOCORTEX_MEMORY_DIR"):
            for bad_env in (self.session, self.session / "sub", self.session.parent):
                with self.subTest(env_key=env_key, bad_env=bad_env):
                    with patch.dict(os.environ, {env_key: str(bad_env)}):
                        with self.assertRaises(ValueError):
                            installer.preview(self.root, self.config, self.state)

        # Junction session rejected
        junc_session = self.workspace / "junc-session"
        junction(self.session, junc_session)
        with self.assertRaises(ValueError):
            installer.preview(self.root, dict(self.config, wiki_session=str(junc_session)), self.state)

        # Missing profile / project rejected
        with self.assertRaises(ValueError):
            installer.preview(self.root, dict(self.config, home=str(self.workspace / "missing-home")), self.state)
        with self.assertRaises(ValueError):
            installer.preview(self.root, dict(self.config, project=str(self.workspace / "missing-proj")), self.state)

    def test_rejects_memory_dir_in_config_and_test_mode(self):
        with self.assertRaises(ValueError):
            installer.preview(self.root, dict(self.config, memory_dir=str(self.memory)), self.state)
        with patch.dict(os.environ, {"EXOCORTEX_TEST_MODE": "1"}):
            with self.assertRaises(ValueError):
                installer.preview(self.root, self.config, self.state)

    def test_binding_mode_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            lab_binding(self.root, self.config, self.state, self.profile / ".codex" / "skills")
        synth_manifest = dict(
            synthetic=True, task=self.uid, receiver="codex", alias="synth",
            source="red", snapshot="c" * 64,
            pages=[dict(id=1, slug="p1", title="合成页1", content_hash="a" * 64)],
        )
        (self.session / "manifest.json").write_text(json.dumps(synth_manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            real_binding(self.root, self.config, self.state, self.codex_home / "skills")
        # wiki_binding dispatches synthetic manifest to lab_binding, which rejects outside %TEMP%.
        with self.assertRaises(ValueError):
            wiki_binding(self.root, self.config, self.state, self.codex_home / "skills")

    def test_codex_home_observer_detects_shadow(self):
        create_old(self.codex_home / "skills" / NAME)
        cfg = dict(
            home=str(self.profile), project=str(self.project),
            wiki_session=str(self.session), codex_home=str(self.codex_home),
            locations=[location("codex", self.profile / ".codex" / "skills", NAME)],
        )
        plan = installer.preview(self.root, cfg, self.state)
        self.assertEqual(len(plan["shadows"]), 1)
        self.assertEqual(plan["shadows"][0]["path"], str(self.codex_home / "skills" / NAME))


class TestRealAuthorizeAndExecute(RealWikiBase):
    def setUp(self):
        super().setUp()
        base_env = {k: v for k, v in os.environ.items()
                    if k not in ("EXOCORTEX_TEST_MODE", "EXOCORTEX_MEMORY_DIR", "EXO_WIKI_SNAPSHOTS")}
        base_env.update(
            EXOCORTEX_HOME=str(self.root),
            EXOCORTEX_STATE_DIR=str(self.state),
            EXOCORTEX_SKILL_SOURCE=str(self.skill),
            EXOCORTEX_WIKI_SESSION=str(self.session),
            EXOCORTEX_WIKI_TASK=self.uid,
            EXOCORTEX_WIKI_RECEIVER="codex",
            EXO_WIKI_SNAPSHOTS=str(self.snapshots),
        )
        self.enterContext(patch.dict(os.environ, base_env, clear=True))
        self.enterContext(chdir(self.project))
        self.invoke = Mock(return_value=[1, 2])
        self.enterContext(patch.dict(sys.modules, {"exo.wiki_runtime": Mock(invoke=self.invoke)}))
        self.read_1 = dict(source_id="wiki-sd-wan", id=1, slug="concepts/active-active",
                           resolved_slug=None, content_hash="a" * 64, body=self.body_1)

        plan = installer.preview(self.root, self.config, self.state)
        self.assertFalse(plan["blocked"] or plan["shadows"])
        self.release = installer.publish(self.root, self.config, self.state, plan["approval"])["release_id"]

    def grant(self, query="组网", *, select=None, search=None):
        uid = str(uuid.uuid4())
        grant = dict(release_id=self.release, task=self.uid, receiver="codex", run_id=uid, alias="sdwan")
        if select is None:
            grant.update(query=query)
            option = ["--query", query]
        else:
            grant.update(select=select, search_run_id=search)
            option = ["--select", str(select)]
        data = json.dumps(grant).encode()
        (self.session / "grant.json").write_bytes(data)
        os.environ["EXOCORTEX_WIKI_GRANT"] = hashlib.sha256(data).hexdigest()
        return ["--run-id", uid, "--alias", "sdwan", *option]

    def deliver(self, args, msg):
        output = io.StringIO()
        output.buffer = io.BytesIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            check_result(args[1], msg["exit_code"], json.dumps(msg), tool=NAME, argv=args,
                         installation=verify_installed(self.root, NAME, self.skill),
                         home=self.root, wiki_delivery=deliver_wiki)
        self.assertEqual(exited.exception.code, 0)
        self.assertEqual(json.loads(output.buffer.getvalue()), msg)

    def test_real_read_delivers_technical_paths_when_body_sha256_matches(self):
        search_args = self.grant("Active")
        search_msg = self.execute([NAME, *search_args])
        self.assertEqual(search_msg["exit_code"], 0, search_msg)
        self.deliver(search_args, search_msg)
        self.assertEqual(search_msg["result"], dict(
            alias="sdwan", more="unknown",
            items=[dict(number=1, title="Active/Active 组网"), dict(number=2, title="BGP/MPLS 切换")],
        ))

        self.invoke.return_value = self.read_1
        read_args = self.grant(select=1, search=search_args[1])
        read_msg = self.execute([NAME, *read_args])
        self.assertEqual(read_msg["exit_code"], 0, read_msg)
        self.deliver(read_args, read_msg)
        self.assertEqual(read_msg["result"], dict(
            alias="sdwan", number=1, title="Active/Active 组网",
            snapshot="c" * 64, content_hash="a" * 64, body=self.body_1,
        ))
        self.assertIn("/root/sdwan.conf", read_msg["result"]["body"])
        self.assertIn("C:\\Program Files\\app", read_msg["result"]["body"])
        self.assertIn("\\\\fileserver\\share", read_msg["result"]["body"])

    def test_real_read_rejects_unverified_identity_even_with_correct_body(self):
        cases = {
            "bare": self.body_1,
            "incomplete": {k: v for k, v in self.read_1.items() if k != "resolved_slug"},
            "extra": dict(self.read_1, diagnostics="RAW_SECRET"),
            "source": dict(self.read_1, source_id="other"),
            "page": dict(self.read_1, id=2),
            "boolean": dict(self.read_1, id=True),
            "float": dict(self.read_1, id=1.0),
            "slug": dict(self.read_1, slug="concepts/bgp-mpls"),
            "redirect": dict(self.read_1, resolved_slug="concepts/active-active"),
            "false": dict(self.read_1, resolved_slug=False),
            "hash": dict(self.read_1, content_hash="b" * 64),
        }
        for case, response in cases.items():
            with self.subTest(case=case):
                self.invoke.return_value = [1]
                search_args = self.grant("Active")
                self.deliver(search_args, self.execute([NAME, *search_args]))
                self.invoke.return_value = response
                read_args = self.grant(select=1, search=search_args[1])
                self.assertEqual(self.execute([NAME, *read_args]), denied(read_args[1]))
                self.invoke.assert_called_with("c" * 64, "wiki-sd-wan", self.pages, "read", 1)

    def test_real_read_rejects_tampered_body_without_leaking(self):
        search_args = self.grant("Active")
        search_msg = self.execute([NAME, *search_args])
        self.assertEqual(search_msg["exit_code"], 0)
        self.deliver(search_args, search_msg)

        self.invoke.return_value = dict(self.read_1, body=self.body_1 + "\nTAMPERED_SECRET_PAYLOAD")
        read_args = self.grant(select=1, search=search_args[1])
        read_msg = self.execute([NAME, *read_args])
        self.assertEqual(read_msg, denied(read_args[1]))
        self.assertNotIn("result", read_msg)
        self.assertNotIn("TAMPERED_SECRET_PAYLOAD", json.dumps(read_msg, ensure_ascii=False))

    def test_real_read_rejects_blank_or_non_string_body(self):
        for bad_body in ("", "   \n\t  ", None, 123, ["text"]):
            with self.subTest(bad_body=bad_body):
                self.invoke.return_value = [1]
                search_args = self.grant("Active")
                search_msg = self.execute([NAME, *search_args])
                self.assertEqual(search_msg["exit_code"], 0)
                self.deliver(search_args, search_msg)

                self.invoke.return_value = dict(self.read_1, body=bad_body)
                read_args = self.grant(select=1, search=search_args[1])
                read_msg = self.execute([NAME, *read_args])
                self.assertEqual(read_msg, denied(read_args[1]))

    def test_memory_dir_coexistence_and_rejections(self):
        # Non-overlapping canonical EXOCORTEX_MEMORY_DIR is allowed in real mode.
        with patch.dict(os.environ, {"EXOCORTEX_MEMORY_DIR": str(self.memory)}):
            search_args = self.grant("Active")
            search_msg = self.execute([NAME, *search_args])
            self.assertEqual(search_msg["exit_code"], 0, search_msg)
            self.deliver(search_args, search_msg)

            self.invoke.return_value = self.read_1
            read_args = self.grant(select=1, search=search_args[1])
            read_msg = self.execute([NAME, *read_args])
            self.assertEqual(read_msg["exit_code"], 0, read_msg)
            self.deliver(read_args, read_msg)
        self.assertEqual(list(self.memory.iterdir()), [])

        # Overlapping or invalid EXOCORTEX_MEMORY_DIR is rejected.
        junc_mem = self.workspace / "junc-mem"
        junction(self.memory, junc_mem)
        bad_envs = (
            dict(EXOCORTEX_MEMORY_DIR=str(self.session)),
            dict(EXOCORTEX_MEMORY_DIR=str(self.session / "sub")),
            dict(EXOCORTEX_MEMORY_DIR=str(self.session.parent)),
            dict(EXOCORTEX_MEMORY_DIR=str(self.snapshots)),
            dict(EXOCORTEX_MEMORY_DIR=str(self.snapshots / "sub")),
            dict(EXOCORTEX_MEMORY_DIR=str(self.snapshots.parent)),
            dict(EXOCORTEX_MEMORY_DIR=str(junc_mem)),
            dict(EXOCORTEX_MEMORY_DIR="relative/memory"),
            dict(EXOCORTEX_TEST_MODE="1"),
            dict(EXOCORTEX_MEMORY_DIR=str(self.memory), EXOCORTEX_TEST_MODE="1"),
        )
        calls_before = self.invoke.call_count
        for extra in bad_envs:
            with self.subTest(extra=extra), patch.dict(os.environ, extra):
                args = self.grant("Active")
                msg = self.execute([NAME, *args])
                self.assertEqual(msg, denied(args[1]))
        self.assertEqual(self.invoke.call_count, calls_before)

    def test_pin_synthetic_mismatch_rejected(self):
        active_path = self.state / "active.json"
        active = json.loads(active_path.read_text(encoding="utf-8"))
        for bad_pin in (True, 0, None):
            with self.subTest(bad_pin=bad_pin):
                if bad_pin is None:
                    active[str(self.skill)]["wiki"].pop("synthetic", None)
                else:
                    active[str(self.skill)]["wiki"]["synthetic"] = bad_pin
                active_path.write_text(json.dumps(active, ensure_ascii=False), encoding="utf-8")
                args = self.grant("Active")
                msg = self.execute([NAME, *args])
                self.assertEqual(msg, denied(args[1]))

    def test_synthetic_mode_still_rejects_path_body_and_memory_dir(self):
        lab = self.fake_temp / "synth-lab"
        lab.mkdir()
        root = self.workspace / "synth-checkout"
        sandbox_source(root)
        execute = runpy.run_path(str(root / "tools/run_tool.py"))["execute"]
        project = lab / "project"
        session = lab / "session"
        state = lab / "state"
        profile = lab / "profile"
        project.mkdir()
        session.mkdir()
        skill = profile / ".codex" / "skills" / NAME
        uid = str(uuid.uuid4())
        pages = [dict(id=1, slug="topic/p1", title="合成页1", content_hash="a" * 64)]
        manifest = dict(synthetic=True, task=uid, receiver="codex", alias="样本",
                        source="red", snapshot="b" * 64, pages=pages)
        (session / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        cfg = dict(home=str(profile), project=str(project), wiki_session=str(session),
                   locations=[location("codex", skill.parent, NAME)])
        plan = installer.preview(root, cfg, state)
        self.assertIs(plan["targets"][0]["wiki"]["synthetic"], True)
        rid = installer.publish(root, cfg, state, plan["approval"])["release_id"]

        mock_invoke = Mock(return_value=[1])
        env = dict(
            EXOCORTEX_HOME=str(root), EXOCORTEX_STATE_DIR=str(state),
            EXOCORTEX_SKILL_SOURCE=str(skill), EXOCORTEX_WIKI_SESSION=str(session),
            EXOCORTEX_WIKI_TASK=uid, EXOCORTEX_WIKI_RECEIVER="codex",
        )
        with patch.dict(os.environ, env, clear=True), chdir(project), \
                patch.dict(sys.modules, {"exo.wiki_runtime": Mock(invoke=mock_invoke)}):
            def make_grant(query=None, select=None, search=None):
                gid = str(uuid.uuid4())
                g = dict(release_id=rid, task=uid, receiver="codex", run_id=gid, alias="样本")
                if select is None:
                    g.update(query=query)
                    opt = ["--query", query]
                else:
                    g.update(select=select, search_run_id=search)
                    opt = ["--select", str(select)]
                raw = json.dumps(g).encode()
                (session / "grant.json").write_bytes(raw)
                os.environ["EXOCORTEX_WIKI_GRANT"] = hashlib.sha256(raw).hexdigest()
                return ["--run-id", gid, "--alias", "样本", *opt]

            # Synthetic mode still rejects EXOCORTEX_MEMORY_DIR even when non-overlapping.
            with patch.dict(os.environ, {"EXOCORTEX_MEMORY_DIR": str(self.memory)}):
                args = make_grant("关键词")
                self.assertEqual(execute([NAME, *args]), denied(args[1]))

            # Synthetic mode still rejects body containing /root/, C:\, or \\.
            for leaky in ("/root/sdwan.conf", "C:\\Program Files\\app", "\\\\srv\\share"):
                with self.subTest(leaky=leaky):
                    mock_invoke.return_value = [1]
                    s_args = make_grant("关键词")
                    s_msg = execute([NAME, *s_args])
                    self.assertEqual(s_msg["exit_code"], 0)
                    out = io.StringIO()
                    out.buffer = io.BytesIO()
                    with redirect_stdout(out), self.assertRaises(SystemExit) as ex:
                        check_result(s_args[1], 0, json.dumps(s_msg), tool=NAME, argv=s_args,
                                     installation=verify_installed(root, NAME, skill),
                                     home=root, wiki_delivery=deliver_wiki)
                    self.assertEqual(ex.exception.code, 0)

                    mock_invoke.return_value = leaky
                    r_args = make_grant(select=1, search=s_args[1])
                    self.assertEqual(execute([NAME, *r_args]), denied(r_args[1]))


class TestPublishSwapRetry(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="exo-swap-"))).resolve()
        self.skills_dir = self.folder / "host" / "skills"
        self.skills_dir.mkdir(parents=True)
        self.target = self.skills_dir / "epub-to-pdf"
        create_old(self.target, b"original")
        self.expected = installer._snapshot(self.target)
        self.new_files = {"SKILL.md": b"---\nname: epub-to-pdf\ndescription: new\n---\nnew", "launch.py": b"pass\n"}

    def _win_perm(self, winerror):
        return PermissionError(13, f"WinError {winerror}", None, winerror)

    def test_windows_transient_winerror_5_and_32_retry_succeeds(self):
        real_rename = Path.rename
        for winerror in (5, 32):
            for fail_on in ("old", "staged"):
                with self.subTest(winerror=winerror, fail_on=fail_on):
                    target = self.skills_dir / f"skill-{winerror}-{fail_on}"
                    create_old(target, b"old")
                    expected = installer._snapshot(target)
                    failures_left = [2]

                    def flaky_rename(path_self, dst):
                        matches = (path_self == target) if fail_on == "old" else (dst == target)
                        if matches and failures_left[0] > 0:
                            failures_left[0] -= 1
                            raise self._win_perm(winerror)
                        return real_rename(path_self, dst)

                    sleeps = []
                    with patch.object(installer.os, "name", "nt"), \
                            patch.object(installer.time, "sleep", side_effect=sleeps.append), \
                            patch.object(Path, "rename", flaky_rename):
                        installer._swap(target, self.new_files, expected)

                    self.assertEqual(len(sleeps), 2)
                    self.assertTrue(all(0 < s <= 0.2 for s in sleeps))
                    self.assertEqual((target / "launch.py").read_bytes(), b"pass\n")

    def test_non_transient_errors_fail_immediately_and_preserve_existing(self):
        real_rename = Path.rename
        errors = (
            FileExistsError(17, "Cannot create a file when that file already exists", None, 183),
            PermissionError(13, "other winerror", None, 183),
            PermissionError(13, "no winerror"),
            FileNotFoundError(2, "missing"),
        )
        for err in errors:
            with self.subTest(err=repr(err)):
                target = self.skills_dir / f"imm-{abs(hash(repr(err)))}"
                create_old(target, b"keep-me")
                expected = installer._snapshot(target)
                staged_calls = [0]

                def fail_staged(path_self, dst):
                    if dst == target and path_self.name == "new":
                        staged_calls[0] += 1
                        raise err
                    return real_rename(path_self, dst)

                sleeps = []
                with patch.object(installer.os, "name", "nt"), \
                        patch.object(installer.time, "sleep", side_effect=sleeps.append), \
                        patch.object(Path, "rename", fail_staged):
                    with self.assertRaises(type(err)):
                        installer._swap(target, self.new_files, expected)

                self.assertEqual(staged_calls[0], 1)
                self.assertEqual(sleeps, [])
                self.assertEqual(installer._snapshot(target), expected)

    def test_exhausted_retries_and_rollback_retry_preserve_existing(self):
        real_rename = Path.rename

        # Exhausted on initial path.rename(old)
        attempts = [0]
        def always_fail_old(path_self, dst):
            if path_self == self.target:
                attempts[0] += 1
                raise self._win_perm(5)
            return real_rename(path_self, dst)

        sleeps = []
        with patch.object(installer.os, "name", "nt"), \
                patch.object(installer.time, "sleep", side_effect=sleeps.append), \
                patch.object(Path, "rename", always_fail_old):
            with self.assertRaises(PermissionError):
                installer._swap(self.target, self.new_files, self.expected)
        self.assertEqual(attempts[0], 10)
        self.assertEqual(len(sleeps), 9)
        self.assertEqual(installer._snapshot(self.target), self.expected)

        # Exhausted on staged.rename(path), and rollback old.rename(path) hits transient WinError 32 once
        staged_attempts = [0]
        rollback_failures = [1]
        def fail_staged_flaky_rollback(path_self, dst):
            if dst == self.target and path_self.name == "new":
                staged_attempts[0] += 1
                raise self._win_perm(32)
            if dst == self.target and path_self.name == "old" and rollback_failures[0] > 0:
                rollback_failures[0] -= 1
                raise self._win_perm(32)
            return real_rename(path_self, dst)

        sleeps = []
        with patch.object(installer.os, "name", "nt"), \
                patch.object(installer.time, "sleep", side_effect=sleeps.append), \
                patch.object(Path, "rename", fail_staged_flaky_rollback):
            with self.assertRaises(PermissionError):
                installer._swap(self.target, self.new_files, self.expected)
        self.assertEqual(staged_attempts[0], 10)
        self.assertEqual(len(sleeps), 10)  # 9 for staged + 1 for rollback
        self.assertEqual(installer._snapshot(self.target), self.expected)

    def test_non_windows_fails_immediately_on_attempt_one(self):
        attempts = [0]
        def fail_once(path_self, dst):
            attempts[0] += 1
            raise self._win_perm(5)

        dst = self.folder / "moved"
        sleeps = []
        with patch.object(installer.os, "name", "posix"), \
                patch.object(installer.time, "sleep", side_effect=sleeps.append), \
                patch.object(Path, "rename", fail_once):
            with self.assertRaises(PermissionError):
                installer._rename_path(self.target, dst)
        self.assertEqual(attempts[0], 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(installer._snapshot(self.target), self.expected)


if __name__ == "__main__":
    unittest.main()
