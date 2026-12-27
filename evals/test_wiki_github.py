"""Offline unit tests for adapters/wiki_github_remote.py and adapters/wiki_github.py (Tasks 1.1-1.3, 2.1, 3.1, 3.2)."""
from email.message import Message
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener
import socket

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT / "tools"), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from adapters import wiki_github, wiki_github_remote as remote
from adapters import wiki_version_files as files, wiki_version_git as git, wiki_versions as versions
from adapters.wiki_version_files import Refused


FAKE_PERSONAL_TOKEN = "github_pat_11PERSONALTESTSECRET0123456789ABCDEF"
FAKE_COMPANY_TOKEN = "gho_COMPANYTESTSECRET0123456789ABCDEF"
OID_1 = "1" * 40
OID_2 = "2" * 40


def _outside_temp_root() -> str:
    outside = os.environ.get("EXOCORTEX_EVAL_OUTSIDE")
    if outside:
        return outside
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return str(Path(os.environ["LOCALAPPDATA"]) / "Temp")
    return str(ROOT.parent)


def _remove_readonly(func, path, exc):
    if os.name != "nt" or func not in (os.remove, os.unlink):
        raise exc[1]
    os.chmod(path, stat.S_IWRITE)
    func(path)


class FakeHttpResponse:
    def __init__(self, body: bytes, *, status: int = 200, headers: dict[str, str] | list[tuple[str, str]] | None = None):
        self._buf = io.BytesIO(body)
        self.status = status
        msg = Message()
        if isinstance(headers, dict):
            for k, v in headers.items():
                msg[k] = v
        elif headers is not None:
            for k, v in headers:
                msg[k] = v
        self.headers = msg
        self.closed = False

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def getcode(self) -> int:
        return self.status

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    def __init__(self, handler):
        self._handler = handler
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append((req.full_url, dict(req.header_items()), timeout))
        return self._handler(req, timeout)


class FakeMetadataClient:
    def __init__(
        self,
        *,
        user="alice",
        repo=None,
        collaborators=None,
        teams=None,
        refs=None,
        raw_github_shape=False,
    ):
        self.user = user
        self.repo = repo
        self.collaborators = collaborators if collaborators is not None else [{"login": "alice", "role": "admin"}]
        self.teams = teams if teams is not None else []
        self.refs = refs if refs is not None else {}
        self.raw_github_shape = raw_github_shape
        self.calls = []

    def get_authenticated_user(self, token):
        self.calls.append(("user", token))
        return {"login": self.user} if self.raw_github_shape else self.user

    def get_repository(self, owner, repo, token):
        self.calls.append(("repo", owner, repo))
        if self.repo is not None:
            return self.repo
        if self.raw_github_shape:
            return {
                "id": 4242,
                "full_name": f"{owner}/{repo}",
                "owner": {"login": owner, "type": "User"},
                "visibility": "private",
                "fork": False,
                "archived": False,
                "size": 16,
            }
        return {
            "repo_id": 4242,
            "full_name": f"{owner}/{repo}",
            "owner_login": owner,
            "owner_type": "User",
            "visibility": "private",
            "is_fork": False,
            "archived": False,
            "size_kib": 16,
        }

    def list_collaborators(self, owner, repo, token):
        self.calls.append(("collaborators", owner, repo))
        return list(self.collaborators)

    def list_teams(self, owner, repo, token):
        self.calls.append(("teams", owner, repo))
        return list(self.teams)

    def list_refs(self, owner, repo, token):
        self.calls.append(("refs", owner, repo))
        return dict(self.refs)


class TestValidationAndTokens(unittest.TestCase):
    def test_constants_and_extra_token_regex(self):
        self.assertEqual(remote.GITHUB_HOST, "github.com")
        self.assertEqual(remote.API_BASE, "https://api.github.com")
        self.assertEqual(remote.MAX_API_BYTES, 2 * 1024 * 1024)
        self.assertEqual(remote.MAX_PAGES, 20)
        self.assertEqual(remote.MAX_REMOTE_SIZE_KIB, 256 * 1024)
        self.assertEqual(remote.MAX_PACK_BYTES, 128 * 1024 * 1024)
        self.assertEqual(
            remote.TOKEN_ENV,
            {"personal": "EXO_GITHUB_PERSONAL_TOKEN", "company": "EXO_GITHUB_COMPANY_TOKEN"},
        )
        for sample in [
            "github_pat_11ABCDEF0123456789_xyz987654321",
            "gho_0123456789abcdefghij",
            "ghu_0123456789ABCDEFGHIJ",
            "ghs_0123456789abcdefghij1234",
            "ghr_0123456789abcdefghij5678",
            "我的令牌github_pat_11ABCDEF0123456789_xyz987654321",
            "gho_0123456789abcdefghij请勿泄露",
            "gho_0123456789abcdefghij_backup",
            "目录/令牌github_pat_11ABCDEF0123456789_xyz987654321说明.md",
            "凭证gho_0123456789abcdefghij_backup.md",
        ]:
            self.assertIsNotNone(remote.EXTRA_TOKEN_RE.search(sample), sample)
        for benign in [
            "ghp_short",
            "github_pat_short",
            "gho_12345",
            "normal_text_word",
            "prefix_gho_0123456789abcdefghij",
            "xgithub_pat_11ABCDEF0123456789_xyz987654321",
        ]:
            self.assertIsNone(remote.EXTRA_TOKEN_RE.search(benign), benign)

    def test_validate_target_valid_and_invalid(self):
        for target, expected in [
            ("alice/wiki-backup", ("alice", "wiki-backup")),
            ("Acme-Org/wiki_v1.2", ("Acme-Org", "wiki_v1.2")),
            ("a/b", ("a", "b")),
            ("u" * 39 + "/" + "r" * 100, ("u" * 39, "r" * 100)),
        ]:
            with self.subTest(target=target):
                self.assertEqual(remote.validate_target(target), expected)

        bad_targets = [
            "",
            "alice",
            "alice/wiki/extra",
            "/wiki",
            "alice/",
            "-alice/wiki",
            "alice-/wiki",
            "al--ice/wiki",
            "al.ice/wiki",
            "al_ice/wiki",
            "u" * 40 + "/wiki",
            "alice/" + "r" * 101,
            "alice/.",
            "alice/..",
            "alice/.hidden",
            "alice/trailing.",
            "alice/a..b",
            "alice/wiki.git",
            "alice/wiki.GIT",
            "https://github.com/alice/wiki",
            "file:///alice/wiki",
            "user:pass@github.com/alice/wiki",
            "alice/wiki\n",
            "alice/wi ki",
            "alice/wiki\x00",
            f"alice/{FAKE_PERSONAL_TOKEN}",
            None,
        ]
        for target in bad_targets:
            with self.subTest(target=target):
                with self.assertRaises(Refused) as ctx:
                    remote.validate_target(target)
                self.assertEqual(ctx.exception.report["error"], "invalid_target")
                self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

    def test_validate_branch_valid_and_invalid(self):
        for branch in ["wiki", "main", "backup/wiki-v1", "release_2026.1", "a" * 128]:
            with self.subTest(branch=branch):
                self.assertEqual(remote.validate_branch(branch), branch)

        bad_branches = [
            "",
            "a" * 129,
            "refs/heads/wiki",
            "REFS/heads/wiki",
            "HEAD",
            "@",
            "a..b",
            "a//b",
            "a@{0}",
            "a~1",
            "a^1",
            "a:b",
            "a*b",
            "a?b",
            "a[0]",
            "a\\b",
            "a b",
            "a\tb",
            "a\nb",
            "a\x00b",
            "a\x7fb",
            "-wiki",
            ".wiki",
            "wiki.",
            "wiki/",
            "/wiki",
            "wiki.lock",
            "backup/.hidden",
            "backup/name.lock",
            "backup.lock/wiki",
            FAKE_PERSONAL_TOKEN,
            FAKE_COMPANY_TOKEN,
            "ghp_0123456789abcdefghij",
            f"feature/{FAKE_COMPANY_TOKEN}",
            None,
        ]
        for branch in bad_branches:
            with self.subTest(branch=branch):
                with self.assertRaises(Refused) as ctx:
                    remote.validate_branch(branch)
                self.assertEqual(ctx.exception.report["error"], "invalid_branch")
                self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))
                self.assertNotIn(FAKE_COMPANY_TOKEN, json.dumps(ctx.exception.report))

    def test_resolve_token_isolation_and_guards(self):
        env = {
            "GITHUB_TOKEN": "ghp_IGNOREDGLOBALTOKEN1234567890",
            "GH_TOKEN": "ghp_IGNOREDGHCLITOKEN1234567890",
        }
        for cls in ("personal", "company"):
            with self.assertRaises(Refused) as ctx:
                remote.resolve_token(cls, environ=env)
            self.assertEqual(ctx.exception.report, {"error": "missing_token", "classification": cls})

        with self.assertRaises(Refused) as ctx:
            remote.resolve_token("secret", environ=env)
        self.assertEqual(ctx.exception.report["error"], "invalid_classification")

        for bad in ["", "short", "1234567", "token with space", "token\nnewline", "token\x00null"]:
            with self.subTest(bad=bad):
                with self.assertRaises(Refused) as ctx:
                    remote.resolve_token("personal", environ={"EXO_GITHUB_PERSONAL_TOKEN": bad})
                self.assertEqual(ctx.exception.report["error"], "missing_token")
                if bad:
                    self.assertNotIn(bad, json.dumps(ctx.exception.report))

        shared_env = {
            "EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN,
            "EXO_GITHUB_COMPANY_TOKEN": FAKE_PERSONAL_TOKEN,
        }
        for cls in ("personal", "company"):
            with self.assertRaises(Refused) as ctx:
                remote.resolve_token(cls, environ=shared_env)
            self.assertEqual(ctx.exception.report["error"], "shared_classification_token")
            self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

        distinct_env = {
            "EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN,
            "EXO_GITHUB_COMPANY_TOKEN": FAKE_COMPANY_TOKEN,
            "GITHUB_TOKEN": "ghp_IGNOREDGLOBALTOKEN1234567890",
        }
        self.assertEqual(remote.resolve_token("personal", environ=distinct_env), FAKE_PERSONAL_TOKEN)
        self.assertEqual(remote.resolve_token("company", environ=distinct_env), FAKE_COMPANY_TOKEN)


class TestLoadPolicy(unittest.TestCase):
    def setUp(self):
        self.folder = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=_outside_temp_root()))
        ).resolve()
        self.repo_dir = self.folder / "wiki-history.git"
        self.repo_dir.mkdir()
        self.policy_path = self.folder / "company-policy.json"

    def _write_policy(self, data, *, path=None, bom=False):
        target = path or self.policy_path
        raw = json.dumps(data).encode("utf-8")
        if bom:
            raw = b"\xef\xbb\xbf" + raw
        target.write_bytes(raw)
        return target, raw

    def test_none_policy_behavior(self):
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(None, classification="company", owner="acme", repo="wiki", branch="wiki")
        self.assertEqual(ctx.exception.report["error"], "company_export_not_authorized")

        self.assertIsNone(
            remote.load_policy(None, classification="personal", owner="alice", repo="wiki", branch="wiki")
        )

    def test_valid_company_and_personal_policies(self):
        payload = {
            "classification": "company",
            "host": "github.com",
            "owner": "Acme-Org",
            "repo": "Wiki-Backup",
            "repo_id": 987654,
            "branch": "wiki",
            "visibility": ["internal", "private"],
            "approval_ref": "CHG-2026-0042",
            "allowed_collaborators": ["Bob", "alice", "bob"],
            "allowed_teams": ["Sec-Team", "core-eng"],
            "expected_user": "AliceBot",
        }
        path, raw = self._write_policy(payload, bom=True)
        loaded = remote.load_policy(
            path,
            classification="company",
            owner="acme-org",
            repo="wiki-backup",
            branch="wiki",
            isolated_with=(self.repo_dir,),
        )
        self.assertEqual(loaded["classification"], "company")
        self.assertEqual(loaded["host"], "github.com")
        self.assertEqual(loaded["repo_id"], 987654)
        self.assertEqual(loaded["visibility"], ["internal", "private"])
        self.assertEqual(loaded["approval_ref"], "CHG-2026-0042")
        self.assertEqual(loaded["allowed_collaborators"], ["alice", "bob"])
        self.assertEqual(loaded["allowed_teams"], ["core-eng", "sec-team"])
        self.assertEqual(loaded["expected_user"], "AliceBot")
        self.assertEqual(loaded["policy_sha256"], files.sha(raw))

        personal_path, personal_raw = self._write_policy(
            {
                "classification": "personal",
                "owner": "alice",
                "repo": "my-wiki",
                "visibility": ["private"],
                "allowed_collaborators": ["Reviewer"],
            },
            path=self.folder / "personal-policy.json",
        )
        personal_loaded = remote.load_policy(
            personal_path,
            classification="personal",
            owner="Alice",
            repo="My-Wiki",
            branch="wiki",
        )
        self.assertEqual(personal_loaded["visibility"], ["private"])
        self.assertEqual(personal_loaded["allowed_collaborators"], ["reviewer"])
        self.assertEqual(personal_loaded["policy_sha256"], files.sha(personal_raw))
        self.assertNotIn("allowed_teams", personal_loaded)
        self.assertNotIn("approval_ref", personal_loaded)

    def test_invalid_policy_fields_and_mismatches(self):
        base = {
            "classification": "company",
            "host": "github.com",
            "owner": "acme",
            "repo": "wiki",
            "branch": "wiki",
            "visibility": ["private"],
            "approval_ref": "CHG-100",
        }

        cases = [
            ({**base, "extra_key": 1}, "invalid_policy"),
            ({**base, "classification": "personal"}, "policy_mismatch"),
            ({**base, "host": "ghe.corp.example"}, "unsupported_host"),
            ({**base, "owner": "other-org"}, "policy_mismatch"),
            ({**base, "repo": "other-repo"}, "policy_mismatch"),
            ({**base, "branch": "main"}, "policy_mismatch"),
            ({**base, "branch": "WIKI"}, "policy_mismatch"),
            ({**base, "repo_id": True}, "invalid_policy"),
            ({**base, "repo_id": "123"}, "invalid_policy"),
            ({**base, "repo_id": 0}, "invalid_policy"),
            ({**base, "visibility": ["public"]}, "visibility_forbidden"),
            ({**base, "visibility": ["private", "public"]}, "visibility_forbidden"),
            ({**base, "visibility": ["secret"]}, "invalid_policy"),
            ({**base, "visibility": []}, "invalid_policy"),
            ({k: v for k, v in base.items() if k != "visibility"}, "invalid_policy"),
            ({k: v for k, v in base.items() if k != "approval_ref"}, "invalid_policy"),
            ({**base, "approval_ref": ""}, "invalid_policy"),
            ({**base, "approval_ref": "   "}, "invalid_policy"),
            ({**base, "approval_ref": "x" * 129}, "invalid_policy"),
            ({**base, "approval_ref": f"ref-{FAKE_PERSONAL_TOKEN}"}, "invalid_policy"),
            ({**base, "approval_ref": f"ref-{FAKE_COMPANY_TOKEN}"}, "invalid_policy"),
            ({**base, "approval_ref": "password=mysecretvalue123"}, "invalid_policy"),
            ({**base, "allowed_collaborators": "alice"}, "invalid_policy"),
            ({**base, "allowed_collaborators": ["bad user"]}, "invalid_policy"),
            ({**base, "allowed_teams": [123]}, "invalid_policy"),
            ({**base, "expected_user": ""}, "invalid_policy"),
        ]
        for payload, expected_error in cases:
            with self.subTest(expected_error=expected_error, payload=payload):
                path, _ = self._write_policy(payload)
                with self.assertRaises(Refused) as ctx:
                    remote.load_policy(
                        path,
                        classification="company",
                        owner="acme",
                        repo="wiki",
                        branch="wiki",
                    )
                self.assertEqual(ctx.exception.report["error"], expected_error)
                self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))
                self.assertNotIn(FAKE_COMPANY_TOKEN, json.dumps(ctx.exception.report))

        # Personal visibility rejects public and internal
        for bad_vis in (["public"], ["internal"], ["private", "public"]):
            path, _ = self._write_policy(
                {"classification": "personal", "owner": "alice", "repo": "wiki", "visibility": bad_vis}
            )
            with self.assertRaises(Refused) as ctx:
                remote.load_policy(path, classification="personal", owner="alice", repo="wiki", branch="wiki")
            self.assertEqual(ctx.exception.report["error"], "visibility_forbidden")

        # Duplicate JSON keys & non-dict rejected
        self.policy_path.write_text('{"classification":"company","classification":"company"}', encoding="utf-8")
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(self.policy_path, classification="company", owner="acme", repo="wiki", branch="wiki")
        self.assertEqual(ctx.exception.report["error"], "invalid_policy")

        self.policy_path.write_text('["not-a-dict"]', encoding="utf-8")
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(self.policy_path, classification="company", owner="acme", repo="wiki", branch="wiki")
        self.assertEqual(ctx.exception.report["error"], "invalid_policy")

    def test_policy_path_isolation_and_checkout_checks(self):
        valid = {
            "classification": "company",
            "owner": "acme",
            "repo": "wiki",
            "visibility": ["private"],
            "approval_ref": "CHG-1",
        }
        # Overlap with isolated_with directory
        inside_repo = self.repo_dir / "policy.json"
        self._write_policy(valid, path=inside_repo)
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(
                inside_repo,
                classification="company",
                owner="acme",
                repo="wiki",
                branch="wiki",
                isolated_with=(self.repo_dir,),
            )
        self.assertEqual(ctx.exception.report["error"], "overlap")

        # Inside a git checkout
        checkout = self.folder / "checkout"
        (checkout / ".git").mkdir(parents=True)
        in_checkout = checkout / "policy.json"
        self._write_policy(valid, path=in_checkout)
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(
                in_checkout,
                classification="company",
                owner="acme",
                repo="wiki",
                branch="wiki",
            )
        self.assertEqual(ctx.exception.report["error"], "inside_repository")

        # Inside project ROOT (protected)
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(
                ROOT / "adapters" / "wiki_github_remote.py",
                classification="company",
                owner="acme",
                repo="wiki",
                branch="wiki",
            )
        self.assertEqual(ctx.exception.report["error"], "overlap")

        # Relative path
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(
                Path("relative-policy.json"),
                classification="company",
                owner="acme",
                repo="wiki",
                branch="wiki",
            )
        self.assertEqual(ctx.exception.report["error"], "absolute_local_path_required")

        # Oversized policy (> 1 MiB)
        big = self.folder / "big-policy.json"
        big.write_bytes(b" " * (files.MIB + 10))
        with self.assertRaises(Refused) as ctx:
            remote.load_policy(big, classification="company", owner="acme", repo="wiki", branch="wiki")
        self.assertEqual(ctx.exception.report["error"], "invalid_policy")


class TestAuditRemote(unittest.TestCase):
    def _company_policy(self, **overrides):
        policy = {
            "classification": "company",
            "host": "github.com",
            "owner": "acme",
            "repo": "wiki",
            "visibility": ["private", "internal"],
            "approval_ref": "CHG-1",
            "policy_sha256": "a" * 64,
        }
        policy.update(overrides)
        return policy

    def test_personal_clean_and_raw_shape(self):
        for raw_shape in (False, True):
            with self.subTest(raw_shape=raw_shape):
                client = FakeMetadataClient(
                    user="Alice",
                    collaborators=[{"login": "alice", "role_name": "admin"}] if raw_shape else [{"login": "alice", "role": "admin"}],
                    refs={"refs/heads/wiki": OID_1},
                    raw_github_shape=raw_shape,
                )
                result = remote.audit_remote(
                    client,
                    classification="personal",
                    owner="alice",
                    repo="wiki",
                    branch="wiki",
                    policy=None,
                    token=FAKE_PERSONAL_TOKEN,
                )
                self.assertEqual(result["host"], "github.com")
                self.assertEqual(result["repo_id"], 4242)
                self.assertEqual(result["full_name"], "alice/wiki")
                self.assertEqual(result["owner_login"], "alice")
                self.assertEqual(result["owner_type"], "User")
                self.assertEqual(result["visibility"], "private")
                self.assertFalse(result["is_fork"])
                self.assertFalse(result["archived"])
                self.assertEqual(result["size_kib"], 16)
                self.assertEqual(result["authenticated_user"], "Alice")
                self.assertEqual(result["collaborators"], [{"login": "alice", "role": "admin"}])
                self.assertEqual(result["teams"], [])
                self.assertEqual(result["refs"], {"refs/heads/wiki": OID_1})
                self.assertEqual(result["remote_head"], OID_1)
                self.assertNotIn("teams", [c[0] for c in client.calls])

    def test_personal_matrix_rejections_and_allowed_external(self):
        # Org owner rejected
        client = FakeMetadataClient(
            user="alice",
            repo={
                "repo_id": 1,
                "full_name": "acme/wiki",
                "owner_login": "acme",
                "owner_type": "Organization",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 1,
            },
        )
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="personal", owner="acme", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "org_owner_forbidden_for_personal")

        # Account mismatch
        client = FakeMetadataClient(user="bob")
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "account_mismatch")

        # Owner mismatch
        client = FakeMetadataClient(
            user="other",
            repo={
                "repo_id": 1,
                "full_name": "other/wiki",
                "owner_login": "other",
                "owner_type": "User",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 1,
            },
        )
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "owner_mismatch")

        # Public personal repo rejected
        client = FakeMetadataClient(
            user="alice",
            repo={
                "repo_id": 1,
                "full_name": "alice/wiki",
                "owner_login": "alice",
                "owner_type": "User",
                "visibility": "public",
                "is_fork": False,
                "archived": False,
                "size_kib": 1,
            },
        )
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "visibility_forbidden")

        # External collaborator rejected without policy, allowed only when policy lists it
        ext_client = FakeMetadataClient(
            user="alice",
            collaborators=[
                {"login": "alice", "role": "admin"},
                {"login": "Bob", "role": "read"},
            ],
        )
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(ext_client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "unexpected_collaborator")

        personal_policy_no_list = {
            "classification": "personal",
            "host": "github.com",
            "owner": "alice",
            "repo": "wiki",
            "policy_sha256": "b" * 64,
        }
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(ext_client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=personal_policy_no_list, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "unexpected_collaborator")

        personal_policy_allowed = {**personal_policy_no_list, "allowed_collaborators": ["bob"]}
        res = remote.audit_remote(ext_client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=personal_policy_allowed, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(
            res["collaborators"],
            [{"login": "alice", "role": "admin"}, {"login": "Bob", "role": "read"}],
        )

    def test_company_matrix_valid_and_rejections(self):
        # Missing policy fails before network calls
        client = FakeMetadataClient()
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="company", owner="acme", repo="wiki", branch="wiki", policy=None, token=FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "company_export_not_authorized")
        self.assertEqual(client.calls, [])

        # Private User-owned repo MUST be refused with personal_owner_forbidden_for_company!
        user_repo = {
            "repo_id": 77,
            "full_name": "acme/wiki",
            "owner_login": "acme",
            "owner_type": "User",
            "visibility": "private",
            "is_fork": False,
            "archived": False,
            "size_kib": 10,
        }
        client = FakeMetadataClient(user="alice", repo=user_repo)
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="company", owner="acme", repo="wiki", branch="wiki", policy=self._company_policy(), token=FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "personal_owner_forbidden_for_company")

        # Valid Org private and internal
        for vis in ("private", "internal"):
            with self.subTest(visibility=vis):
                org_repo = {
                    "repo_id": 555,
                    "full_name": "acme/wiki",
                    "owner_login": "acme",
                    "owner_type": "Organization",
                    "visibility": vis,
                    "is_fork": False,
                    "archived": False,
                    "size_kib": 200,
                }
                client = FakeMetadataClient(
                    user="corp-bot",
                    repo=org_repo,
                    collaborators=[
                        {"login": "zoe", "role": "read"},
                        {"login": "alice", "role": "admin"},
                    ],
                    teams=[
                        {"slug": "sec-ops", "permission": "pull"},
                        {"slug": "core", "permission": "admin"},
                    ],
                    refs={},
                )
                pol = self._company_policy(
                    repo_id=555,
                    expected_user="corp-bot",
                    allowed_collaborators=["alice", "zoe"],
                    allowed_teams=["core", "sec-ops"],
                )
                res = remote.audit_remote(client, classification="company", owner="acme", repo="wiki", branch="wiki", policy=pol, token=FAKE_COMPANY_TOKEN)
                self.assertEqual(res["visibility"], vis)
                self.assertEqual(res["remote_head"], None)
                self.assertEqual([c["login"] for c in res["collaborators"]], ["alice", "zoe"])
                self.assertEqual([t["slug"] for t in res["teams"]], ["core", "sec-ops"])
                self.assertIn("teams", [c[0] for c in client.calls])

        # Rejection matrix for company org repos
        base_org = {
            "repo_id": 555,
            "full_name": "acme/wiki",
            "owner_login": "acme",
            "owner_type": "Organization",
            "visibility": "private",
            "is_fork": False,
            "archived": False,
            "size_kib": 10,
        }
        cases = [
            ({**base_org, "owner_type": "Enterprise"}, self._company_policy(), None, None, "invalid_owner_type"),
            ({**base_org, "visibility": "public"}, self._company_policy(), None, None, "visibility_forbidden"),
            ({**base_org, "visibility": "internal"}, self._company_policy(visibility=["private"]), None, None, "visibility_forbidden"),
            ({**base_org, "is_fork": True}, self._company_policy(), None, None, "fork_forbidden"),
            ({**base_org, "archived": True}, self._company_policy(), None, None, "archived_repo_forbidden"),
            ({**base_org, "size_kib": remote.MAX_REMOTE_SIZE_KIB + 1}, self._company_policy(), None, None, "remote_repo_too_large"),
            (base_org, self._company_policy(repo_id=999), None, None, "repo_id_mismatch"),
            (base_org, self._company_policy(expected_user="someone-else"), None, None, "account_mismatch"),
            ({**base_org, "owner_login": "other-org", "full_name": "other-org/wiki"}, self._company_policy(), None, None, "owner_mismatch"),
            (base_org, self._company_policy(allowed_collaborators=["alice"]), [{"login": "alice", "role": "admin"}, {"login": "mallory", "role": "read"}], None, "unexpected_collaborator"),
            (base_org, self._company_policy(allowed_teams=["core"]), [{"login": "alice", "role": "admin"}], [{"slug": "rogue-team", "permission": "pull"}], "unexpected_team"),
        ]
        for repo_data, pol, collabs, teams, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                client = FakeMetadataClient(
                    user="corp-bot",
                    repo=repo_data,
                    collaborators=collabs if collabs is not None else [{"login": "alice", "role": "admin"}],
                    teams=teams if teams is not None else [],
                )
                with self.assertRaises(Refused) as ctx:
                    remote.audit_remote(client, classification="company", owner="acme", repo="wiki", branch="wiki", policy=pol, token=FAKE_COMPANY_TOKEN)
                self.assertEqual(ctx.exception.report["error"], expected_error)

    def test_audit_remote_strict_field_validation(self):
        # Bad ref OID
        client = FakeMetadataClient(user="alice", refs={"refs/heads/wiki": "not-an-oid"})
        with self.assertRaises(Refused) as ctx:
            remote.audit_remote(client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_github_response")

        # Bad types in repo
        for bad_field in [{"repo_id": True}, {"repo_id": 0}, {"size_kib": -1}, {"size_kib": True}, {"is_fork": "no"}, {"archived": 0}]:
            bad_repo = {
                "repo_id": 1,
                "full_name": "alice/wiki",
                "owner_login": "alice",
                "owner_type": "User",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 1,
                **bad_field,
            }
            client = FakeMetadataClient(user="alice", repo=bad_repo)
            with self.assertRaises(Refused) as ctx:
                remote.audit_remote(client, classification="personal", owner="alice", repo="wiki", branch="wiki", policy=None, token=FAKE_PERSONAL_TOKEN)
            self.assertEqual(ctx.exception.report["error"], "invalid_github_response")


class TestGitHubApiClient(unittest.TestCase):
    def setUp(self):
        def _block_network(*args, **kwargs):
            raise AssertionError("live network call is forbidden in offline unit tests")

        self.enterContext(patch.object(socket, "create_connection", side_effect=_block_network))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=_block_network))
        self.enterContext(patch.object(socket, "gethostbyname", side_effect=_block_network))

    def test_redirects_forbidden_without_following(self):
        default_client = remote.GitHubApiClient()
        redirect_handlers = [h for h in default_client.opener.handlers if isinstance(h, HTTPRedirectHandler)]
        self.assertEqual([type(h) for h in redirect_handlers], [remote.NoRedirectHandler])

        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                visited = []
                redirect_responses = []

                class RedirectHandlerStub(HTTPSHandler):
                    def https_open(self, req):
                        visited.append(req.full_url)
                        hdrs = Message()
                        hdrs["Location"] = "https://evil.example/steal"
                        fp = FakeHttpResponse(b"", status=code, headers={"Location": "https://evil.example/steal"})
                        redirect_responses.append(fp)
                        return self.parent.error(
                            "https",
                            req,
                            fp,
                            code,
                            "Redirect",
                            hdrs,
                        )

                opener = build_opener(ProxyHandler({}), remote.NoRedirectHandler(), RedirectHandlerStub())
                client = remote.GitHubApiClient(opener=opener)
                with self.assertRaises(Refused) as ctx:
                    client.get_authenticated_user(FAKE_PERSONAL_TOKEN)
                self.assertEqual(ctx.exception.report["error"], "redirect_forbidden")
                self.assertEqual(len(visited), 1)
                self.assertTrue(redirect_responses[0].closed)
                self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

                # Also verify direct mock opener returning 30x status or raising HTTPError(30x)
                mock_opener = FakeOpener(lambda req, t: FakeHttpResponse(b"", status=code, headers={"Location": "https://evil.example/"}))
                client2 = remote.GitHubApiClient(opener=mock_opener)
                with self.assertRaises(Refused) as ctx2:
                    client2.get_authenticated_user(FAKE_PERSONAL_TOKEN)
                self.assertEqual(ctx2.exception.report["error"], "redirect_forbidden")

                err_opener = FakeOpener(
                    lambda req, t, c=code: (_ for _ in ()).throw(
                        HTTPError(req.full_url, c, "Redirect", Message(), io.BytesIO(b""))
                    )
                )
                with self.assertRaises(Refused) as ctx3:
                    remote.GitHubApiClient(opener=err_opener).get_authenticated_user(FAKE_PERSONAL_TOKEN)
                self.assertEqual(ctx3.exception.report["error"], "redirect_forbidden")

    def test_get_repository_happy_and_contradictory_visibility(self):
        good_payload = {
            "id": 9001,
            "full_name": "acme/wiki",
            "owner": {"login": "acme", "type": "Organization"},
            "private": True,
            "visibility": "internal",
            "fork": False,
            "archived": False,
            "size": 42,
        }
        opener = FakeOpener(lambda req, t: FakeHttpResponse(json.dumps(good_payload).encode()))
        repo = remote.GitHubApiClient(opener=opener).get_repository("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(
            repo,
            {
                "repo_id": 9001,
                "full_name": "acme/wiki",
                "owner_login": "acme",
                "owner_type": "Organization",
                "visibility": "internal",
                "is_fork": False,
                "archived": False,
                "size_kib": 42,
            },
        )
        # Contradictory private=True with visibility=public rejected
        bad_payload = {**good_payload, "private": True, "visibility": "public"}
        bad_opener = FakeOpener(lambda req, t: FakeHttpResponse(json.dumps(bad_payload).encode()))
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=bad_opener).get_repository("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_github_response")

    def test_max_bytes_and_strict_json(self):
        big_body = json.dumps({"login": "a" * 200}).encode("utf-8")
        opener = FakeOpener(lambda req, t: FakeHttpResponse(big_body))
        client = remote.GitHubApiClient(opener=opener, max_bytes=64)
        with self.assertRaises(Refused) as ctx:
            client.get_authenticated_user(FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "api_response_too_large")

        # Duplicate JSON key in object
        dup_opener = FakeOpener(lambda req, t: FakeHttpResponse(b'{"login":"alice","login":"bob"}'))
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=dup_opener).get_authenticated_user(FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_github_response")

        # NaN in array item
        nan_opener = FakeOpener(lambda req, t: FakeHttpResponse(b'[{"login":"alice","role_name":"admin","x":NaN}]'))
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=nan_opener).list_collaborators("alice", "wiki", FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_github_response")

    def test_pagination_concatenation_cap_and_unsafe_links(self):
        page1_url = "https://api.github.com/repos/acme/wiki/collaborators?affiliation=all&per_page=100"
        page2_url = "https://api.github.com/repositories/123/collaborators?affiliation=all&per_page=100&page=2"
        page3_url = "https://api.github.com/repositories/123/collaborators?affiliation=all&per_page=100&page=3"

        def handler(req, timeout):
            if req.full_url == page1_url:
                return FakeHttpResponse(
                    json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                    headers={"Link": f'<{page2_url}>; rel="next", <{page3_url}>; rel="last"'},
                )
            if req.full_url == page2_url:
                return FakeHttpResponse(
                    json.dumps([{"login": "bob", "permissions": {"push": True}}]).encode(),
                    headers={"Link": f'<{page3_url}>; rel="next"'},
                )
            if req.full_url == page3_url:
                return FakeHttpResponse(
                    json.dumps([{"login": "carol", "role": "read"}]).encode(),
                )
            raise AssertionError(f"unexpected URL {req.full_url}")

        opener = FakeOpener(handler)
        client = remote.GitHubApiClient(opener=opener, max_pages=3)
        collabs = client.list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(
            collabs,
            [
                {"login": "alice", "role": "admin"},
                {"login": "bob", "role": "write"},
                {"login": "carol", "role": "read"},
            ],
        )
        self.assertEqual(len(opener.requests), 3)

        # Page count > max_pages fails closed with collaborator_audit_unavailable
        capped_opener = FakeOpener(handler)
        capped_client = remote.GitHubApiClient(opener=capped_opener, max_pages=2)
        with self.assertRaises(Refused) as ctx:
            capped_client.list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "collaborator_audit_unavailable")
        self.assertEqual(len(capped_opener.requests), 2)

        # Teams pagination cap also returns collaborator_audit_unavailable
        def team_handler(req, timeout):
            return FakeHttpResponse(
                json.dumps([{"slug": "core", "permission": "admin"}]).encode(),
                headers={"Link": '<https://api.github.com/repositories/123/teams?page=2>; rel="next"'},
            )

        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=FakeOpener(team_handler), max_pages=1).list_teams("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "collaborator_audit_unavailable")

        # External / non-HTTPS / spoofed / malformed pagination URLs rejected!
        evil_links = [
            '<https://evil.example/repos/acme/wiki/collaborators?page=2>; rel="next"',
            '<http://api.github.com/repos/acme/wiki/collaborators?page=2>; rel="next"',
            '<https://api.github.com.evil.example/repos/acme/wiki?page=2>; rel="next"',
            '<https://api.github.com@evil.example/repos/acme/wiki?page=2>; rel="next"',
            'malformed-link-header',
        ]
        for link in evil_links:
            with self.subTest(link=link):
                evil_opener = FakeOpener(
                    lambda req, t, hdr=link: FakeHttpResponse(
                        json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                        headers={"Link": hdr},
                    )
                )
                with self.assertRaises(Refused) as ctx:
                    remote.GitHubApiClient(opener=evil_opener).list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN)
                self.assertEqual(ctx.exception.report["error"], "unsafe_pagination_url")
                self.assertEqual(len(evil_opener.requests), 1)

        # Pagination cycle fails closed
        cycle_opener = FakeOpener(
            lambda req, t: FakeHttpResponse(
                json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                headers={"Link": f'<{page1_url}>; rel="next"'},
            )
        )
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=cycle_opener, max_pages=5).list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "collaborator_audit_unavailable")
        self.assertEqual(len(cycle_opener.requests), 1)

    def test_multi_header_link_pagination(self):
        p1 = "https://api.github.com/repos/acme/wiki/collaborators?affiliation=all&per_page=100"
        p2 = "https://api.github.com/repositories/123/collaborators?affiliation=all&per_page=100&page=2"
        p3 = "https://api.github.com/repositories/123/collaborators?affiliation=all&per_page=100&page=3"

        def multi_handler(req, timeout):
            if req.full_url == p1:
                return FakeHttpResponse(
                    json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                    headers=[("Link", f'<{p2}>; rel="next"')],
                )
            if req.full_url == p2:
                # Two separate Link headers: first rel="prev", second rel="next"
                return FakeHttpResponse(
                    json.dumps([{"login": "bob", "role_name": "write"}]).encode(),
                    headers=[
                        ("Link", f'<{p1}>; rel="prev"'),
                        ("Link", f'<{p3}>; rel="next"'),
                    ],
                )
            if req.full_url == p3:
                return FakeHttpResponse(
                    json.dumps([{"login": "carol", "role_name": "read"}]).encode(),
                    headers=[("Link", f'<{p2}>; rel="prev"')],
                )
            raise AssertionError(f"unexpected URL {req.full_url}")

        opener = FakeOpener(multi_handler)
        collabs = remote.GitHubApiClient(opener=opener, max_pages=5).list_collaborators(
            "acme", "wiki", FAKE_COMPANY_TOKEN
        )
        self.assertEqual(
            collabs,
            [
                {"login": "alice", "role": "admin"},
                {"login": "bob", "role": "write"},
                {"login": "carol", "role": "read"},
            ],
        )
        self.assertEqual(len(opener.requests), 3)

        # Duplicate rel="next" across separate Link headers fails closed
        dup_next_opener = FakeOpener(
            lambda req, t: FakeHttpResponse(
                json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                headers=[
                    ("Link", f'<{p2}>; rel="next"'),
                    ("Link", f'<{p3}>; rel="next"'),
                ],
            )
        )
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=dup_next_opener).list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "unsafe_pagination_url")

        # Fallback to headers.get("Link") when headers object has no get_all()
        class DictHeaderResponse:
            status = 200

            def __init__(self, body: bytes, hdrs: dict[str, str]):
                self._buf = io.BytesIO(body)
                self.headers = hdrs

            def read(self, amt: int = -1) -> bytes:
                return self._buf.read(amt)

            def close(self) -> None:
                pass

        def dict_hdr_handler(req, timeout):
            if req.full_url == p1:
                return DictHeaderResponse(
                    json.dumps([{"login": "alice", "role_name": "admin"}]).encode(),
                    {"Link": f'<{p2}>; rel="next"'},
                )
            return DictHeaderResponse(
                json.dumps([{"login": "bob", "role_name": "read"}]).encode(),
                {},
            )

        dict_collabs = remote.GitHubApiClient(opener=FakeOpener(dict_hdr_handler)).list_collaborators(
            "acme", "wiki", FAKE_COMPANY_TOKEN
        )
        self.assertEqual(
            dict_collabs,
            [{"login": "alice", "role": "admin"}, {"login": "bob", "role": "read"}],
        )

    def test_empty_repo_409_and_error_mapping_zero_leakage(self):
        def raise_http(code, body=None):
            raw = (body or f"secret leak {FAKE_COMPANY_TOKEN}").encode("utf-8")

            def _h(req, timeout):
                raise HTTPError(req.full_url, code, f"err {FAKE_COMPANY_TOKEN}", Message(), io.BytesIO(raw))

            return FakeOpener(_h)

        # list_refs 409 -> {}
        client_409 = remote.GitHubApiClient(opener=raise_http(409, '{"message":"Git Repository is empty."}'))
        self.assertEqual(client_409.list_refs("alice", "wiki", FAKE_PERSONAL_TOKEN), {})

        # list_refs 200 valid refs (including multi-page concatenation and page 2 409 rejection)
        refs_p1 = "https://api.github.com/repos/alice/wiki/git/refs?per_page=100"
        refs_p2 = "https://api.github.com/repositories/1/git/refs?per_page=100&page=2"

        def refs_handler(req, timeout):
            if req.full_url == refs_p1:
                return FakeHttpResponse(
                    json.dumps([{"ref": "refs/heads/wiki", "object": {"sha": OID_1}}]).encode(),
                    headers={"Link": f'<{refs_p2}>; rel="next"'},
                )
            return FakeHttpResponse(
                json.dumps([{"ref": "refs/tags/v1", "object": {"sha": OID_2}}]).encode()
            )

        self.assertEqual(
            remote.GitHubApiClient(opener=FakeOpener(refs_handler), max_pages=2).list_refs(
                "alice", "wiki", FAKE_PERSONAL_TOKEN
            ),
            {"refs/heads/wiki": OID_1, "refs/tags/v1": OID_2},
        )
        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=FakeOpener(refs_handler), max_pages=1).list_refs(
                "alice", "wiki", FAKE_PERSONAL_TOKEN
            )
        self.assertEqual(ctx.exception.report["error"], "github_api_failed")

        def refs_409_page2(req, timeout):
            if req.full_url == refs_p1:
                return FakeHttpResponse(
                    json.dumps([{"ref": "refs/heads/wiki", "object": {"sha": OID_1}}]).encode(),
                    headers={"Link": f'<{refs_p2}>; rel="next"'},
                )
            raise HTTPError(req.full_url, 409, "Conflict", Message(), io.BytesIO(b"{}"))

        with self.assertRaises(Refused) as ctx:
            remote.GitHubApiClient(opener=FakeOpener(refs_409_page2)).list_refs(
                "alice", "wiki", FAKE_PERSONAL_TOKEN
            )
        self.assertEqual(ctx.exception.report["error"], "github_api_failed")

        # Error mapping & zero token leakage
        error_cases = [
            (lambda c: c.get_authenticated_user(FAKE_COMPANY_TOKEN), 401, "authentication_failed"),
            (lambda c: c.get_authenticated_user(FAKE_COMPANY_TOKEN), 403, "authentication_failed"),
            (lambda c: c.get_repository("acme", "wiki", FAKE_COMPANY_TOKEN), 404, "repository_not_found"),
            (lambda c: c.get_repository("acme", "wiki", FAKE_COMPANY_TOKEN), 401, "repository_access_denied"),
            (lambda c: c.get_repository("acme", "wiki", FAKE_COMPANY_TOKEN), 403, "repository_access_denied"),
            (lambda c: c.list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN), 401, "collaborator_audit_unavailable"),
            (lambda c: c.list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN), 403, "collaborator_audit_unavailable"),
            (lambda c: c.list_collaborators("acme", "wiki", FAKE_COMPANY_TOKEN), 404, "collaborator_audit_unavailable"),
            (lambda c: c.list_teams("acme", "wiki", FAKE_COMPANY_TOKEN), 401, "collaborator_audit_unavailable"),
            (lambda c: c.list_teams("acme", "wiki", FAKE_COMPANY_TOKEN), 403, "collaborator_audit_unavailable"),
            (lambda c: c.list_teams("acme", "wiki", FAKE_COMPANY_TOKEN), 404, "collaborator_audit_unavailable"),
            (lambda c: c.get_repository("acme", "wiki", FAKE_COMPANY_TOKEN), 500, "github_api_failed"),
            (lambda c: c.list_refs("acme", "wiki", FAKE_COMPANY_TOKEN), 502, "github_api_failed"),
        ]
        for call, code, expected in error_cases:
            with self.subTest(code=code, expected=expected):
                client = remote.GitHubApiClient(opener=raise_http(code))
                with self.assertRaises(Refused) as ctx:
                    call(client)
                self.assertEqual(ctx.exception.report["error"], expected)
                self.assertIsNone(ctx.exception.__context__)
                self.assertIsNone(ctx.exception.__cause__)
                self.assertNotIn(FAKE_COMPANY_TOKEN, json.dumps(ctx.exception.report))
                self.assertNotIn(FAKE_COMPANY_TOKEN, str(ctx.exception))

        # URLError and TimeoutError
        for exc_obj in (URLError(f"boom {FAKE_COMPANY_TOKEN}"), TimeoutError(f"timeout {FAKE_COMPANY_TOKEN}")):
            opener = FakeOpener(lambda req, t, e=exc_obj: (_ for _ in ()).throw(e))
            with self.assertRaises(Refused) as ctx:
                remote.GitHubApiClient(opener=opener).get_repository("acme", "wiki", FAKE_COMPANY_TOKEN)
            self.assertEqual(ctx.exception.report["error"], "github_api_failed")
            self.assertNotIn(FAKE_COMPANY_TOKEN, json.dumps(ctx.exception.report))


class TestGitTransportAndUnpack(unittest.TestCase):
    def setUp(self):
        self.folder = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=_outside_temp_root()))
        ).resolve()

    def test_isolated_git_env_strips_poison_and_sets_guards(self):
        poison = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows"),
            "WINDIR": os.environ.get("WINDIR", "C:\\Windows"),
            "COMSPEC": os.environ.get("COMSPEC", "C:\\Windows\\System32\\cmd.exe"),
            "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
            "HOME": str(self.folder),
            "USERPROFILE": str(self.folder),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": str(self.folder),
            "GIT_SSH_COMMAND": "evil",
            "SSH_AUTH_SOCK": "/tmp/sock",
            "GITHUB_TOKEN": "ghp_bad12345678901234567890",
            "GH_TOKEN": "ghp_bad12345678901234567890",
            "EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN,
            "EXO_GITHUB_COMPANY_TOKEN": FAKE_COMPANY_TOKEN,
        }
        askpass = self.folder / "askpass.cmd"
        env = remote.isolated_git_env(poison, allow_protocol="https", askpass=askpass)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(env["GIT_ATTR_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_NO_REPLACE_OBJECTS"], "1")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_AUTHOR_NAME"], "Local Wiki")
        self.assertEqual(env["GIT_COMMITTER_NAME"], "Local Wiki")
        self.assertEqual(env["GIT_AUTHOR_EMAIL"], "wiki@localhost")
        self.assertEqual(env["GIT_COMMITTER_EMAIL"], "wiki@localhost")
        self.assertEqual(env["GIT_ASKPASS"], str(askpass))
        for stripped in (
            "HOME",
            "USERPROFILE",
            "GIT_CONFIG_COUNT",
            "GIT_CONFIG_KEY_0",
            "GIT_CONFIG_VALUE_0",
            "GIT_SSH_COMMAND",
            "SSH_AUTH_SOCK",
            "GITHUB_TOKEN",
            "GH_TOKEN",
            "EXO_GITHUB_PERSONAL_TOKEN",
            "EXO_GITHUB_COMPANY_TOKEN",
        ):
            self.assertNotIn(stripped, env)

    def test_askpass_script_strict_host_matching_and_no_disk_secret(self):
        transport = remote.GitHttpsTransport()
        # Use a directory with spaces and non-ASCII characters to prove %~dp0 works on Windows!
        parent = self.folder / "合成 资料"
        parent.mkdir()
        with transport._askpass_script(parent, FAKE_PERSONAL_TOKEN) as (script_path, extra_env):
            self.assertTrue(script_path.is_file())
            # Token MUST NOT be written to any file in the askpass directory!
            for f in script_path.parent.rglob("*"):
                if f.is_file():
                    self.assertNotIn(FAKE_PERSONAL_TOKEN.encode("utf-8"), f.read_bytes())

            env = remote.isolated_git_env(allow_protocol="https", askpass=script_path)
            env.update(extra_env)

            def ask(prompt: str) -> str:
                res = subprocess.run(
                    [str(script_path), prompt],
                    cwd=self.folder,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                return res.stdout

            self.assertEqual(ask("Username for 'https://github.com': "), "x-access-token\n")
            self.assertEqual(ask("Username for 'https://github.com/alice/wiki.git': "), "x-access-token\n")
            self.assertEqual(ask("Password for 'https://github.com': "), FAKE_PERSONAL_TOKEN + "\n")
            self.assertEqual(ask("Password for 'https://x-access-token@github.com': "), FAKE_PERSONAL_TOKEN + "\n")
            self.assertEqual(
                ask("Password for 'https://x-access-token@github.com/alice/wiki.git': "),
                FAKE_PERSONAL_TOKEN + "\n",
            )

            # Reject every non-exact host, non-HTTPS scheme, port, or unexpected user
            for bad_prompt in [
                "Username for 'https://evil.example': ",
                "Password for 'https://evil.example': ",
                "Password for 'https://github.com.evil.example': ",
                "Password for 'https://evil.example/github.com': ",
                "Password for 'http://github.com': ",
                "Password for 'https://github.com:8443': ",
                "Password for 'https://attacker@github.com': ",
                "Password for 'https://github.com@evil.example': ",
                "Random prompt",
            ]:
                with self.subTest(prompt=bad_prompt):
                    self.assertEqual(ask(bad_prompt), "")

        # Cleaned up after context exit
        self.assertFalse(script_path.exists())
        self.assertFalse(script_path.parent.exists())

    def test_askpass_script_non_ascii_python_path_pure_ascii_cmd(self):
        transport = remote.GitHttpsTransport()
        parent = self.folder / "中文 目录"
        parent.mkdir()
        fake_python = r"C:\Users\中文用户\venv\Scripts\python.exe"
        with patch.object(sys, "executable", fake_python):
            with transport._askpass_script(parent, FAKE_PERSONAL_TOKEN) as (script_path, extra_env):
                self.assertTrue(script_path.is_file())
                raw_script = script_path.read_bytes()
                ascii_text = raw_script.decode("ascii")
                if os.name == "nt":
                    self.assertEqual(script_path.name, "askpass.cmd")
                    self.assertIn('"%EXO_ASKPASS_PYTHON%" -IBs "%EXO_ASKPASS_SCRIPT%" "%~1"', ascii_text)
                else:
                    self.assertEqual(script_path.name, "askpass.sh")
                    self.assertIn('"$EXO_ASKPASS_PYTHON" -IBs "$EXO_ASKPASS_SCRIPT" "$1"', ascii_text)
                self.assertEqual(extra_env["EXO_ASKPASS_PYTHON"], fake_python)
                self.assertEqual(extra_env["EXO_ASKPASS_SCRIPT"], str(script_path.parent / "askpass.py"))
                self.assertEqual(extra_env["EXO_ASKPASS_SECRET"], FAKE_PERSONAL_TOKEN)
                self.assertNotIn(FAKE_PERSONAL_TOKEN.encode("utf-8"), raw_script)
                self.assertNotIn(FAKE_PERSONAL_TOKEN.encode("utf-8"), (script_path.parent / "askpass.py").read_bytes())
        self.assertFalse(script_path.parent.exists())

    def test_extract_wiki_oid_broken_symlink_and_pack_cleanup_verify_stage(self):
        # 1. _extract_wiki_oid uses os.path.lexists so a broken symlink at refs/heads/wiki fails immediately
        broken_stage = self.folder / "broken-ref.git"
        (broken_stage / "refs" / "heads").mkdir(parents=True)
        (broken_stage / "packed-refs").write_text(f"{OID_1} refs/heads/wiki\n", encoding="utf-8")
        ref_file = broken_stage / "refs" / "heads" / "wiki"

        def fake_lexists(path):
            if Path(path) == ref_file:
                return True
            return os.path.exists(path)

        with patch.object(os.path, "lexists", side_effect=fake_lexists), patch.object(
            files, "regular", side_effect=Refused("unsafe_file")
        ) as reg_mock:
            with self.assertRaises(Refused) as ctx:
                remote._extract_wiki_oid(broken_stage)
        self.assertEqual(ctx.exception.report["error"], "unsafe_file")
        self.assertEqual(reg_mock.call_args.args[0], ref_file)

        # 2. Failed temp_pack_dir cleanup in unpack_and_normalize_bare raises Refused("verify_stage", stage=...)
        source = self.folder / "pack-cleanup-src"
        source.mkdir()
        repo = self.folder / "pack-cleanup.git"
        repo.mkdir()
        owner_binding = files.binding(source)
        target_binding = files.binding(repo)
        data = {"home.md": b"# Clean\n"}
        v1 = files.manifest("demo", owner_binding, data, saving=True)
        git.append(repo, None, v1, data, source, target_binding)
        git_exe = git.find_git(repo)
        env = remote.isolated_git_env(allow_protocol="")
        subprocess.run([str(git_exe), "repack", "-ad"], cwd=repo, env=env, check=True, capture_output=True)
        self.addCleanup(lambda: shutil.rmtree(repo, onerror=_remove_readonly) if repo.exists() else None)

        real_rmtree = shutil.rmtree
        leaked_pack_dirs: list[Path] = []

        def fail_pack_rmtree(path, *args, **kwargs):
            p = Path(path)
            if p.name.startswith(".pack-"):
                leaked_pack_dirs.append(p)
                raise PermissionError("simulated pack cleanup failure")
            return real_rmtree(path, *args, **kwargs)

        with patch.object(shutil, "rmtree", side_effect=fail_pack_rmtree):
            with self.assertRaises(Refused) as ctx:
                remote.unpack_and_normalize_bare(repo, git_exe=git_exe, env=env)
        self.assertEqual(ctx.exception.report["error"], "verify_stage")
        self.assertEqual(len(leaked_pack_dirs), 1)
        self.assertEqual(ctx.exception.report["stage"], str(leaked_pack_dirs[0]))
        for d in leaked_pack_dirs:
            if d.exists():
                real_rmtree(d, onerror=_remove_readonly)

    def test_push_fast_forward_argv_and_error_sanitization(self):
        stage_repo = self.folder / "stage.git"
        stage_repo.mkdir()
        transport = remote.GitHttpsTransport(git_exe=Path("git"))
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(kwargs["env"])
            captured["cwd"] = kwargs["cwd"]
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=fake_run):
            transport.push_fast_forward(stage_repo, "alice", "wiki", "wiki", OID_1, FAKE_PERSONAL_TOKEN)

        cmd = captured["cmd"]
        env = captured["env"]
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertIn("GIT_ASKPASS", env)
        self.assertIn("core.hooksPath=" + os.devnull, cmd)
        self.assertIn("credential.helper=", cmd)
        self.assertIn("transfer.fsckObjects=true", cmd)
        self.assertIn("--no-tags", cmd)
        self.assertIn("--no-recurse-submodules", cmd)
        self.assertEqual(cmd[-3:], ["--", "https://github.com/alice/wiki.git", f"{OID_1}:refs/heads/wiki"])
        # Verify NO force/delete/mirror flags or token anywhere in argv
        joined = " ".join(cmd)
        self.assertNotIn(FAKE_PERSONAL_TOKEN, joined)
        for forbidden in ("--force", "-f", "--force-with-lease", "--delete", "--prune", "--mirror"):
            self.assertNotIn(forbidden, cmd)
        self.assertFalse(cmd[-1].startswith("+"))

        # Non-zero exit maps to push_failed without leaking token or stderr
        def fail_run(cmd, **kwargs):
            return subprocess.CompletedProcess(
                cmd, 1, b"", f"fatal: auth failed {FAKE_PERSONAL_TOKEN}".encode("utf-8")
            )

        with patch.object(subprocess, "run", side_effect=fail_run):
            with self.assertRaises(Refused) as ctx:
                transport.push_fast_forward(stage_repo, "alice", "wiki", "wiki", OID_1, FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report, {"error": "push_failed"})
        self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

    def test_ls_remote_parsing_and_error(self):
        transport = remote.GitHttpsTransport(git_exe=Path("git"))
        stdout = f"{OID_1}\trefs/heads/wiki\n{OID_2}\trefs/tags/v1\n".encode("utf-8")
        with patch.object(
            subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["git"], 0, stdout, b""),
        ) as mocked:
            refs = transport.ls_remote(self.folder, "alice", "wiki", FAKE_PERSONAL_TOKEN)
        self.assertEqual(refs, {"refs/heads/wiki": OID_1, "refs/tags/v1": OID_2})
        cmd = mocked.call_args.args[0]
        self.assertIn("credential.helper=", cmd)
        self.assertIn("core.hooksPath=" + os.devnull, cmd)
        self.assertEqual(mocked.call_args.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "https")
        self.assertNotIn(FAKE_PERSONAL_TOKEN, " ".join(cmd))

        with patch.object(
            subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["git"], 128, b"", FAKE_PERSONAL_TOKEN.encode()),
        ):
            with self.assertRaises(Refused) as ctx:
                transport.ls_remote(self.folder, "alice", "wiki", FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report, {"error": "ls_remote_failed"})

    def test_fetch_to_loose_repo_argv_and_error_sanitization(self):
        stage_repo = self.folder / "fetch-stage.git"
        transport = remote.GitHttpsTransport(git_exe=Path("git"))
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((list(cmd), dict(kwargs["env"]), kwargs["cwd"]))
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=fake_run), patch.object(
            remote, "unpack_and_normalize_bare", return_value=OID_2
        ) as unpack_mock:
            oid = transport.fetch_to_loose_repo(
                stage_repo, "alice", "wiki", "backup/wiki", FAKE_PERSONAL_TOKEN, max_pack_bytes=4096
            )
        self.assertEqual(oid, OID_2)
        self.assertEqual(len(calls), 2)
        init_cmd, init_env, _ = calls[0]
        fetch_cmd, fetch_env, _ = calls[1]
        self.assertEqual(init_env["GIT_ALLOW_PROTOCOL"], "")
        self.assertIn("--bare", init_cmd)
        self.assertEqual(fetch_env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertIn("GIT_ASKPASS", fetch_env)
        self.assertIn("core.hooksPath=" + os.devnull, fetch_cmd)
        self.assertIn("credential.helper=", fetch_cmd)
        self.assertIn("transfer.fsckObjects=true", fetch_cmd)
        self.assertIn("fetch.fsckObjects=true", fetch_cmd)
        self.assertIn("submodule.recurse=false", fetch_cmd)
        self.assertIn("--no-tags", fetch_cmd)
        self.assertIn("--no-recurse-submodules", fetch_cmd)
        self.assertEqual(
            fetch_cmd[-3:],
            ["--", "https://github.com/alice/wiki.git", "refs/heads/backup/wiki:refs/heads/wiki"],
        )
        self.assertNotIn(FAKE_PERSONAL_TOKEN, " ".join(fetch_cmd))
        self.assertEqual(unpack_mock.call_args.kwargs["max_pack_bytes"], 4096)
        self.assertEqual(unpack_mock.call_args.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")

        # Failure during fetch maps to fetch_failed with zero token leakage
        def fail_fetch(cmd, **kwargs):
            if "fetch" in cmd:
                return subprocess.CompletedProcess(cmd, 128, b"", FAKE_PERSONAL_TOKEN.encode())
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=fail_fetch):
            with self.assertRaises(Refused) as ctx:
                transport.fetch_to_loose_repo(stage_repo, "alice", "wiki", "wiki", FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report, {"error": "fetch_failed"})
        self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

    def test_unpack_and_normalize_bare_real_repack_and_limits(self):
        source = self.folder / "wiki-src"
        source.mkdir()
        repo = self.folder / "packed-stage.git"
        repo.mkdir()
        owner_binding = files.binding(source)
        target_binding = files.binding(repo)

        data1 = {"attachments/img.png": b"\x89PNG\r\n\x1a\n1", "home.md": b"# Version 1\n"}
        v1 = files.manifest("demo", owner_binding, data1, saving=True)
        c1 = git.append(repo, None, v1, data1, source, target_binding)

        data2 = {"attachments/img.png": b"\x89PNG\r\n\x1a\n2", "home.md": b"# Version 2\n"}
        v2 = files.manifest("demo", owner_binding, data2, saving=True)
        c2 = git.append(repo, c1, v2, data2, source, target_binding)

        git_exe = git.find_git(repo)
        env = remote.isolated_git_env(allow_protocol="")

        # Repack into packfile + pack-refs + drop non-P1 artifacts so git.head() fails!
        subprocess.run([str(git_exe), "repack", "-ad"], cwd=repo, env=env, check=True, capture_output=True)
        subprocess.run([str(git_exe), "pack-refs", "--all"], cwd=repo, env=env, check=True, capture_output=True)
        (repo / "FETCH_HEAD").write_text("dummy\n", encoding="utf-8")
        (repo / "description").write_text("desc\n", encoding="utf-8")
        (repo / "hooks").mkdir(exist_ok=True)
        (repo / "hooks" / "post-receive").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (repo / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tbare = true\n[remote \"origin\"]\n\turl = https://example.invalid/a.git\n", encoding="utf-8")

        packs = list((repo / "objects" / "pack").glob("*.pack"))
        self.assertTrue(packs, "expected git repack -ad to produce a packfile")

        # 1. Verify max_pack_bytes overflow rejects on a copy
        overflow_repo = self.folder / "overflow.git"
        shutil.copytree(repo, overflow_repo)
        self.addCleanup(lambda: shutil.rmtree(overflow_repo, onerror=_remove_readonly) if overflow_repo.exists() else None)
        with self.assertRaises(Refused) as ctx:
            remote.unpack_and_normalize_bare(overflow_repo, git_exe=git_exe, env=env, max_pack_bytes=10)
        self.assertEqual(ctx.exception.report["error"], "pack_too_large")

        # 2. Verify corrupt pack rejects on a copy
        corrupt_repo = self.folder / "corrupt.git"
        shutil.copytree(repo, corrupt_repo)
        self.addCleanup(lambda: shutil.rmtree(corrupt_repo, onerror=_remove_readonly) if corrupt_repo.exists() else None)
        for p in (corrupt_repo / "objects" / "pack").glob("*.pack"):
            os.chmod(p, stat.S_IWRITE)
            p.write_bytes(b"PACK\x00\x00\x00\x02corrupted_bytes_here")
        with self.assertRaises(Refused) as ctx:
            remote.unpack_and_normalize_bare(corrupt_repo, git_exe=git_exe, env=env)
        self.assertEqual(ctx.exception.report["error"], "invalid_pack")

        # 3. Real unpack and normalize passes strict P1 git.head() and read_version()!
        self.addCleanup(lambda: shutil.rmtree(repo, onerror=_remove_readonly) if repo.exists() else None)
        oid = remote.unpack_and_normalize_bare(repo, git_exe=git_exe, env=env)
        self.assertEqual(oid, c2)
        self.assertEqual(list((repo / "objects" / "pack").iterdir()), [])
        self.assertEqual(git.head(repo), c2)
        ver1, files1 = git.read_version(repo, c2, c1, "demo")
        self.assertEqual(ver1, v1)
        self.assertEqual(files1, data1)
        ver2, files2 = git.read_version(repo, c2, c2, "demo")
        self.assertEqual(ver2, v2)
        self.assertEqual(files2, data2)

        # 4. Loose-only repo (no .pack) normalizes cleanly; orphan .idx rejects with invalid_pack
        loose_repo = self.folder / "loose-only.git"
        shutil.copytree(repo, loose_repo)
        self.addCleanup(lambda: shutil.rmtree(loose_repo, onerror=_remove_readonly) if loose_repo.exists() else None)
        (loose_repo / "FETCH_HEAD").write_text("x\n", encoding="utf-8")
        self.assertEqual(remote.unpack_and_normalize_bare(loose_repo, git_exe=git_exe, env=env), c2)
        self.assertEqual(git.head(loose_repo), c2)

        (loose_repo / "objects" / "pack" / "orphan.idx").write_bytes(b"not-a-pack")
        with self.assertRaises(Refused) as ctx:
            remote.unpack_and_normalize_bare(loose_repo, git_exe=git_exe, env=env)
        self.assertEqual(ctx.exception.report["error"], "invalid_pack")

    def test_transport_rejects_non_github_targets_and_bad_commit(self):
        transport = remote.GitHttpsTransport(git_exe=Path("git"))
        with self.assertRaises(Refused) as ctx:
            transport.ls_remote(self.folder, "file:///tmp", "repo", FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_target")

        with self.assertRaises(Refused) as ctx:
            transport.push_fast_forward(self.folder, "alice", "wiki", "wiki", "short", FAKE_PERSONAL_TOKEN)
        self.assertEqual(ctx.exception.report["error"], "invalid_commit")


class StubTransport:
    """In-memory / local-copy Git transport double for unit testing wiki_github.py state machine."""

    def __init__(
        self,
        *,
        refs: dict[str, str] | None = None,
        post_push_refs: dict[str, str] | None = None,
        fail_ls_remote: bool = False,
        fail_ls_remote_after_push: bool = False,
        push_exc: BaseException | None = None,
        fetch_source_repo: Path | None = None,
        fetch_oid: str | None = None,
        fetch_exc: BaseException | None = None,
        client: FakeMetadataClient | None = None,
        on_push=None,
    ):
        self.refs = dict(refs or {})
        self.post_push_refs = dict(post_push_refs) if post_push_refs is not None else None
        self.fail_ls_remote = fail_ls_remote
        self.fail_ls_remote_after_push = fail_ls_remote_after_push
        self.push_exc = push_exc
        self.fetch_source_repo = fetch_source_repo
        self.fetch_oid = fetch_oid
        self.fetch_exc = fetch_exc
        self.client = client
        self.on_push = on_push
        self.pushed = False
        self.calls: list[tuple] = []
        self.pushed_stage_dirs: list[Path] = []

    def ls_remote(self, work_dir: Path, owner: str, repo: str, token: str) -> dict[str, str]:
        self.calls.append(("ls_remote", owner, repo))
        if self.fail_ls_remote or (self.fail_ls_remote_after_push and self.pushed):
            raise Refused("ls_remote_failed")
        if self.pushed and self.post_push_refs is not None:
            return dict(self.post_push_refs)
        return dict(self.refs)

    def push_fast_forward(
        self,
        stage_repo: Path,
        owner: str,
        repo: str,
        branch: str,
        local_head: str,
        token: str,
    ) -> None:
        self.pushed = True
        self.calls.append(("push_fast_forward", owner, repo, branch, local_head))
        self.pushed_stage_dirs.append(stage_repo.resolve())
        if self.push_exc is not None:
            raise self.push_exc
        self.refs[f"refs/heads/{branch}"] = local_head
        if self.client is not None:
            self.client.refs[f"refs/heads/{branch}"] = local_head
        if self.on_push is not None:
            self.on_push(stage_repo, owner, repo, branch, local_head)

    def fetch_to_loose_repo(
        self,
        stage_repo: Path,
        owner: str,
        repo: str,
        branch: str,
        token: str,
        *,
        max_pack_bytes: int = remote.MAX_PACK_BYTES,
    ) -> str:
        self.calls.append(("fetch_to_loose_repo", owner, repo, branch))
        if self.fetch_exc is not None:
            raise self.fetch_exc
        if self.fetch_source_repo is not None:
            shutil.copytree(self.fetch_source_repo, stage_repo, dirs_exist_ok=True)
            head_oid = git.head(stage_repo)
            return self.fetch_oid if self.fetch_oid is not None else head_oid
        raise Refused("fetch_failed")


def _commit_p1(repo: Path, source_dir: Path, data: dict[str, bytes], *, source: str = "demo", base: str | None = None, saving: bool = True) -> str:
    sorted_data = dict(sorted(data.items()))
    owner_binding = files.binding(source_dir)
    if base is None:
        repo.mkdir(parents=True, exist_ok=True)
    target_binding = files.binding(repo)
    version = files.manifest(source, owner_binding, sorted_data, saving=saving)
    return git.append(repo, base, version, sorted_data, source_dir, target_binding)


def _write_raw_commit_to_p1(repo: Path, source_dir: Path, data: dict[str, bytes], manifest_obj: dict, *, base: str | None = None) -> str:
    """Write a commit directly into a bare P1 repo (bypassing manifest(saving=True)) for history-scan unit tests."""
    exe = git.find_git(repo, source_dir)

    def write_tree(node):
        rows = []
        for name, value in node.items():
            if isinstance(value, dict):
                oid = write_tree(value)
                mode = "040000 tree"
            else:
                oid = git.git(repo, "hash-object", "--stdin", "--no-filters", "-w", data=value, executable=exe)
                mode = "100644 blob"
            rows.append(f"{mode} {oid}\t{name}\0")
        return git.git(repo, "mktree", "-z", data="".join(rows).encode(), executable=exe)

    if base is None:
        repo.mkdir(parents=True, exist_ok=True)
        git.git(repo, "init", "--quiet", "--bare", "--template=", "--initial-branch=wiki", ".", executable=exe)
        (repo / "config").write_bytes(git.CONFIG)
    root = write_tree({"manifest.json": files.encode(manifest_obj), "files": git.nested(data)})
    parents = ["-p", base] if base else []
    oid = git.git(repo, "commit-tree", root, *parents, data=b"Synthetic P1 version\n", executable=exe)
    git.git(repo, "update-ref", git.REF, oid, base or "0" * 40, executable=exe)
    return oid


class TestWikiGithubCliAndParsing(unittest.TestCase):
    def setUp(self):
        def _block_network(*args, **kwargs):
            raise AssertionError("live network call is forbidden in offline unit tests")

        self.enterContext(patch.object(socket, "create_connection", side_effect=_block_network))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=_block_network))
        self.enterContext(patch.object(socket, "gethostbyname", side_effect=_block_network))
        self.folder = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=_outside_temp_root()))
        ).resolve()
        self.source_dir = self.folder / "wiki-src"
        self.source_dir.mkdir()
        self.repo = self.folder / "history.git"
        self.dest = self.folder / "restore-dest"
        self.dest.mkdir()
        self.env = {
            "EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN,
            "EXO_GITHUB_COMPANY_TOKEN": FAKE_COMPANY_TOKEN,
        }

    def _base_push(self, **overrides):
        params = {
            "source": "demo",
            "repo": str(self.repo),
            "classification": "personal",
            "target": "alice/wiki",
            "branch": "wiki",
        }
        params.update(overrides)
        argv = ["push"]
        for k, v in params.items():
            argv.extend([f"--{k}", str(v)])
        return argv

    def _base_restore(self, **overrides):
        params = {
            "source": "demo",
            "classification": "personal",
            "target": "alice/wiki",
            "branch": "wiki",
            "commit": OID_1,
            "dest": str(self.dest),
        }
        params.update(overrides)
        argv = ["restore"]
        for k, v in params.items():
            argv.extend([f"--{k}", str(v)])
        return argv

    def test_duplicate_options_and_invalid_arguments(self):
        # Duplicate --source in push and --branch=... + --branch in restore
        with self.assertRaises(Refused) as ctx:
            wiki_github.parse([*self._base_push(), "--source", "other"])
        self.assertEqual(ctx.exception.report["error"], "duplicate_option")

        with self.assertRaises(Refused) as ctx:
            wiki_github.parse([*self._base_restore(), "--branch=main"])
        self.assertEqual(ctx.exception.report["error"], "duplicate_option")

        # Invalid --source (including default and embedded tokens)
        for bad_source in ("default", "Bad Source", "UPPER", f"src_{FAKE_PERSONAL_TOKEN}", "ghp_12345678901234567890"):
            with self.subTest(bad_source=bad_source):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.parse(self._base_push(source=bad_source))
                self.assertEqual(ctx.exception.report["error"], "invalid_source")
                self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

        # Invalid classification, target, branch, abbreviated commit
        with self.assertRaises(Refused) as ctx:
            wiki_github.parse(self._base_push(classification="public"))
        self.assertEqual(ctx.exception.report["error"], "invalid_classification")

        with self.assertRaises(Refused) as ctx:
            wiki_github.parse(self._base_push(target="https://github.com/alice/wiki"))
        self.assertEqual(ctx.exception.report["error"], "invalid_target")

        with self.assertRaises(Refused) as ctx:
            wiki_github.parse(self._base_push(branch="refs/heads/wiki"))
        self.assertEqual(ctx.exception.report["error"], "invalid_branch")

        for bad_commit in (OID_1[:12], "A" * 40, "z" * 40, ""):
            with self.subTest(bad_commit=bad_commit):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.parse(self._base_restore(commit=bad_commit))
                self.assertEqual(ctx.exception.report["error"], "full_commit_required")

    def test_main_emits_sanitized_json_and_action_on_failure(self):
        def call_main(argv):
            with patch.object(wiki_github, "emit") as mock_emit:
                wiki_github.main(argv)
            return mock_emit.call_args.args

        # Unknown subcommand -> invalid_input, action=None
        report, code = call_main(["bogus"])
        self.assertEqual((code, report["ok"], report["error"], report["action"]), (1, False, "invalid_input", None))

        # Refused error in push -> preserves action="push"
        report, code = call_main(self._base_push(source="default"))
        self.assertEqual((code, report["ok"], report["error"], report["action"]), (1, False, "invalid_source", "push"))

        # Refused error in restore -> preserves action="restore"
        report, code = call_main(self._base_restore(commit="abc"))
        self.assertEqual((code, report["ok"], report["error"], report["action"]), (1, False, "full_commit_required", "restore"))

        # Unexpected ValueError inside run -> invalid_input without leaking message
        with patch.object(wiki_github, "run", side_effect=ValueError(f"boom {FAKE_PERSONAL_TOKEN}")):
            report, code = call_main(["push", "--source", "demo"])
        self.assertEqual((code, report["ok"], report["error"], report["action"]), (1, False, "invalid_input", "push"))
        self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(report))

    def test_push_repository_location_checks(self):
        client = FakeMetadataClient()
        transport = StubTransport()

        # Missing repository
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._base_push(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "missing_repository")
        self.assertEqual(client.calls, [])

        # Empty directory (not a valid P1 bare repo)
        self.repo.mkdir()
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._base_push(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "invalid_repository")
        self.assertEqual(client.calls, [])

        # Inside a git checkout -> inside_repository
        checkout = self.folder / "checkout"
        (checkout / ".git").mkdir(parents=True)
        in_checkout = checkout / "hist.git"
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._base_push(repo=in_checkout), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "inside_repository")

        # Protected directory overlap -> overlap
        state_dir = self.folder / "exo-state"
        state_dir.mkdir()
        env_with_state = {**self.env, "EXOCORTEX_STATE_DIR": str(state_dir)}
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._base_push(repo=state_dir / "hist.git"), metadata_client=client, transport=transport, environ=env_with_state)
        self.assertEqual(ctx.exception.report["error"], "overlap")


class TestPushHistoryAndPreview(unittest.TestCase):
    def setUp(self):
        def _block_network(*args, **kwargs):
            raise AssertionError("live network call is forbidden in offline unit tests")

        self.enterContext(patch.object(socket, "create_connection", side_effect=_block_network))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=_block_network))
        self.enterContext(patch.object(socket, "gethostbyname", side_effect=_block_network))
        self.folder = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=_outside_temp_root()))
        ).resolve()
        self.source_dir = self.folder / "wiki-src"
        self.source_dir.mkdir()
        self.repo = self.folder / "history.git"
        self.env = {"EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN}
        self.addCleanup(
            lambda: shutil.rmtree(self.repo, onerror=_remove_readonly) if self.repo.exists() else None
        )

    def _push_argv(self, *, repo: Path | None = None, source: str = "demo", approve: str | None = None, accept_warnings: bool = False):
        argv = [
            "push",
            "--source",
            source,
            "--repo",
            str(repo or self.repo),
            "--classification",
            "personal",
            "--target",
            "alice/wiki",
            "--branch",
            "wiki",
        ]
        if approve is not None:
            argv.extend(["--approve", approve])
        if accept_warnings:
            argv.append("--accept-warnings")
        return argv

    def test_extra_github_token_prefixes_scanned_across_full_history(self):
        token_samples = [
            ("github_pat", "github_pat_11ABCDEF0123456789_xyz987654321000000"),
            ("gho", "gho_0123456789abcdefghij1234"),
            ("ghu", "ghu_0123456789ABCDEFGHIJ1234"),
            ("ghs", "ghs_0123456789abcdefghij5678"),
            ("ghr", "ghr_0123456789abcdefghij9012"),
        ]
        for label, sample in token_samples:
            with self.subTest(prefix=label):
                repo = self.folder / f"tok-{label}.git"
                self.addCleanup(lambda r=repo: shutil.rmtree(r, onerror=_remove_readonly) if r.exists() else None)
                c1 = _commit_p1(repo, self.source_dir, {"note.md": f"# Secret\n{sample}\n".encode("utf-8")})
                c2 = _commit_p1(repo, self.source_dir, {"note.md": b"# Clean head\n"}, base=c1)
                self.assertNotEqual(c1, c2)

                client = FakeMetadataClient(refs={})
                transport = StubTransport(refs={})
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(self._push_argv(repo=repo), metadata_client=client, transport=transport, environ=self.env)
                report = ctx.exception.report
                self.assertEqual(report["error"], "history_blocked")
                self.assertEqual(
                    report["issues"],
                    [{"commit": c1, "path": "note.md", "code": "github_token", "count": 1}],
                )
                self.assertNotIn(sample, json.dumps(report))
                self.assertFalse(transport.pushed)

    def test_cjk_and_underscore_adjacent_tokens_and_chinese_filename_blocked_in_history(self):
        # 1. CJK-adjacent & underscore-suffix tokens in earlier commit c1 (while HEAD c2 is clean)
        content_cases = [
            ("cjk_prefix_pat", "我的令牌github_pat_11ABCDEF0123456789_xyz987654321000000"),
            ("cjk_suffix_gho", "gho_0123456789abcdefghij1234请勿泄露"),
            ("underscore_suffix_gho", "gho_0123456789abcdefghij1234_backup"),
        ]
        for label, payload in content_cases:
            with self.subTest(content_case=label):
                repo = self.folder / f"cjk-{label}.git"
                self.addCleanup(lambda r=repo: shutil.rmtree(r, onerror=_remove_readonly) if r.exists() else None)
                c1 = _commit_p1(repo, self.source_dir, {"note.md": f"# 笔记\n{payload}\n".encode("utf-8")})
                c2 = _commit_p1(repo, self.source_dir, {"note.md": b"# Clean\n"}, base=c1)
                self.assertNotEqual(c1, c2)

                client = FakeMetadataClient(refs={})
                transport = StubTransport(refs={})
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(self._push_argv(repo=repo), metadata_client=client, transport=transport, environ=self.env)
                report = ctx.exception.report
                self.assertEqual(report["error"], "history_blocked")
                self.assertEqual(
                    report["issues"],
                    [{"commit": c1, "path": "note.md", "code": "github_token", "count": 1}],
                )
                self.assertNotIn("github_pat_11ABCDEF", json.dumps(report))
                self.assertNotIn("gho_0123456789", json.dumps(report))
                self.assertFalse(transport.pushed)

        # 2. Chinese filename containing github_pat_ or gho_ in earlier commit c1 blocked as unsafe_path
        filename_cases = [
            ("cn_pat_name", "目录/令牌github_pat_11ABCDEF0123456789_xyz987654321说明.md"),
            ("cn_gho_name", "凭证gho_0123456789abcdefghij_backup.md"),
        ]
        for label, bad_name in filename_cases:
            with self.subTest(filename_case=label):
                repo = self.folder / f"fn-{label}.git"
                self.addCleanup(lambda r=repo: shutil.rmtree(r, onerror=_remove_readonly) if r.exists() else None)
                c1 = _commit_p1(repo, self.source_dir, {bad_name: b"# Normal body\n"})
                c2 = _commit_p1(repo, self.source_dir, {"clean.md": b"# Clean head\n"}, base=c1)
                self.assertNotEqual(c1, c2)

                client = FakeMetadataClient(refs={})
                transport = StubTransport(refs={})
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(self._push_argv(repo=repo), metadata_client=client, transport=transport, environ=self.env)
                self.assertEqual(ctx.exception.report["error"], "unsafe_path")
                self.assertNotIn("github_pat_11ABCDEF", json.dumps(ctx.exception.report))
                self.assertNotIn("gho_0123456789", json.dumps(ctx.exception.report))
                self.assertFalse(transport.pushed)

    def test_host_sensitive_path_private_key_and_corrupt_unchanged_blocked(self):
        # 1. Commit with host sensitive path (bypassing saving=True) caught on push scan
        home_str = str(Path.home())
        repo_path = self.folder / "host-path.git"
        self.addCleanup(lambda: shutil.rmtree(repo_path, onerror=_remove_readonly) if repo_path.exists() else None)
        c1 = _commit_p1(repo_path, self.source_dir, {"a.md": f"# Leak\n{home_str}\n".encode("utf-8")}, saving=False)
        c2 = _commit_p1(repo_path, self.source_dir, {"a.md": b"# Clean\n"}, base=c1, saving=True)
        client = FakeMetadataClient(refs={})
        transport = StubTransport(refs={})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(repo=repo_path), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "history_blocked")
        self.assertEqual(ctx.exception.report["issues"][0]["commit"], c1)
        self.assertEqual(ctx.exception.report["issues"][0]["code"], "host_sensitive_path")
        self.assertNotIn(home_str, json.dumps(ctx.exception.report))

        # 2. Tampered historical commit with private key caught as history_blocked (zero text echo)
        repo_pk = self.folder / "privkey.git"
        self.addCleanup(lambda: shutil.rmtree(repo_pk, onerror=_remove_readonly) if repo_pk.exists() else None)
        bad_raw = b"# Key\n-----BEGIN RSA PRIVATE KEY-----\nSECRET_BODY_DO_NOT_ECHO\n"
        fake_manifest = {
            "format": 1,
            "rules": 1,
            "limits": 1,
            "source": "demo",
            "binding": files.binding(self.source_dir),
            "files": [{"path": "k.md", "type": "markdown", "bytes": len(bad_raw), "sha256": files.sha(bad_raw)}],
            "warnings": [],
        }
        pk1 = _write_raw_commit_to_p1(repo_pk, self.source_dir, {"k.md": bad_raw}, fake_manifest)
        pk2 = _commit_p1(repo_pk, self.source_dir, {"k.md": b"# Clean\n"}, base=pk1)
        self.assertNotEqual(pk1, pk2)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(repo=repo_pk), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "history_blocked")
        self.assertEqual(ctx.exception.report["issues"][0]["commit"], pk1)
        self.assertEqual(ctx.exception.report["issues"][0]["code"], "private_key")
        self.assertNotIn("SECRET_BODY_DO_NOT_ECHO", json.dumps(ctx.exception.report))

        # 3. Unchanged repo (remote_head == local_head) containing github_pat_ is NEVER silently accepted
        repo_same = self.folder / "same-token.git"
        self.addCleanup(lambda: shutil.rmtree(repo_same, onerror=_remove_readonly) if repo_same.exists() else None)
        s1 = _commit_p1(repo_same, self.source_dir, {"a.md": f"# Token\n{FAKE_PERSONAL_TOKEN}\n".encode("utf-8")})
        same_client = FakeMetadataClient(refs={"refs/heads/wiki": s1})
        same_transport = StubTransport(refs={"refs/heads/wiki": s1})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(repo=repo_same), metadata_client=same_client, transport=same_transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "history_blocked")
        self.assertNotIn(FAKE_PERSONAL_TOKEN, json.dumps(ctx.exception.report))

    def test_merge_commit_and_corrupt_historical_blob_rejected(self):
        # 1. Merge commit (two parents) rejected
        c1 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V1\n"})
        c2 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V2\n"}, base=c1)
        exe = git.find_git(self.repo, self.source_dir)
        tree_oid = git.history(self.repo, c2, c2)
        merge_oid = git.git(self.repo, "commit-tree", tree_oid, "-p", c2, "-p", c1, data=b"Merge\n", executable=exe)
        git.git(self.repo, "update-ref", git.REF, merge_oid, c2, executable=exe)

        client = FakeMetadataClient(refs={})
        transport = StubTransport(refs={})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "invalid_repository")

        # 2. Corrupt blob in earlier commit c1 (while HEAD c2 blobs are healthy) rejected
        repo2 = self.folder / "corrupt-hist.git"
        self.addCleanup(lambda: shutil.rmtree(repo2, onerror=_remove_readonly) if repo2.exists() else None)
        h1 = _commit_p1(repo2, self.source_dir, {"a.md": b"# V1 unique content\n"})
        h2 = _commit_p1(repo2, self.source_dir, {"a.md": b"# V2 fresh content\n"}, base=h1)
        self.assertNotEqual(h1, h2)
        h1_tree = git.tree(repo2, git.history(repo2, h2, h1), 2)
        h1_files = git.tree(repo2, h1_tree["files"][1], 1)
        blob_oid = h1_files["a.md"][1]
        blob_path = repo2 / "objects" / blob_oid[:2] / blob_oid[2:]
        os.chmod(blob_path, stat.S_IWRITE | stat.S_IREAD)
        blob_path.write_bytes(b"corrupted-zlib-bytes")

        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(repo=repo2), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "corrupt_object")

    def test_removed_in_history_and_delete_propagation_matrix(self):
        # 1. Incremental push where v2 adds temp.md and v3 removes temp.md -> removed_files_in_history
        c1 = _commit_p1(self.repo, self.source_dir, {"keep.md": b"# Keep\n"})
        c2 = _commit_p1(self.repo, self.source_dir, {"keep.md": b"# Keep\n", "temp.md": b"# Retracted\n"}, base=c1)
        c3 = _commit_p1(self.repo, self.source_dir, {"keep.md": b"# Keep v3\n"}, base=c2)
        self.assertEqual(git.head(self.repo), c3)

        client = FakeMetadataClient(refs={"refs/heads/wiki": c1})
        transport = StubTransport(refs={"refs/heads/wiki": c1})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report, {"error": "removed_files_in_history", "paths": ["temp.md"]})

        # 2. Incremental push where remote (c2) has temp.md and local (c3) removed it -> delete_propagation_blocked
        client2 = FakeMetadataClient(refs={"refs/heads/wiki": c2})
        transport2 = StubTransport(refs={"refs/heads/wiki": c2})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(), metadata_client=client2, transport=transport2, environ=self.env)
        self.assertEqual(ctx.exception.report, {"error": "delete_propagation_blocked", "removed": ["temp.md"]})

    def test_warnings_matrix_historical_warnings_and_digest_invalidation(self):
        # v1 has an external URL; v2 removes the external URL -> initial push [v1, v2] STILL has warning!
        c1 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V1\n[ext](https://example.invalid/one)\n"})
        c2 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V2 clean\n"}, base=c1)
        client = FakeMetadataClient(refs={})
        transport = StubTransport(refs={})

        # --accept-warnings without --approve -> approval_required before any network call
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(accept_warnings=True), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "approval_required")
        self.assertEqual(client.calls, [])

        preview = wiki_github.run(self._push_argv(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(preview["commits_to_push"], [c1, c2])
        self.assertEqual(preview["warnings"], [{"path": "a.md", "code": "external_url", "count": 1}])
        self.assertFalse(transport.pushed)

        # Missing --accept-warnings -> accept_warnings_required
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(approve=preview["digest"]), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "accept_warnings_required")
        self.assertFalse(transport.pushed)

        # Adding another commit that changes warnings invalidates digest -> preview_changed
        c3 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V3\n[ext](https://example.invalid/two)\n"}, base=c2)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(approve=preview["digest"], accept_warnings=True),
                metadata_client=client,
                transport=transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "preview_changed")
        self.assertFalse(transport.pushed)

        # Incremental push after c1 is already on remote (only [c2] has zero warnings) rejects --accept-warnings
        repo_clean = self.folder / "clean-inc.git"
        self.addCleanup(lambda: shutil.rmtree(repo_clean, onerror=_remove_readonly) if repo_clean.exists() else None)
        k1 = _commit_p1(repo_clean, self.source_dir, {"a.md": b"# V1\n[ext](https://example.invalid/one)\n"})
        k2 = _commit_p1(repo_clean, self.source_dir, {"a.md": b"# V2 clean\n"}, base=k1)
        inc_client = FakeMetadataClient(refs={"refs/heads/wiki": k1})
        inc_transport = StubTransport(refs={"refs/heads/wiki": k1}, client=inc_client)
        inc_preview = wiki_github.run(self._push_argv(repo=repo_clean), metadata_client=inc_client, transport=inc_transport, environ=self.env)
        self.assertEqual(inc_preview["warnings"], [])
        self.assertEqual(inc_preview["commits_to_push"], [k2])
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(repo=repo_clean, approve=inc_preview["digest"], accept_warnings=True),
                metadata_client=inc_client,
                transport=inc_transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "remove_accept_warnings")

        # Approve without --accept-warnings succeeds and pushes from isolated copy (never original repo)
        pushed = wiki_github.run(
            self._push_argv(repo=repo_clean, approve=inc_preview["digest"]),
            metadata_client=inc_client,
            transport=inc_transport,
            environ=self.env,
        )
        self.assertEqual(pushed["status"], "pushed")
        self.assertEqual(pushed["commit"], k2)
        self.assertEqual(pushed["pushed_commits"], 1)
        self.assertNotIn(repo_clean.resolve(), inc_transport.pushed_stage_dirs)
        self.assertEqual(c3, git.head(self.repo))

    def test_ls_remote_mismatch_unchanged_and_verify_remote_states(self):
        c1 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V1\n"})

        # 1. REST refs disagree with live ls_remote -> remote_changed
        client = FakeMetadataClient(refs={})
        mismatch_transport = StubTransport(refs={"refs/heads/wiki": OID_1})
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._push_argv(), metadata_client=client, transport=mismatch_transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "remote_changed")

        # 2. Unchanged repeat push -> status="unchanged", pushed_commits=0, push_fast_forward not called
        same_client = FakeMetadataClient(refs={"refs/heads/wiki": c1})
        same_transport = StubTransport(refs={"refs/heads/wiki": c1})
        same_preview = wiki_github.run(self._push_argv(), metadata_client=same_client, transport=same_transport, environ=self.env)
        same_done = wiki_github.run(
            self._push_argv(approve=same_preview["digest"]),
            metadata_client=same_client,
            transport=same_transport,
            environ=self.env,
        )
        self.assertEqual(same_done["status"], "unchanged")
        self.assertEqual(same_done["commit"], c1)
        self.assertEqual(same_done["pushed_commits"], 0)
        self.assertFalse(same_transport.pushed)

        # 3. verify_remote state matrix
        clean_preview = wiki_github.run(self._push_argv(), metadata_client=client, transport=StubTransport(refs={}), environ=self.env)
        cases = [
            ("push_err_ls_fail", StubTransport(refs={}, push_exc=Refused("push_failed"), fail_ls_remote_after_push=True), "unknown"),
            ("push_err_present", StubTransport(refs={}, post_push_refs={"refs/heads/wiki": c1}, push_exc=Refused("push_failed")), "present"),
            ("push_err_unchanged", StubTransport(refs={}, post_push_refs={}, push_exc=Refused("push_failed")), "unchanged"),
            ("push_err_diverged", StubTransport(refs={}, post_push_refs={"refs/heads/wiki": OID_2}, push_exc=Refused("push_failed")), "diverged"),
            ("push_ok_ls_diverged", StubTransport(refs={}, post_push_refs={"refs/heads/wiki": OID_2}), "diverged"),
            ("push_ok_ls_fail", StubTransport(refs={}, fail_ls_remote_after_push=True), "unknown"),
        ]
        for label, tr, expected_state in cases:
            with self.subTest(case=label):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(
                        self._push_argv(approve=clean_preview["digest"]),
                        metadata_client=client,
                        transport=tr,
                        environ=self.env,
                    )
                self.assertEqual(
                    ctx.exception.report,
                    {"error": "verify_remote", "commit": c1, "state": expected_state},
                )

    def test_post_push_verifies_full_refs_and_remote_metadata(self):
        c1 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V1\n"})

        # 1. Extra ref appears on remote during push_fast_forward -> verify_remote(state="refs_changed")
        client1 = FakeMetadataClient(refs={})
        preview1 = wiki_github.run(
            self._push_argv(),
            metadata_client=client1,
            transport=StubTransport(refs={}),
            environ=self.env,
        )
        extra_ref_transport = StubTransport(
            refs={},
            post_push_refs={"refs/heads/wiki": c1, "refs/heads/rogue": OID_2},
            client=client1,
        )
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(approve=preview1["digest"]),
                metadata_client=client1,
                transport=extra_ref_transport,
                environ=self.env,
            )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_remote", "commit": c1, "state": "refs_changed"},
        )

        # 2. Personal remote flips to visibility="public" during push -> verify_remote(state="metadata_changed")
        client2 = FakeMetadataClient(
            refs={},
            repo={
                "repo_id": 4242,
                "full_name": "alice/wiki",
                "owner_login": "alice",
                "owner_type": "User",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 16,
            },
        )
        preview2 = wiki_github.run(
            self._push_argv(),
            metadata_client=client2,
            transport=StubTransport(refs={}),
            environ=self.env,
        )
        flip_public = StubTransport(
            refs={},
            client=client2,
            on_push=lambda *_: client2.repo.update(visibility="public"),
        )
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(approve=preview2["digest"]),
                metadata_client=client2,
                transport=flip_public,
                environ=self.env,
            )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_remote", "commit": c1, "state": "metadata_changed"},
        )

        # 3. Company remote flips visibility "private" -> "internal" (still policy-allowed) during push -> metadata_changed
        policy_path = self.folder / "corp-post-push-policy.json"
        policy_path.write_text(
            json.dumps(
                {
                    "classification": "company",
                    "host": "github.com",
                    "owner": "acme",
                    "repo": "wiki",
                    "branch": "wiki",
                    "visibility": ["private", "internal"],
                    "approval_ref": "CHG-POST-1",
                    "allowed_collaborators": ["corp-bot"],
                    "allowed_teams": ["core"],
                }
            ),
            encoding="utf-8",
        )
        corp_env = {**self.env, "EXO_GITHUB_COMPANY_TOKEN": FAKE_COMPANY_TOKEN}
        corp_client = FakeMetadataClient(
            user="corp-bot",
            repo={
                "repo_id": 7001,
                "full_name": "acme/wiki",
                "owner_login": "acme",
                "owner_type": "Organization",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 16,
            },
            collaborators=[{"login": "corp-bot", "role": "admin"}],
            teams=[{"slug": "core", "permission": "push"}],
            refs={},
        )
        corp_argv = [
            "push",
            "--source",
            "demo",
            "--repo",
            str(self.repo),
            "--classification",
            "company",
            "--target",
            "acme/wiki",
            "--branch",
            "wiki",
            "--policy",
            str(policy_path),
        ]
        corp_preview = wiki_github.run(
            corp_argv,
            metadata_client=corp_client,
            transport=StubTransport(refs={}),
            environ=corp_env,
        )
        flip_internal = StubTransport(
            refs={},
            client=corp_client,
            on_push=lambda *_: corp_client.repo.update(visibility="internal"),
        )
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                [*corp_argv, "--approve", corp_preview["digest"]],
                metadata_client=corp_client,
                transport=flip_internal,
                environ=corp_env,
            )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_remote", "commit": c1, "state": "metadata_changed"},
        )

        # 4. Post-push audit REST error -> verify_remote(state="unknown")
        client4 = FakeMetadataClient(refs={})
        preview4 = wiki_github.run(
            self._push_argv(),
            metadata_client=client4,
            transport=StubTransport(refs={}),
            environ=self.env,
        )

        def break_audit(*_):
            def _fail(*args, **kwargs):
                raise Refused("github_api_failed")

            client4.get_repository = _fail

        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(approve=preview4["digest"]),
                metadata_client=client4,
                transport=StubTransport(refs={}, client=client4, on_push=break_audit),
                environ=self.env,
            )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_remote", "commit": c1, "state": "unknown"},
        )

        # 5. Post-push REST refs lag/drift from expected_refs -> verify_remote(state="metadata_changed")
        client5 = FakeMetadataClient(refs={})
        preview5 = wiki_github.run(
            self._push_argv(),
            metadata_client=client5,
            transport=StubTransport(refs={}),
            environ=self.env,
        )
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._push_argv(approve=preview5["digest"]),
                metadata_client=client5,
                # Do NOT sync client5.refs so post_audit["refs"] remains {} != expected_refs
                transport=StubTransport(refs={}),
                environ=self.env,
            )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_remote", "commit": c1, "state": "metadata_changed"},
        )

        # 6. Legitimate size_kib growth during push still succeeds!
        client6 = FakeMetadataClient(
            refs={},
            repo={
                "repo_id": 4242,
                "full_name": "alice/wiki",
                "owner_login": "alice",
                "owner_type": "User",
                "visibility": "private",
                "is_fork": False,
                "archived": False,
                "size_kib": 16,
            },
        )
        preview6 = wiki_github.run(
            self._push_argv(),
            metadata_client=client6,
            transport=StubTransport(refs={}),
            environ=self.env,
        )
        grow_size = StubTransport(
            refs={},
            client=client6,
            on_push=lambda *_: client6.repo.update(size_kib=128),
        )
        pushed = wiki_github.run(
            self._push_argv(approve=preview6["digest"]),
            metadata_client=client6,
            transport=grow_size,
            environ=self.env,
        )
        self.assertEqual(pushed["status"], "pushed")
        self.assertEqual(pushed["commit"], c1)

    def test_push_rejects_policy_inside_original_wiki_directory_and_uses_symlinks_true(self):
        c1 = _commit_p1(self.repo, self.source_dir, {"a.md": b"# V1\n"})
        policy_payload = json.dumps(
            {
                "classification": "personal",
                "host": "github.com",
                "owner": "alice",
                "repo": "wiki",
                "visibility": ["private"],
            }
        )

        # Direct child of original Wiki directory
        pol_direct = self.source_dir / "policy.json"
        pol_direct.write_text(policy_payload, encoding="utf-8")
        # Nested child inside original Wiki directory
        nested_dir = self.source_dir / "sub"
        nested_dir.mkdir()
        pol_nested = nested_dir / "policy.json"
        pol_nested.write_text(policy_payload, encoding="utf-8")

        client = FakeMetadataClient(refs={})
        transport = StubTransport(refs={})
        for pol in (pol_direct, pol_nested):
            with self.subTest(policy=pol.name):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(
                        [*self._push_argv(), "--policy", str(pol)],
                        metadata_client=client,
                        transport=transport,
                        environ=self.env,
                    )
                self.assertEqual(ctx.exception.report["error"], "original_directory")

        # Renamed original Wiki directory (same directory identity, different path)
        renamed_src = self.folder / "renamed-push-src"
        os.rename(self.source_dir, renamed_src)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                [*self._push_argv(), "--policy", str(renamed_src / "policy.json")],
                metadata_client=client,
                transport=transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "original_directory")

        # Verify execute_push invokes shutil.copytree with symlinks=True
        client_ok = FakeMetadataClient(refs={})
        preview = wiki_github.run(
            self._push_argv(),
            metadata_client=client_ok,
            transport=StubTransport(refs={}),
            environ=self.env,
        )
        real_copytree = shutil.copytree
        observed_kwargs: list[dict] = []

        def spy_copytree(*args, **kwargs):
            if args and Path(args[0]) == self.repo:
                observed_kwargs.append(dict(kwargs))
            return real_copytree(*args, **kwargs)

        with patch.object(shutil, "copytree", side_effect=spy_copytree):
            done = wiki_github.run(
                self._push_argv(approve=preview["digest"]),
                metadata_client=client_ok,
                transport=StubTransport(refs={}, client=client_ok),
                environ=self.env,
            )
        self.assertEqual(done["status"], "pushed")
        self.assertEqual(done["commit"], c1)
        self.assertEqual(len(observed_kwargs), 1)
        self.assertIs(observed_kwargs[0].get("symlinks"), True)


class TestRestoreAndAllowlistOut(unittest.TestCase):
    def setUp(self):
        def _block_network(*args, **kwargs):
            raise AssertionError("live network call is forbidden in offline unit tests")

        self.enterContext(patch.object(socket, "create_connection", side_effect=_block_network))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=_block_network))
        self.enterContext(patch.object(socket, "gethostbyname", side_effect=_block_network))
        self.folder = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=_outside_temp_root()))
        ).resolve()
        self.source_dir = self.folder / "orig-wiki"
        self.source_dir.mkdir()
        self.repo = self.folder / "remote-src.git"
        self.dest = self.folder / "restore-dest"
        self.dest.mkdir()
        self.env = {"EXO_GITHUB_PERSONAL_TOKEN": FAKE_PERSONAL_TOKEN}

        self.v1_data = {
            "attachments/pic.png": b"\x89PNG\r\n\x1a\nv1-pic",
            "docs/intro.md": b"# Intro\r\n![pic](../attachments/pic.png)\r\n",
            "目录/首页.md": "\ufeff# 首页\r\n[ext](https://example.invalid/x)\r\n".encode("utf-8"),
        }
        self.v1 = _commit_p1(self.repo, self.source_dir, self.v1_data)
        self.v2_data = {**self.v1_data, "extra.md": b"# V2 only\n"}
        self.v2 = _commit_p1(self.repo, self.source_dir, self.v2_data, base=self.v1)
        self.addCleanup(
            lambda: shutil.rmtree(self.repo, onerror=_remove_readonly) if self.repo.exists() else None
        )

    def _restore_argv(
        self,
        commit: str | None = None,
        *,
        source: str = "demo",
        dest: Path | None = None,
        allowlist_out: Path | None = None,
        policy: Path | None = None,
        approve: str | None = None,
    ):
        argv = [
            "restore",
            "--source",
            source,
            "--classification",
            "personal",
            "--target",
            "alice/wiki",
            "--branch",
            "wiki",
            "--commit",
            self.v1 if commit is None else commit,
            "--dest",
            str(self.dest if dest is None else dest),
        ]
        if allowlist_out is not None:
            argv.extend(["--allowlist-out", str(allowlist_out)])
        if policy is not None:
            argv.extend(["--policy", str(policy)])
        if approve is not None:
            argv.extend(["--approve", approve])
        return argv

    def test_restore_preview_commit_and_fetch_error_matrix(self):
        # Missing remote branch -> missing_remote_branch
        empty_client = FakeMetadataClient(refs={})
        transport = StubTransport(fetch_source_repo=self.repo)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(), metadata_client=empty_client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "missing_remote_branch")

        # Fetched OID disagrees with audited remote_head -> remote_changed
        client = FakeMetadataClient(refs={"refs/heads/wiki": self.v2})
        changed_transport = StubTransport(fetch_source_repo=self.repo, fetch_oid=self.v1)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(), metadata_client=client, transport=changed_transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "remote_changed")

        # Pack errors propagate cleanly without touching dest
        for code in ("pack_too_large", "invalid_pack", "fetch_failed"):
            with self.subTest(fetch_error=code):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(
                        self._restore_argv(),
                        metadata_client=client,
                        transport=StubTransport(fetch_exc=Refused(code)),
                        environ=self.env,
                    )
                self.assertEqual(ctx.exception.report["error"], code)
                self.assertEqual(list(self.dest.iterdir()), [])

        # Unreachable commit -> unreachable_commit
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(commit=OID_2), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "unreachable_commit")

        # Wrong source -> source_mismatch
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(source="other"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "source_mismatch")

    def test_restore_destination_original_directory_and_cleanup_verify_stage(self):
        client = FakeMetadataClient(refs={"refs/heads/wiki": self.v2})
        transport = StubTransport(fetch_source_repo=self.repo)

        # Missing dest -> missing_destination
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(dest=self.folder / "no-such-dir"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "missing_destination")

        # Non-empty dest -> destination_not_empty
        non_empty = self.folder / "non-empty"
        non_empty.mkdir()
        (non_empty / "keep").write_bytes(b"x")
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(dest=non_empty), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "destination_not_empty")

        # Renamed original wiki directory (different path, SAME inode/identity) -> original_directory
        renamed = self.folder / "renamed-orig-wiki"
        os.rename(self.source_dir, renamed)
        for child in list(renamed.iterdir()):
            child.unlink()
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(dest=renamed), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "original_directory")

        # Interrupted temp fetch cleanup -> verify_stage reporting stage path
        real_rmtree = shutil.rmtree
        created_stages: list[str] = []

        def fail_once(path, *args, **kwargs):
            created_stages.append(str(path))
            raise PermissionError("simulated cleanup block")

        with patch.object(shutil, "rmtree", side_effect=fail_once):
            with self.assertRaises(Refused) as ctx:
                wiki_github.run(self._restore_argv(), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "verify_stage")
        self.assertIn("stage", ctx.exception.report)
        for stage_path in created_stages:
            if Path(stage_path).exists():
                real_rmtree(stage_path, onerror=_remove_readonly)

    def test_allowlist_out_validation_digest_binding_and_atomic_delivery(self):
        client = FakeMetadataClient(refs={"refs/heads/wiki": self.v2})
        transport = StubTransport(fetch_source_repo=self.repo)
        policy_path = self.folder / "personal-policy.json"
        policy_path.write_text(
            json.dumps({"classification": "personal", "host": "github.com", "owner": "alice", "repo": "wiki", "visibility": ["private"]}),
            encoding="utf-8",
        )

        # 1. Inside --dest -> overlap
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=self.dest / "pages.txt"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "overlap")

        # 2. Inside protected ROOT / EXOCORTEX_STATE_DIR -> overlap
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=ROOT / "pages.txt"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "overlap")

        # 3. Same path as --policy -> overlap
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(policy=policy_path, allowlist_out=policy_path), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "overlap")

        # 4. Inside a git checkout -> inside_repository
        checkout = self.folder / "git-co"
        (checkout / ".git").mkdir(parents=True)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=checkout / "pages.txt"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "inside_repository")

        # 5. Relative path -> absolute_local_path_required
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=Path("pages.txt")), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "absolute_local_path_required")

        # 6. Existing file -> allowlist_exists (never overwrites)
        existing = self.folder / "existing-pages.txt"
        existing.write_bytes(b"keep-me\n")
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=existing), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "allowlist_exists")
        self.assertEqual(existing.read_bytes(), b"keep-me\n")

        # 7. Missing parent -> missing_allowlist_parent
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=self.folder / "missing-dir" / "pages.txt"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "missing_allowlist_parent")

        # 8. Inside original source directory -> original_directory
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(self._restore_argv(allowlist_out=self.source_dir / "pages.txt"), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(ctx.exception.report["error"], "original_directory")

        # 9. Digest binds --allowlist-out (adding, changing, or removing after preview -> preview_changed)
        preview_no_al = wiki_github.run(self._restore_argv(), metadata_client=client, transport=transport, environ=self.env)
        self.assertIsNone(preview_no_al["allowlist_out"])
        self.assertEqual(preview_no_al["markdown_files"], ["docs/intro.md", "目录/首页.md"])
        self.assertEqual(list(self.dest.iterdir()), [])

        al_a = self.folder / "pages-a.txt"
        al_b = self.folder / "pages-b.txt"
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._restore_argv(allowlist_out=al_a, approve=preview_no_al["digest"]),
                metadata_client=client,
                transport=transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "preview_changed")
        self.assertFalse(al_a.exists())
        self.assertEqual(list(self.dest.iterdir()), [])

        preview_with_al = wiki_github.run(self._restore_argv(allowlist_out=al_a), metadata_client=client, transport=transport, environ=self.env)
        self.assertEqual(preview_with_al["allowlist_out"], str(al_a))
        self.assertNotEqual(preview_with_al["digest"], preview_no_al["digest"])

        for mutated_al in (al_b, None):
            with self.subTest(mutated_al=mutated_al):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(
                        self._restore_argv(allowlist_out=mutated_al, approve=preview_with_al["digest"]),
                        metadata_client=client,
                        transport=transport,
                        environ=self.env,
                    )
                self.assertEqual(ctx.exception.report["error"], "preview_changed")
        self.assertFalse(al_a.exists())
        self.assertFalse(al_b.exists())
        self.assertEqual(list(self.dest.iterdir()), [])

        # 10. Approved restore delivers exact v1 bytes + UTF-8 LF markdown-only allowlist (no .git / manifest.json / v2 files)
        restored = wiki_github.run(
            self._restore_argv(allowlist_out=al_a, approve=preview_with_al["digest"]),
            metadata_client=client,
            transport=transport,
            environ=self.env,
        )
        self.assertEqual(restored["status"], "restored")
        delivered = self.dest / self.v1
        for rel, expected_raw in self.v1_data.items():
            self.assertEqual((delivered / rel).read_bytes(), expected_raw)
        self.assertFalse((delivered / ".git").exists())
        self.assertFalse((delivered / "manifest.json").exists())
        self.assertFalse((delivered / "extra.md").exists())
        self.assertEqual(al_a.read_bytes(), "docs/intro.md\n目录/首页.md\n".encode("utf-8"))

    def test_restore_allowlist_publish_failure_rolls_back_destination_and_locks_both_dirs(self):
        client = FakeMetadataClient(refs={"refs/heads/wiki": self.v2})
        transport = StubTransport(fetch_source_repo=self.repo)
        al_dir = self.folder / "aaa-allowlist-dir"
        al_dir.mkdir()
        al_out = al_dir / "pages.txt"

        preview = wiki_github.run(
            self._restore_argv(allowlist_out=al_out),
            metadata_client=client,
            transport=transport,
            environ=self.env,
        )

        # 1. Verify execute_restore locks BOTH dest and allowlist_out.parent in canonical sorted order
        real_lock = wiki_github.directory_lock
        acquired: list[Path] = []

        def spy_lock(path):
            acquired.append(path)
            return real_lock(path)

        with patch.object(wiki_github, "directory_lock", side_effect=spy_lock), patch.object(
            wiki_github, "_publish_allowlist", side_effect=Refused("allowlist_exists")
        ):
            with self.assertRaises(Refused) as ctx:
                wiki_github.run(
                    self._restore_argv(allowlist_out=al_out, approve=preview["digest"]),
                    metadata_client=client,
                    transport=transport,
                    environ=self.env,
                )
        self.assertEqual(ctx.exception.report["error"], "allowlist_exists")
        self.assertEqual(acquired, sorted([self.dest, al_dir], key=lambda p: str(p)))
        # Destination MUST be rolled back completely to empty!
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertFalse(al_out.exists())

        # 2. Fault injection: OSError during _publish_allowlist rolls back cleanly and re-raises OSError
        with patch.object(wiki_github, "_publish_allowlist", side_effect=OSError("simulated disk full")):
            with self.assertRaises(OSError):
                wiki_github.run(
                    self._restore_argv(allowlist_out=al_out, approve=preview["digest"]),
                    metadata_client=client,
                    transport=transport,
                    environ=self.env,
                )
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertFalse(al_out.exists())

        # 3. Fault injection: rollback rmtree fails -> raises Refused("verify_stage", stage=str(destination))
        real_rmtree = shutil.rmtree
        expected_dest = self.dest / self.v1

        def fail_dest_rmtree(path, *args, **kwargs):
            if Path(path) == expected_dest:
                raise PermissionError("simulated rollback block")
            return real_rmtree(path, *args, **kwargs)

        with patch.object(
            wiki_github, "_publish_allowlist", side_effect=Refused("allowlist_exists")
        ), patch.object(shutil, "rmtree", side_effect=fail_dest_rmtree):
            with self.assertRaises(Refused) as ctx:
                wiki_github.run(
                    self._restore_argv(allowlist_out=al_out, approve=preview["digest"]),
                    metadata_client=client,
                    transport=transport,
                    environ=self.env,
                )
        self.assertEqual(
            ctx.exception.report,
            {"error": "verify_stage", "stage": str(expected_dest)},
        )
        if expected_dest.exists():
            real_rmtree(expected_dest, onerror=_remove_readonly)

    def test_restore_rejects_policy_inside_original_wiki_directory_and_deleted_allowlist_path(self):
        client = FakeMetadataClient(refs={"refs/heads/wiki": self.v2})
        transport = StubTransport(fetch_source_repo=self.repo)
        policy_payload = json.dumps(
            {
                "classification": "personal",
                "host": "github.com",
                "owner": "alice",
                "repo": "wiki",
                "visibility": ["private"],
            }
        )

        # 1. Policy inside original Wiki directory (direct & nested)
        pol_direct = self.source_dir / "policy.json"
        pol_direct.write_text(policy_payload, encoding="utf-8")
        sub = self.source_dir / "nested"
        sub.mkdir()
        pol_nested = sub / "policy.json"
        pol_nested.write_text(policy_payload, encoding="utf-8")

        for pol in (pol_direct, pol_nested):
            with self.subTest(policy=pol.name):
                with self.assertRaises(Refused) as ctx:
                    wiki_github.run(
                        self._restore_argv(policy=pol),
                        metadata_client=client,
                        transport=transport,
                        environ=self.env,
                    )
                self.assertEqual(ctx.exception.report["error"], "original_directory")

        # 2. Policy inside renamed original Wiki directory (matched by directory identity)
        renamed = self.folder / "renamed-restore-src"
        os.rename(self.source_dir, renamed)
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._restore_argv(policy=renamed / "policy.json"),
                metadata_client=client,
                transport=transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "original_directory")

        # 3. --allowlist-out at the exact path of the deleted original Wiki directory
        shutil.rmtree(renamed)
        self.assertFalse(self.source_dir.exists())
        with self.assertRaises(Refused) as ctx:
            wiki_github.run(
                self._restore_argv(allowlist_out=self.source_dir),
                metadata_client=client,
                transport=transport,
                environ=self.env,
            )
        self.assertEqual(ctx.exception.report["error"], "original_directory")


if __name__ == "__main__":
    unittest.main()
