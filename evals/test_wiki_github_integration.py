"""Offline black-box integration tests for adapters/wiki_github.py (P2 GitHub Wiki backup).

Exercises real Git push/fetch/repack/unpack against local bare repositories via
offline test doubles (FakeMetadataClient + LocalBareGitTransport) and a strict
sys.addaudithook network/subprocess guard. Production code never supports file://.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

_EVALS = Path(__file__).resolve().parent
if str(_EVALS) not in sys.path:
    sys.path.insert(0, str(_EVALS))

from support import ROOT

for _path in (str(ROOT), str(ROOT / "tools")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from adapters import wiki_ctl, wiki_github_remote, wiki_version_git, wiki_versions
from adapters.wiki_version_files import Refused
from exo import wiki_runtime


CLI = ROOT / "adapters" / "wiki_github.py"
PNG = b"\x89PNG\r\n\x1a\n"
OID_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

TEST_PERSONAL_TOKEN = "ghp_FAKE_PERSONAL_NEVER_LEAK_1234567890"
TEST_COMPANY_TOKEN = "ghp_FAKE_COMPANY_NEVER_LEAK_0987654321"
POISON_TOKEN = "ghp_FAKE_NEVER_LEAK_1234567890"
POISON_COMPANY_TOKEN = "ghp_FAKE_COMPANY_POISON_9876543210"
FAKE_FINE_GRAINED_PAT = (
    "github_pat_11AAAAAAAAA0000000000_"
    "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
)
FAKE_OAUTH_TOKEN = "gho_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"

# Subprocess network & executable audit guard modeled on evals/test_wiki_version_integration.py.
GUARD = """
import os, runpy, shlex, sys
from pathlib import Path
sys.argv = sys.argv[1:]
root = Path(sys.argv[0]).parent.parent
sys.path[:0] = [str(root), str(root / "tools"), str(root / "evals")]
def check(event, args):
    if event.startswith(('socket.', 'http.client.', 'urllib.')) or event == 'os.system':
        os._exit(96)
    if event == 'subprocess.Popen':
        exe = args[0] or shlex.split(args[1], posix=False)[0].strip('"')
        if Path(exe).name.lower() not in ('git', 'git.exe'):
            os._exit(97)
sys.addaudithook(check)
runpy.run_path(sys.argv[0], run_name='__main__')
"""

# Audited subprocess harness that runs wiki_github.run() with offline test doubles
# while sys.addaudithook blocks all socket/http/urllib/os.system/non-git subprocess calls.
GUARD_INPROC_RUNNER = """
import json, os, shlex, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / "tools"), str(root / "evals")]
def check(event, args):
    if event.startswith(('socket.', 'http.client.', 'urllib.')) or event == 'os.system':
        os._exit(96)
    if event == 'subprocess.Popen':
        exe = args[0] or shlex.split(args[1], posix=False)[0].strip('"')
        if Path(exe).name.lower() not in ('git', 'git.exe'):
            os._exit(97)
sys.addaudithook(check)
payload = json.loads(sys.stdin.read())
from adapters import wiki_github
from adapters.wiki_version_files import Refused
from exo.protocol import emit
from test_wiki_github_integration import FakeMetadataClient, LocalBareGitTransport

remote_repo = Path(payload["remote_repo"])
client = FakeMetadataClient(remote_repo, **payload.get("client_kwargs", {}))
transport = LocalBareGitTransport(remote_repo, **payload.get("transport_kwargs", {}))
try:
    result = wiki_github.run(
        payload["argv"],
        metadata_client=client,
        transport=transport,
        environ=dict(os.environ),
    )
except Refused as exc:
    result = dict(ok=False, **exc.report)
emit(result, 0 if result.get("ok") else 1)
"""


def _github_module():
    from adapters import wiki_github

    return wiki_github


def inventory(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _clean_git_env(base_env: dict[str, str] | None = None, *, allow_protocol: str = "") -> dict[str, str]:
    return wiki_github_remote.isolated_git_env(base_env, allow_protocol=allow_protocol)


def _read_bare_refs(
    remote_repo: Path,
    *,
    git_exe: Path | None = None,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    repo_path = Path(remote_repo).resolve()
    exe = git_exe or wiki_version_git.find_git(repo_path)
    env = _clean_git_env(base_env, allow_protocol="")
    proc = subprocess.run(
        [str(exe), "-c", "core.hooksPath=" + os.devnull, "--git-dir", str(repo_path), "show-ref"],
        cwd=repo_path.parent,
        env=env,
        capture_output=True,
        timeout=60,
    )
    if proc.returncode == 1 and proc.stdout == b"":
        return {}
    if proc.returncode != 0:
        raise Refused("github_api_failed")
    refs: dict[str, str] = {}
    for line in proc.stdout.decode("utf-8").splitlines():
        if not line.strip():
            continue
        oid, ref = line.split(" ", 1)
        if not OID_RE.fullmatch(oid):
            raise Refused("invalid_github_response")
        refs[ref] = oid
    return dict(sorted(refs.items()))


def _init_bare_remote(
    path: Path,
    *,
    git_exe: Path | None = None,
    base_env: dict[str, str] | None = None,
    initial_branch: str = "wiki",
) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    exe = git_exe or wiki_version_git.find_git(path)
    env = _clean_git_env(base_env, allow_protocol="")
    subprocess.run(
        [
            str(exe),
            "-c",
            "core.hooksPath=" + os.devnull,
            "init",
            "--quiet",
            "--bare",
            "--template=",
            f"--initial-branch={initial_branch}",
            ".",
        ],
        cwd=path,
        env=env,
        capture_output=True,
        timeout=60,
        check=True,
    )
    return path


def _write_commit_to_bare(
    bare_repo: Path,
    *,
    filename: str,
    content: bytes,
    ref: str | None = None,
    parent: str | None = None,
    message: bytes = b"Synthetic remote commit\n",
    git_exe: Path | None = None,
    base_env: dict[str, str] | None = None,
) -> str:
    """Create a real commit directly in a local bare repository (for dirty/diverged/dangling fixtures)."""
    exe = git_exe or wiki_version_git.find_git(bare_repo)
    env = _clean_git_env(base_env, allow_protocol="")

    def _run(*args: str, data: bytes = b"") -> str:
        proc = subprocess.run(
            [str(exe), "-c", "core.hooksPath=" + os.devnull, "--git-dir", str(bare_repo), *args],
            input=data,
            cwd=bare_repo.parent,
            env=env,
            capture_output=True,
            timeout=60,
            check=True,
        )
        return proc.stdout.strip().decode("ascii")

    blob = _run("hash-object", "--stdin", "--no-filters", "-w", data=content)
    tree = _run("mktree", "-z", data=f"100644 blob {blob}\t{filename}\0".encode("utf-8"))
    commit_args = ["commit-tree", tree]
    if parent:
        commit_args.extend(["-p", parent])
    oid = _run(*commit_args, data=message)
    if ref:
        _run("update-ref", ref, oid)
    return oid


def _normalize_collaborators(entries) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for entry in entries:
        if isinstance(entry, str):
            items.append({"login": entry, "role": "admin"})
        elif isinstance(entry, dict):
            items.append({"login": entry["login"], "role": entry.get("role", "admin")})
        else:
            raise TypeError(f"unsupported collaborator entry: {entry!r}")
    items.sort(key=lambda row: (row["login"].lower(), row["login"], row["role"]))
    return items


def _normalize_teams(entries) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for entry in entries:
        if isinstance(entry, str):
            items.append({"slug": entry, "permission": "push"})
        elif isinstance(entry, dict):
            items.append({"slug": entry["slug"], "permission": entry.get("permission", "push")})
        else:
            raise TypeError(f"unsupported team entry: {entry!r}")
    items.sort(key=lambda row: (row["slug"].lower(), row["slug"], row["permission"]))
    return items


class FakeMetadataClient:
    """Offline GitHub REST metadata test double backed by a real local bare Git repo.

    Matches adapters.wiki_github_remote.GitHubApiClient's read-only interface:
    - ``get_authenticated_user(token) -> str``
    - ``get_repository(owner, repo, token) -> dict``
    - ``list_collaborators(owner, repo, token) -> list[dict]``
    - ``list_teams(owner, repo, token) -> list[dict]``
    - ``list_refs(owner, repo, token) -> dict[str, str]`` (reads live refs from ``remote_repo``)

    Tests may mutate ``visibility``, ``collaborators``, ``teams``, ``repo_id``,
    ``size_kib``, ``authenticated_user``, and ``fail_collaborators`` between calls.
    """

    def __init__(
        self,
        remote_repo: Path,
        *,
        repo_id: int = 100001,
        owner_login: str = "tester",
        owner_type: str = "User",
        repo_name: str | None = None,
        visibility: str = "private",
        is_fork: bool = False,
        archived: bool = False,
        size_kib: int = 64,
        authenticated_user: str = "tester",
        collaborators: list[str | dict] | tuple[str | dict, ...] | None = None,
        teams: list[str | dict] | tuple[str | dict, ...] = (),
        fail_collaborators: bool = False,
        fail_teams: bool = False,
        base_env: dict[str, str] | None = None,
    ):
        self.remote_repo = Path(remote_repo).resolve()
        self.repo_id = repo_id
        self.owner_login = owner_login
        self.owner_type = owner_type
        self.repo_name = repo_name
        self.visibility = visibility
        self.is_fork = is_fork
        self.archived = archived
        self.size_kib = size_kib
        self.authenticated_user = authenticated_user
        if collaborators is None:
            self.collaborators: list[str | dict] = [owner_login] if owner_type == "User" else []
        else:
            self.collaborators = list(collaborators)
        self.teams: list[str | dict] = list(teams)
        self.fail_collaborators = fail_collaborators
        self.fail_teams = fail_teams
        self.base_env = dict(base_env) if base_env is not None else None
        self.calls: list[tuple] = []

    def _require_token(self, token: str) -> None:
        if not isinstance(token, str) or not token.strip():
            raise Refused("authentication_failed")

    def get_authenticated_user(self, token: str) -> str:
        self._require_token(token)
        self.calls.append(("get_authenticated_user",))
        return self.authenticated_user

    def get_repository(self, owner: str, repo: str, token: str) -> dict:
        self._require_token(token)
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        self.calls.append(("get_repository", owner, repo))
        effective_repo = self.repo_name or repo
        return {
            "repo_id": self.repo_id,
            "full_name": f"{self.owner_login}/{effective_repo}",
            "owner_login": self.owner_login,
            "owner_type": self.owner_type,
            "visibility": self.visibility,
            "is_fork": self.is_fork,
            "archived": self.archived,
            "size_kib": self.size_kib,
        }

    def list_collaborators(self, owner: str, repo: str, token: str) -> list[dict[str, str]]:
        self._require_token(token)
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        self.calls.append(("list_collaborators", owner, repo))
        if self.fail_collaborators:
            raise Refused("collaborator_audit_unavailable")
        return _normalize_collaborators(self.collaborators)

    def list_teams(self, owner: str, repo: str, token: str) -> list[dict[str, str]]:
        self._require_token(token)
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        self.calls.append(("list_teams", owner, repo))
        if self.fail_teams or (self.fail_collaborators and self.owner_type == "Organization"):
            raise Refused("collaborator_audit_unavailable")
        return _normalize_teams(self.teams)

    def list_refs(self, owner: str, repo: str, token: str) -> dict[str, str]:
        self._require_token(token)
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        self.calls.append(("list_refs", owner, repo))
        return _read_bare_refs(self.remote_repo, base_env=self.base_env)


class LocalBareGitTransport:
    """Offline Git transport operating ONLY on a real local bare repository via file://.

    Matches adapters.wiki_github_remote.GitHttpsTransport's exact method signatures:
    - ``ls_remote(work_dir, owner, repo, token) -> dict[str, str]``
    - ``push_fast_forward(stage_repo, owner, repo, branch, local_head, token) -> None``
    - ``fetch_to_loose_repo(stage_repo, owner, repo, branch, token, *, max_pack_bytes=...) -> str``

    Uses ``isolated_git_env(..., allow_protocol="file")`` and
    ``unpack_and_normalize_bare(...)`` while production transport remains HTTPS-only.
    """

    def __init__(
        self,
        remote_repo: Path,
        *,
        git_exe: Path | None = None,
        timeout: int = 120,
        fail_push_before_write: bool = False,
        fail_push_after_remote_write: bool = False,
        fail_ls_remote: bool = False,
        fail_ls_remote_after_push: bool = False,
        max_pack_bytes: int | None = None,
        corrupt_pack_on_fetch: bool = False,
    ):
        self.remote_repo = Path(remote_repo).resolve()
        self.remote_url = self.remote_repo.as_uri()
        self.git_exe = git_exe
        self.timeout = timeout
        self.fail_push_before_write = fail_push_before_write
        self.fail_push_after_remote_write = fail_push_after_remote_write
        self.fail_ls_remote = fail_ls_remote
        self.fail_ls_remote_after_push = fail_ls_remote_after_push
        self.max_pack_bytes = max_pack_bytes
        self.corrupt_pack_on_fetch = corrupt_pack_on_fetch
        self._push_attempted = False
        self.calls: list[tuple] = []
        self.pushed_from_repos: list[Path] = []
        self.fetched_pack_counts: list[int] = []

    def ls_remote(self, work_dir: Path, owner: str, repo: str, token: str) -> dict[str, str]:
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        self.calls.append(("ls_remote", owner, repo))
        if self.fail_ls_remote or (self.fail_ls_remote_after_push and self._push_attempted):
            raise Refused("ls_remote_failed")
        work_path = Path(work_dir).resolve()
        exe = self.git_exe or wiki_version_git.find_git(work_path)
        env = wiki_github_remote.isolated_git_env(allow_protocol="file")
        proc = subprocess.run(
            [
                str(exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "credential.helper=",
                "ls-remote",
                "--refs",
                "--",
                self.remote_url,
            ],
            cwd=work_path,
            env=env,
            capture_output=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise Refused("ls_remote_failed")
        refs: dict[str, str] = {}
        for line in proc.stdout.decode("utf-8").splitlines():
            if not line.strip():
                continue
            parts = line.split("\t", 1)
            if len(parts) != 2:
                raise Refused("ls_remote_failed")
            oid, ref_name = parts
            if ref_name == "HEAD" or ref_name.endswith("^{}"):
                continue
            if not OID_RE.fullmatch(oid) or not ref_name.startswith("refs/"):
                raise Refused("ls_remote_failed")
            refs[ref_name] = oid
        return dict(sorted(refs.items()))

    def push_fast_forward(
        self,
        stage_repo: Path,
        owner: str,
        repo: str,
        branch: str,
        local_head: str,
        token: str,
    ) -> None:
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        branch = wiki_github_remote.validate_branch(branch)
        if not isinstance(local_head, str) or not OID_RE.fullmatch(local_head):
            raise Refused("invalid_commit")
        stage_path = Path(stage_repo).resolve()
        self._push_attempted = True
        self.calls.append(("push_fast_forward", owner, repo, branch, local_head))
        self.pushed_from_repos.append(stage_path)
        if self.fail_push_before_write:
            raise Refused("push_failed")
        exe = self.git_exe or wiki_version_git.find_git(stage_path)
        env = wiki_github_remote.isolated_git_env(allow_protocol="file")
        proc = subprocess.run(
            [
                str(exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "credential.helper=",
                "-c",
                "transfer.fsckObjects=true",
                "push",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                self.remote_url,
                f"{local_head}:refs/heads/{branch}",
            ],
            cwd=stage_path,
            env=env,
            capture_output=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0 or self.fail_push_after_remote_write:
            raise Refused("push_failed")

    def fetch_to_loose_repo(
        self,
        stage_repo: Path,
        owner: str,
        repo: str,
        branch: str,
        token: str,
        *,
        max_pack_bytes: int = wiki_github_remote.MAX_PACK_BYTES,
    ) -> str:
        owner, repo = wiki_github_remote.validate_target(f"{owner}/{repo}")
        branch = wiki_github_remote.validate_branch(branch)
        effective_cap = self.max_pack_bytes if self.max_pack_bytes is not None else max_pack_bytes
        if type(effective_cap) is not int or effective_cap <= 0:
            raise Refused("invalid_pack")
        stage_path = Path(stage_repo).resolve()
        stage_path.mkdir(parents=True, exist_ok=True)
        self.calls.append(("fetch_to_loose_repo", owner, repo, branch))
        exe = self.git_exe or wiki_version_git.find_git(stage_path)
        local_env = wiki_github_remote.isolated_git_env(allow_protocol="")
        init_proc = subprocess.run(
            [
                str(exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "init",
                "--quiet",
                "--bare",
                "--template=",
                "--initial-branch=wiki",
                ".",
            ],
            cwd=stage_path,
            env=local_env,
            capture_output=True,
            timeout=self.timeout,
        )
        if init_proc.returncode != 0:
            raise Refused("fetch_failed")

        fetch_env = wiki_github_remote.isolated_git_env(allow_protocol="file")
        fetch_proc = subprocess.run(
            [
                str(exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "credential.helper=",
                "-c",
                "transfer.fsckObjects=true",
                "-c",
                "fetch.fsckObjects=true",
                "-c",
                "submodule.recurse=false",
                # Force packfile creation so unpack_and_normalize_bare always unpacks real packs.
                "-c",
                "transfer.unpackLimit=1",
                "-c",
                "fetch.unpackLimit=1",
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                self.remote_url,
                f"refs/heads/{branch}:refs/heads/wiki",
            ],
            cwd=stage_path,
            env=fetch_env,
            capture_output=True,
            timeout=self.timeout,
        )
        if fetch_proc.returncode != 0:
            raise Refused("fetch_failed")

        pack_dir = stage_path / "objects" / "pack"
        packs = sorted(pack_dir.glob("*.pack")) if pack_dir.is_dir() else []
        self.fetched_pack_counts.append(len(packs))
        if self.corrupt_pack_on_fetch:
            if not packs:
                raise AssertionError("expected fetched packfile to corrupt")
            os.chmod(packs[0], stat.S_IWRITE | stat.S_IREAD)
            packs[0].write_bytes(b"PACK\x00\x00\x00\x02\x00\x00\x00\x01corrupted-pack-payload")

        return wiki_github_remote.unpack_and_normalize_bare(
            stage_path,
            git_exe=exe,
            env=local_env,
            max_pack_bytes=effective_cap,
        )


class GitHubWikiIntegration(unittest.TestCase):
    def setUp(self):
        outside = os.environ.get("EXOCORTEX_EVAL_OUTSIDE")
        if not outside and os.name == "nt":
            outside = Path(os.environ["LOCALAPPDATA"]) / "Temp"
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=outside))).resolve()
        self.source = self.folder / "合成 资料"
        self.daily = self.folder / "daily"
        self.daily_gbrain = self.folder / ".gbrain"
        self.p1_repo = self.folder / "历史.git"
        self.remote_repo = self.folder / "远端.git"
        self.dest = self.folder / "恢复"
        self.pages = self.folder / "pages.txt"
        self.images = self.folder / "images.txt"
        for directory in (self.source, self.daily, self.daily_gbrain, self.dest):
            directory.mkdir()
        (self.daily / "marker").write_bytes(b"untouched")
        (self.daily_gbrain / "sentinel").write_bytes(b"daily-gbrain-untouched")
        self.env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR"}
        }
        self.env.update(
            HOME=str(self.folder),
            USERPROFILE=str(self.folder),
            TEMP=str(self.folder),
            TMP=str(self.folder),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_OPTIONAL_LOCKS="0",
            EXOCORTEX_STATE_DIR=str(self.daily),
            EXOCORTEX_MEMORY_DIR=str(self.daily),
            EXO_GITHUB_PERSONAL_TOKEN=TEST_PERSONAL_TOKEN,
        )
        self.git_exe = wiki_version_git.find_git(self.folder)
        _init_bare_remote(self.remote_repo, git_exe=self.git_exe, base_env=self.env)

    def _p1_save(
        self,
        *,
        source: str = "sample",
        wiki_root: Path | None = None,
        repo: Path | None = None,
        pages: Path | None = None,
        images: Path | None = None,
        remove: Path | None = None,
    ) -> dict:
        args = [
            "save",
            "--source",
            source,
            "--wiki-root",
            str(wiki_root or self.source),
            "--repo",
            str(repo or self.p1_repo),
            "--allowlist",
            str(pages or self.pages),
        ]
        if images is not None:
            args.extend(["--images", str(images)])
        if remove is not None:
            args.extend(["--remove", str(remove)])
        with patch.dict(os.environ, self.env, clear=True):
            preview = wiki_versions.run(args)
            approve = [*args, "--approve", preview["digest"]]
            if preview["warnings"]:
                approve.append("--accept-warnings")
            return wiki_versions.run(approve)

    def _push_args(
        self,
        *,
        source: str = "sample",
        repo: Path | None = None,
        classification: str = "personal",
        target: str = "tester/wiki-backup",
        branch: str = "wiki",
        policy: Path | None = None,
        approve: str | None = None,
        accept_warnings: bool = False,
    ) -> list[str]:
        args = [
            "push",
            "--source",
            source,
            "--repo",
            str(repo or self.p1_repo),
            "--classification",
            classification,
            "--target",
            target,
            "--branch",
            branch,
        ]
        if policy is not None:
            args.extend(["--policy", str(policy)])
        if approve is not None:
            args.extend(["--approve", approve])
        if accept_warnings:
            args.append("--accept-warnings")
        return args

    def _restore_args(
        self,
        commit: str,
        *,
        source: str = "sample",
        classification: str = "personal",
        target: str = "tester/wiki-backup",
        branch: str = "wiki",
        dest: Path | None = None,
        policy: Path | None = None,
        allowlist_out: Path | None = None,
        approve: str | None = None,
    ) -> list[str]:
        args = [
            "restore",
            "--source",
            source,
            "--classification",
            classification,
            "--target",
            target,
            "--branch",
            branch,
            "--commit",
            commit,
            "--dest",
            str(dest or self.dest),
        ]
        if policy is not None:
            args.extend(["--policy", str(policy)])
        if allowlist_out is not None:
            args.extend(["--allowlist-out", str(allowlist_out)])
        if approve is not None:
            args.extend(["--approve", approve])
        return args

    def _assert_zero_leak(self, text: str, extra_secrets: tuple[str, ...] = ()) -> None:
        forbidden = (
            TEST_PERSONAL_TOKEN,
            TEST_COMPANY_TOKEN,
            POISON_TOKEN,
            POISON_COMPANY_TOKEN,
            FAKE_FINE_GRAINED_PAT,
            FAKE_OAUTH_TOKEN,
            "PRIVATE_MARKER",
            "example.invalid",
            *extra_secrets,
        )
        for secret in forbidden:
            self.assertNotIn(secret, text, f"leaked forbidden secret/marker: {secret!r}")

    def _call_github(
        self,
        argv: list[str],
        *,
        metadata_client: FakeMetadataClient,
        transport: LocalBareGitTransport,
        environ: dict[str, str] | None = None,
        fails: bool = False,
        expected_error: str | set[str] | None = None,
        extra_secrets: tuple[str, ...] = (),
    ) -> dict:
        github_mod = _github_module()
        effective_env = dict(self.env if environ is None else environ)
        with patch.dict(os.environ, effective_env, clear=True):
            try:
                result = github_mod.run(
                    list(map(str, argv)),
                    metadata_client=metadata_client,
                    transport=transport,
                    environ=effective_env,
                )
            except Refused as exc:
                self._assert_zero_leak(repr(exc), extra_secrets)
                result = dict(ok=False, **exc.report)
        serialized = json.dumps(result, ensure_ascii=False)
        self._assert_zero_leak(serialized, extra_secrets)
        self.assertIs(result.get("ok"), not fails, result)
        if expected_error is not None:
            if isinstance(expected_error, set):
                self.assertIn(result.get("error"), expected_error, result)
            else:
                self.assertEqual(result.get("error"), expected_error, result)
        return result

    def _run_guarded_cli(
        self,
        argv: list[str],
        *,
        env: dict[str, str],
        fails: bool = False,
        expected_error: str | None = None,
        extra_secrets: tuple[str, ...] = (),
    ) -> dict:
        proc = subprocess.run(
            [sys.executable, "-IB", "-X", "utf8", "-c", GUARD, str(CLI), *map(str, argv)],
            env=env,
            cwd=self.folder,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, int(fails), proc.stderr[-500:] or proc.stdout[:300])
        self.assertEqual(proc.stderr, b"")
        stdout_text = proc.stdout.decode("utf-8")
        self._assert_zero_leak(stdout_text, extra_secrets)
        data = json.loads(stdout_text)
        self.assertIs(data.get("ok"), not fails, data)
        if expected_error is not None:
            self.assertEqual(data.get("error"), expected_error, data)
        return data

    def _run_guarded_inproc(
        self,
        argv: list[str],
        *,
        remote_repo: Path,
        env: dict[str, str],
        client_kwargs: dict | None = None,
        transport_kwargs: dict | None = None,
        fails: bool = False,
        expected_error: str | None = None,
        extra_secrets: tuple[str, ...] = (),
    ) -> dict:
        payload = {
            "argv": list(map(str, argv)),
            "remote_repo": str(remote_repo),
            "client_kwargs": client_kwargs or {},
            "transport_kwargs": transport_kwargs or {},
        }
        proc = subprocess.run(
            [sys.executable, "-IB", "-X", "utf8", "-c", GUARD_INPROC_RUNNER, str(ROOT)],
            input=json.dumps(payload).encode("utf-8"),
            env=env,
            cwd=self.folder,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, int(fails), proc.stderr[-500:] or proc.stdout[:300])
        self.assertEqual(proc.stderr, b"")
        stdout_text = proc.stdout.decode("utf-8")
        self._assert_zero_leak(stdout_text, extra_secrets)
        data = json.loads(stdout_text)
        self.assertIs(data.get("ok"), not fails, data)
        if expected_error is not None:
            self.assertEqual(data.get("error"), expected_error, data)
        return data

    def _write_file(self, root: Path, relpath: str, raw: bytes) -> Path:
        target = root / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        return target

    def _set_remote_ref(self, remote_repo: Path, ref: str, oid: str) -> None:
        subprocess.run(
            [
                str(self.git_exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "--git-dir",
                str(remote_repo),
                "update-ref",
                ref,
                oid,
            ],
            cwd=self.folder,
            env=_clean_git_env(self.env),
            capture_output=True,
            timeout=60,
            check=True,
        )

    def test_initial_push_incremental_push_unchanged_and_p1_repo_untouched(self):
        """G1, G3, G5: initial push, incremental fast-forward push, unchanged repeat, P1 untouched."""
        page = "目录/首页 一.md"
        image = "attachments/图 1.png"
        v1_md = (
            "\ufeff# 首页一\r\n"
            "正文 PRIVATE_MARKER\r\n"
            "![图](../attachments/图%201.png)\r\n"
            "[外链](https://example.invalid/x)\r\n"
        ).encode("utf-8")
        v1_png = PNG + b"PRIVATE_MARKER-png-v1"
        self._write_file(self.source, page, v1_md)
        self._write_file(self.source, image, v1_png)
        self.pages.write_text(page + "\n", encoding="utf-8")
        self.images.write_text(image + "\n", encoding="utf-8")

        v1_saved = self._p1_save(images=self.images)
        v1 = v1_saved["commit"]
        self.assertRegex(v1, OID_RE)
        p1_v1_inventory = inventory(self.p1_repo)
        daily_before = inventory(self.daily)
        gbrain_before = inventory(self.daily_gbrain)

        client = FakeMetadataClient(self.remote_repo, base_env=self.env)
        transport = LocalBareGitTransport(self.remote_repo)

        # 1. Preview initial push (read-only; must not touch remote or P1 repo).
        preview1 = self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(preview1["action"], "push")
        self.assertEqual(preview1["status"], "preview")
        self.assertEqual(preview1["source"], "sample")
        self.assertEqual(preview1["repo"], str(self.p1_repo))
        self.assertEqual(preview1["classification"], "personal")
        self.assertEqual(preview1["target"], "tester/wiki-backup")
        self.assertEqual(preview1["branch"], "wiki")
        self.assertEqual(preview1["local_head"], v1)
        self.assertIsNone(preview1["remote_head"])
        self.assertEqual(preview1["commits_to_push"], [v1])
        self.assertEqual(
            preview1["changes"],
            {"added": sorted([page, image]), "changed": [], "unchanged": [], "removed": []},
        )
        self.assertEqual(preview1["count"], 2)
        self.assertEqual(len(preview1["files"]), 2)
        self.assertTrue(preview1["warnings"])
        self.assertRegex(preview1["digest"], SHA256_RE)
        self.assertEqual(_read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env), {})
        self.assertEqual(inventory(self.p1_repo), p1_v1_inventory)

        # Warning-gate checks on push.
        self._call_github(
            self._push_args(accept_warnings=True),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="approval_required",
        )
        self._call_github(
            self._push_args(approve=preview1["digest"]),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="accept_warnings_required",
        )
        self.assertEqual(_read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env), {})

        # 2. Approve initial push with --accept-warnings.
        pushed1 = self._call_github(
            self._push_args(approve=preview1["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(pushed1["action"], "push")
        self.assertEqual(pushed1["status"], "pushed")
        self.assertEqual(pushed1["commit"], v1)
        self.assertEqual(pushed1["pushed_commits"], 1)
        self.assertEqual(
            _read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": v1},
        )
        # Original P1 bare repo must never be pushed directly, never gain [remote] or packfiles.
        self.assertNotIn(self.p1_repo.resolve(), transport.pushed_from_repos)
        self.assertEqual(wiki_version_git.head(self.p1_repo), v1)
        self.assertEqual(inventory(self.p1_repo), p1_v1_inventory)
        self.assertEqual(list((self.p1_repo / "objects" / "pack").iterdir()), [])
        self.assertNotIn(b"[remote", (self.p1_repo / "config").read_bytes())

        # 3. Save v2 (add a new page) and push incrementally (strict fast-forward).
        page2 = "目录/第二页.md"
        self._write_file(self.source, page2, b"# v2 page\r\n")
        self.pages.write_text(f"{page}\n{page2}\n", encoding="utf-8")
        v2 = self._p1_save(images=self.images)["commit"]
        self.assertNotEqual(v2, v1)
        p1_v2_inventory = inventory(self.p1_repo)

        preview2 = self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(preview2["status"], "preview")
        self.assertEqual(preview2["local_head"], v2)
        self.assertEqual(preview2["remote_head"], v1)
        self.assertEqual(preview2["commits_to_push"], [v2])
        self.assertEqual(preview2["changes"]["added"], [page2])
        self.assertEqual(preview2["changes"]["changed"], [])
        self.assertEqual(preview2["changes"]["removed"], [])
        self.assertEqual(sorted(preview2["changes"]["unchanged"]), sorted([page, image]))
        self.assertEqual(preview2["count"], 3)

        pushed2 = self._call_github(
            self._push_args(approve=preview2["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(pushed2["status"], "pushed")
        self.assertEqual(pushed2["commit"], v2)
        self.assertEqual(pushed2["pushed_commits"], 1)
        self.assertEqual(
            _read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": v2},
        )
        self.assertEqual(wiki_version_git.head(self.p1_repo), v2)
        self.assertEqual(inventory(self.p1_repo), p1_v2_inventory)

        # 4. Repeat push for already-synced commit -> unchanged (0 pushed commits, no extra git push).
        push_count_before = sum(1 for call in transport.calls if call[0] == "push_fast_forward")
        preview_same = self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(preview_same["status"], "preview")
        self.assertEqual(preview_same["local_head"], v2)
        self.assertEqual(preview_same["remote_head"], v2)
        self.assertEqual(preview_same["commits_to_push"], [])

        unchanged = self._call_github(
            self._push_args(approve=preview_same["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(unchanged["status"], "unchanged")
        self.assertEqual(unchanged["commit"], v2)
        self.assertEqual(unchanged["pushed_commits"], 0)
        self.assertEqual(
            sum(1 for call in transport.calls if call[0] == "push_fast_forward"),
            push_count_before,
        )
        self.assertEqual(inventory(self.daily), daily_before)
        self.assertEqual(inventory(self.daily_gbrain), gbrain_before)

    def test_remote_not_clean_diverged_metadata_changed_and_verify_remote(self):
        """G1, G3: remote_not_clean, remote_diverged, preview_changed, and verify_remote."""
        self._write_file(self.source, "home.md", b"# Home v1\r\n")
        self.pages.write_text("home.md\n", encoding="utf-8")
        v1 = self._p1_save()["commit"]
        p1_v1_inventory = inventory(self.p1_repo)

        # 1. Non-empty remote with unrelated branch / extra tag -> remote_not_clean.
        for label, extra_ref in (("unrelated_branch", "refs/heads/main"), ("extra_tag", "refs/tags/v0")):
            with self.subTest(dirty_case=label):
                dirty_remote = self.folder / f"dirty-{label}.git"
                _init_bare_remote(dirty_remote, git_exe=self.git_exe, base_env=self.env)
                unrelated = _write_commit_to_bare(
                    dirty_remote,
                    filename="README.md",
                    content=b"# Unrelated\n",
                    ref=extra_ref,
                    git_exe=self.git_exe,
                    base_env=self.env,
                )
                dirty_client = FakeMetadataClient(dirty_remote, base_env=self.env)
                dirty_transport = LocalBareGitTransport(dirty_remote)
                self._call_github(
                    self._push_args(),
                    metadata_client=dirty_client,
                    transport=dirty_transport,
                    fails=True,
                    expected_error="remote_not_clean",
                )
                self.assertEqual(
                    _read_bare_refs(dirty_remote, git_exe=self.git_exe, base_env=self.env),
                    {extra_ref: unrelated},
                )
                self.assertEqual(inventory(self.p1_repo), p1_v1_inventory)

        # Clean initial push of v1 to self.remote_repo.
        client = FakeMetadataClient(self.remote_repo, base_env=self.env)
        transport = LocalBareGitTransport(self.remote_repo)
        p1 = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        # Verify remove_accept_warnings when there are zero warnings.
        self._call_github(
            self._push_args(approve=p1["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="remove_accept_warnings",
        )
        pushed1 = self._call_github(
            self._push_args(approve=p1["digest"]),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(pushed1["status"], "pushed")

        # Save local v2 so local is v1 -> v2 while remote is at v1.
        self._write_file(self.source, "home.md", b"# Home v2\r\n")
        v2 = self._p1_save()["commit"]
        p1_v2_inventory = inventory(self.p1_repo)

        # 2. Remote concurrently diverged -> remote_diverged (no force push, remote & local unchanged).
        diverged_oid = _write_commit_to_bare(
            self.remote_repo,
            filename="conflict.md",
            content=b"# Remote diverged\n",
            ref="refs/heads/wiki",
            parent=v1,
            git_exe=self.git_exe,
            base_env=self.env,
        )
        self.assertNotEqual(diverged_oid, v2)
        self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="remote_diverged",
        )
        self.assertEqual(
            _read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": diverged_oid},
        )
        self.assertEqual(inventory(self.p1_repo), p1_v2_inventory)

        # Also verify TOCTOU divergence between preview and approve.
        self._set_remote_ref(self.remote_repo, "refs/heads/wiki", v1)
        preview2 = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        self._set_remote_ref(self.remote_repo, "refs/heads/wiki", diverged_oid)
        self._call_github(
            self._push_args(approve=preview2["digest"]),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error={"remote_diverged", "preview_changed"},
        )
        self.assertEqual(
            _read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": diverged_oid},
        )

        # Reset remote back to v1 for metadata mutation & policy checks.
        self._set_remote_ref(self.remote_repo, "refs/heads/wiki", v1)

        # 3. Remote metadata changed between preview and approve -> strictly preview_changed.
        #    3a. repo_id mutation on personal repo.
        fresh_preview = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        client.repo_id = 200002
        self._call_github(
            self._push_args(approve=fresh_preview["digest"]),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="preview_changed",
        )
        client.repo_id = 100001
        self.assertEqual(
            _read_bare_refs(self.remote_repo, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": v1},
        )

        #    3b. visibility ("private" -> "internal") and collaborators mutation under valid company policy -> preview_changed.
        company_policy = self.folder / "company-policy.json"
        company_policy.write_text(
            json.dumps(
                {
                    "classification": "company",
                    "host": "github.com",
                    "owner": "acme-org",
                    "repo": "wiki-backup",
                    "branch": "wiki",
                    "visibility": ["private", "internal"],
                    "approval_ref": "SEC-2026-001",
                    "expected_user": "corp-tester",
                    "allowed_collaborators": ["corp-tester", "corp-reviewer"],
                    "allowed_teams": ["wiki-maintainers"],
                }
            ),
            encoding="utf-8",
        )
        company_env = dict(self.env, EXO_GITHUB_COMPANY_TOKEN=TEST_COMPANY_TOKEN)
        company_client = FakeMetadataClient(
            self.remote_repo,
            repo_id=300001,
            owner_login="acme-org",
            owner_type="Organization",
            visibility="private",
            authenticated_user="corp-tester",
            collaborators=["corp-tester"],
            teams=["wiki-maintainers"],
            base_env=self.env,
        )
        company_args = self._push_args(
            classification="company",
            target="acme-org/wiki-backup",
            policy=company_policy,
        )
        co_preview = self._call_github(
            company_args,
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
        )
        company_client.visibility = "internal"
        self._call_github(
            self._push_args(
                classification="company",
                target="acme-org/wiki-backup",
                policy=company_policy,
                approve=co_preview["digest"],
            ),
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="preview_changed",
        )
        company_client.visibility = "private"

        company_client.collaborators = ["corp-tester", "corp-reviewer"]
        self._call_github(
            self._push_args(
                classification="company",
                target="acme-org/wiki-backup",
                policy=company_policy,
                approve=co_preview["digest"],
            ),
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="preview_changed",
        )
        company_client.collaborators = ["corp-tester"]

        #    3c. Classification/visibility/collaborator/team/account hard blocks.
        self._call_github(
            self._push_args(classification="company", target="acme-org/wiki-backup"),
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="company_export_not_authorized",
        )
        company_client.owner_type = "User"
        self._call_github(
            company_args,
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="personal_owner_forbidden_for_company",
        )
        company_client.owner_type = "Organization"

        company_client.visibility = "public"
        self._call_github(
            company_args,
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="visibility_forbidden",
        )
        company_client.visibility = "private"

        company_client.collaborators = ["corp-tester", "unauthorized-guest"]
        self._call_github(
            company_args,
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="unexpected_collaborator",
        )
        company_client.collaborators = ["corp-tester"]

        company_client.teams = ["wiki-maintainers", "all-employees"]
        self._call_github(
            company_args,
            metadata_client=company_client,
            transport=transport,
            environ=company_env,
            fails=True,
            expected_error="unexpected_team",
        )
        company_client.teams = ["wiki-maintainers"]

        client.fail_collaborators = True
        self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="collaborator_audit_unavailable",
        )
        client.fail_collaborators = False

        client.authenticated_user = "other-user"
        self._call_github(
            self._push_args(),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="account_mismatch",
        )
        client.authenticated_user = "tester"

        # 4. Mid-push failure with uncertain ls_remote -> verify_remote (never reports pushed).
        verify_preview = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        fault_transport = LocalBareGitTransport(
            self.remote_repo,
            fail_push_after_remote_write=True,
            fail_ls_remote_after_push=True,
        )
        fault_reply = self._call_github(
            self._push_args(approve=verify_preview["digest"]),
            metadata_client=client,
            transport=fault_transport,
            fails=True,
            expected_error="verify_remote",
        )
        self.assertNotEqual(fault_reply.get("status"), "pushed")
        self.assertEqual(inventory(self.p1_repo), p1_v2_inventory)

    def test_history_token_scan_removed_in_history_and_delete_propagation_blocked(self):
        """G2: historical token scan, removed_files_in_history, and delete_propagation_blocked."""
        # 1. Earlier commit contains github_pat_ or gho_ token while latest commit is clean -> history_blocked.
        for label, token_sample in (("fine_grained_pat", FAKE_FINE_GRAINED_PAT), ("oauth_token", FAKE_OAUTH_TOKEN)):
            with self.subTest(token_kind=label):
                src = self.folder / f"src-{label}"
                src.mkdir()
                p1_repo = self.folder / f"hist-{label}.git"
                rem_repo = self.folder / f"rem-{label}.git"
                _init_bare_remote(rem_repo, git_exe=self.git_exe, base_env=self.env)
                pages = self.folder / f"pages-{label}.txt"
                pages.write_text("notes.md\n", encoding="utf-8")

                # v1 contains a GitHub token not blocked by P1's ghp_-only regex.
                self._write_file(
                    src,
                    "notes.md",
                    f"# Notes\r\nPRIVATE_MARKER\r\n{token_sample}\r\n".encode("utf-8"),
                )
                v1 = self._p1_save(wiki_root=src, repo=p1_repo, pages=pages)["commit"]
                # v2 removes the token completely so HEAD is clean, proving full-history scan.
                self._write_file(src, "notes.md", b"# Notes\r\nCleaned page.\r\n")
                v2 = self._p1_save(wiki_root=src, repo=p1_repo, pages=pages)["commit"]
                self.assertNotEqual(v1, v2)

                client = FakeMetadataClient(rem_repo, base_env=self.env)
                transport = LocalBareGitTransport(rem_repo)
                blocked = self._call_github(
                    self._push_args(repo=p1_repo),
                    metadata_client=client,
                    transport=transport,
                    fails=True,
                    expected_error="history_blocked",
                    extra_secrets=(token_sample,),
                )
                self.assertNotIn(token_sample, json.dumps(blocked, ensure_ascii=False))
                self.assertEqual(_read_bare_refs(rem_repo, git_exe=self.git_exe, base_env=self.env), {})

        # 2. Local v1 -> v2 removes a file via P1 --remove:
        #    2a) Initial push to empty remote -> removed_files_in_history.
        src_init = self.folder / "src-rm-init"
        src_init.mkdir()
        repo_init = self.folder / "hist-rm-init.git"
        rem_init = self.folder / "rem-rm-init.git"
        _init_bare_remote(rem_init, git_exe=self.git_exe, base_env=self.env)
        pages_init = self.folder / "pages-rm-init.txt"
        remove_init = self.folder / "remove-rm-init.txt"

        self._write_file(src_init, "keep.md", b"# Keep\r\n")
        self._write_file(src_init, "old.md", b"# Retracted PRIVATE_MARKER\r\n")
        pages_init.write_text("keep.md\nold.md\n", encoding="utf-8")
        self._p1_save(wiki_root=src_init, repo=repo_init, pages=pages_init)

        pages_init.write_text("keep.md\n", encoding="utf-8")
        remove_init.write_text("old.md\n", encoding="utf-8")
        self._p1_save(wiki_root=src_init, repo=repo_init, pages=pages_init, remove=remove_init)

        self._call_github(
            self._push_args(repo=repo_init),
            metadata_client=FakeMetadataClient(rem_init, base_env=self.env),
            transport=LocalBareGitTransport(rem_init),
            fails=True,
            expected_error="removed_files_in_history",
        )
        self.assertEqual(_read_bare_refs(rem_init, git_exe=self.git_exe, base_env=self.env), {})

        #    2b) Incremental push after v1 is already on remote -> delete_propagation_blocked.
        src_inc = self.folder / "src-rm-inc"
        src_inc.mkdir()
        repo_inc = self.folder / "hist-rm-inc.git"
        rem_inc = self.folder / "rem-rm-inc.git"
        _init_bare_remote(rem_inc, git_exe=self.git_exe, base_env=self.env)
        pages_inc = self.folder / "pages-rm-inc.txt"
        remove_inc = self.folder / "remove-rm-inc.txt"

        self._write_file(src_inc, "keep.md", b"# Keep\r\n")
        self._write_file(src_inc, "old.md", b"# Present in v1\r\n")
        pages_inc.write_text("keep.md\nold.md\n", encoding="utf-8")
        v1_inc = self._p1_save(wiki_root=src_inc, repo=repo_inc, pages=pages_inc)["commit"]

        inc_client = FakeMetadataClient(rem_inc, base_env=self.env)
        inc_transport = LocalBareGitTransport(rem_inc)
        inc_prev = self._call_github(
            self._push_args(repo=repo_inc),
            metadata_client=inc_client,
            transport=inc_transport,
        )
        inc_pushed = self._call_github(
            self._push_args(repo=repo_inc, approve=inc_prev["digest"]),
            metadata_client=inc_client,
            transport=inc_transport,
        )
        self.assertEqual(inc_pushed["status"], "pushed")
        self.assertEqual(
            _read_bare_refs(rem_inc, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": v1_inc},
        )

        pages_inc.write_text("keep.md\n", encoding="utf-8")
        remove_inc.write_text("old.md\n", encoding="utf-8")
        self._p1_save(wiki_root=src_inc, repo=repo_inc, pages=pages_inc, remove=remove_inc)

        self._call_github(
            self._push_args(repo=repo_inc),
            metadata_client=inc_client,
            transport=inc_transport,
            fails=True,
            expected_error="delete_propagation_blocked",
        )
        self.assertEqual(
            _read_bare_refs(rem_inc, git_exe=self.git_exe, base_env=self.env),
            {"refs/heads/wiki": v1_inc},
        )

    def test_poisoned_git_env_hooks_filters_and_zero_leak(self):
        """G5: poisoned Git config/hooks/filters/env isolated under GUARD audit hook with zero leak."""
        raw_page = b"\xef\xbb\xbf# PRIVATE_MARKER\r\nBody line with CRLF.\r\n"
        self._write_file(self.source, "page.md", raw_page)
        self.pages.write_text("page.md\n", encoding="utf-8")
        v1 = self._p1_save()["commit"]

        hooks_dir = self.folder / "poison-hooks"
        hooks_dir.mkdir()
        for hook_name in ("pre-push", "reference-transaction", "post-receive", "pre-receive"):
            hook = hooks_dir / hook_name
            hook.write_bytes(b"#!/bin/sh\necho HOOK_TRIGGERED >&2\nexit 1\n")
            hook.chmod(0o700)

        attrs = self.folder / "poison-attributes"
        attrs.write_bytes(b"*.md text filter=unexpected\n")
        global_conf = self.folder / "poison-global.conf"
        global_conf.write_text(
            f'[core]\n\tautocrlf = true\n\tattributesfile = "{attrs.as_posix()}"\n'
            '[filter "unexpected"]\n\tclean = exit 1\n\tsmudge = exit 1\n\trequired = true\n'
            "[credential]\n\thelper = !exit 1\n",
            encoding="utf-8",
        )

        poison_env = dict(self.env)
        poison_env.update(
            GIT_CONFIG_GLOBAL=str(global_conf),
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="core.hooksPath",
            GIT_CONFIG_VALUE_0=str(hooks_dir),
            GIT_OBJECT_DIRECTORY=str(self.daily),
            GIT_TRACE=str(self.daily / "trace.log"),
            GIT_AUTHOR_NAME="PRIVATE_MARKER",
            GIT_AUTHOR_EMAIL="fake@example.invalid",
            GIT_COMMITTER_NAME="PRIVATE_MARKER",
            GIT_COMMITTER_EMAIL="fake@example.invalid",
            EXO_GITHUB_PERSONAL_TOKEN=POISON_TOKEN,
            GITHUB_TOKEN="ghp_GLOBAL_FALLBACK_MUST_NOT_LEAK_123456",
            GH_TOKEN="ghp_GH_FALLBACK_MUST_NOT_LEAK_1234567890",
        )
        extra_secrets = (
            "HOOK_TRIGGERED",
            "ghp_GLOBAL_FALLBACK_MUST_NOT_LEAK_123456",
            "ghp_GH_FALLBACK_MUST_NOT_LEAK_1234567890",
        )
        daily_before = inventory(self.daily)
        p1_before = inventory(self.p1_repo)

        # 1. Audited subprocess (GUARD active): push preview -> approve under poisoned Git env.
        preview = self._run_guarded_inproc(
            self._push_args(),
            remote_repo=self.remote_repo,
            env=poison_env,
            extra_secrets=extra_secrets,
        )
        self.assertEqual(preview["status"], "preview")
        pushed = self._run_guarded_inproc(
            self._push_args(approve=preview["digest"]),
            remote_repo=self.remote_repo,
            env=poison_env,
            extra_secrets=extra_secrets,
        )
        self.assertEqual(pushed["status"], "pushed")
        self.assertEqual(pushed["commit"], v1)

        # 2. Audited subprocess (GUARD active): restore preview -> approve under poisoned Git env.
        allowlist_out = self.folder / "guarded-pages.txt"
        restore_preview = self._run_guarded_inproc(
            self._restore_args(v1, allowlist_out=allowlist_out),
            remote_repo=self.remote_repo,
            env=poison_env,
            extra_secrets=extra_secrets,
        )
        self.assertEqual(restore_preview["status"], "preview")
        restored = self._run_guarded_inproc(
            self._restore_args(v1, allowlist_out=allowlist_out, approve=restore_preview["digest"]),
            remote_repo=self.remote_repo,
            env=poison_env,
            extra_secrets=extra_secrets,
        )
        self.assertEqual(restored["status"], "restored")
        self.assertEqual((self.dest / v1 / "page.md").read_bytes(), raw_page)
        self.assertEqual(allowlist_out.read_bytes(), b"page.md\n")
        self.assertEqual(inventory(self.daily), daily_before)
        self.assertEqual(inventory(self.p1_repo), p1_before)

        # 3. Direct real CLI subprocess invocations with GUARD audit hook active:
        #    verifies zero socket/http/urllib/non-git calls, empty stderr, and zero token leak.
        direct_company_env = dict(poison_env, EXO_GITHUB_COMPANY_TOKEN=POISON_COMPANY_TOKEN)
        self._run_guarded_cli(
            self._push_args(classification="company", target="acme-org/wiki-backup"),
            env=direct_company_env,
            fails=True,
            expected_error="company_export_not_authorized",
            extra_secrets=extra_secrets,
        )
        self._run_guarded_cli(
            self._push_args(accept_warnings=True),
            env=poison_env,
            fails=True,
            expected_error="approval_required",
            extra_secrets=extra_secrets,
        )
        shared_token_env = dict(poison_env, EXO_GITHUB_COMPANY_TOKEN=POISON_TOKEN)
        self._run_guarded_cli(
            self._push_args(),
            env=shared_token_env,
            fails=True,
            expected_error="shared_classification_token",
            extra_secrets=extra_secrets,
        )

    def test_packed_remote_restore_v1_after_source_and_p1_deleted_with_allowlist_out(self):
        """G4: packed remote restore of v1 after deleting source & P1 repo, plus all rejections."""
        page_cn = "目录/首页 一.md"
        page_ascii = "docs/intro.md"
        image_v1 = "attachments/图 1.png"
        v1_cn_bytes = (
            "\ufeff# 首页 一\r\n"
            "首版正文 PRIVATE_MARKER\r\n"
            "![图](../attachments/图%201.png)\r\n"
            "[外链](https://example.invalid/v1)\r\n"
        ).encode("utf-8")
        v1_ascii_bytes = b"\xef\xbb\xbf# Intro\r\nSecond markdown file in v1.\r\n"
        v1_img_bytes = PNG + b"v1-binary-payload-PRIVATE_MARKER"

        self._write_file(self.source, page_cn, v1_cn_bytes)
        self._write_file(self.source, page_ascii, v1_ascii_bytes)
        self._write_file(self.source, image_v1, v1_img_bytes)
        self.pages.write_text(f"{page_cn}\n{page_ascii}\n", encoding="utf-8")
        self.images.write_text(f"{image_v1}\n", encoding="utf-8")
        v1_expected = inventory(self.source)

        v1 = self._p1_save(images=self.images)["commit"]
        client = FakeMetadataClient(self.remote_repo, base_env=self.env)
        transport = LocalBareGitTransport(self.remote_repo)

        p1 = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        self._call_github(
            self._push_args(approve=p1["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
        )

        # Save & push v2 with extra files that must NOT appear when restoring v1.
        page_v2 = "新增/第二页.md"
        image_v2 = "attachments/图 2.png"
        self._write_file(
            self.source,
            page_v2,
            "# V2 only\r\n![图2](../attachments/图%202.png)\r\n".encode("utf-8"),
        )
        self._write_file(self.source, image_v2, PNG + b"v2-only-img")
        self.pages.write_text(f"{page_cn}\n{page_ascii}\n{page_v2}\n", encoding="utf-8")
        self.images.write_text(f"{image_v1}\n{image_v2}\n", encoding="utf-8")
        v2 = self._p1_save(images=self.images)["commit"]
        self.assertNotEqual(v2, v1)

        p2 = self._call_github(self._push_args(), metadata_client=client, transport=transport)
        self._call_github(
            self._push_args(approve=p2["digest"], accept_warnings=True),
            metadata_client=client,
            transport=transport,
        )

        # Create a real dangling (unreachable) commit inside remote_repo, then repack -ad.
        dangling_oid = _write_commit_to_bare(
            self.remote_repo,
            filename="dangling.md",
            content=b"# Dangling commit\n",
            ref=None,
            git_exe=self.git_exe,
            base_env=self.env,
        )
        self.assertNotIn(dangling_oid, {v1, v2})
        subprocess.run(
            [
                str(self.git_exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "--git-dir",
                str(self.remote_repo),
                "repack",
                "-ad",
            ],
            cwd=self.folder,
            env=_clean_git_env(self.env),
            capture_output=True,
            timeout=60,
            check=True,
        )
        self.assertTrue(list((self.remote_repo / "objects" / "pack").glob("*.pack")))

        # Verify original_directory rejection while original source directory still exists (inode + path).
        inside_source_dest = self.source / "empty-subdest"
        inside_source_dest.mkdir()
        self._call_github(
            self._restore_args(v1, dest=inside_source_dest),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="original_directory",
        )
        self.assertEqual(list(inside_source_dest.iterdir()), [])

        # DELETE both original wiki source directory AND local P1 bare repo!
        shutil.rmtree(self.source)
        shutil.rmtree(self.p1_repo, onerror=wiki_versions.remove_readonly)
        self.assertFalse(self.source.exists())
        self.assertFalse(self.p1_repo.exists())

        # Preview & approve restore of v1 from packed remote with --allowlist-out outside dest.
        allowlist_out = self.folder / "restored-pages.txt"
        restore_preview = self._call_github(
            self._restore_args(v1, allowlist_out=allowlist_out),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(restore_preview["action"], "restore")
        self.assertEqual(restore_preview["status"], "preview")
        self.assertEqual(restore_preview["remote_head"], v2)
        self.assertEqual(restore_preview["commit"], v1)
        self.assertEqual(restore_preview["destination"], str(self.dest / v1))
        self.assertEqual(restore_preview["allowlist_out"], str(allowlist_out))
        self.assertEqual(restore_preview["markdown_files"], sorted([page_ascii, page_cn]))
        self.assertEqual(restore_preview["count"], 3)
        self.assertTrue(restore_preview["warnings"])
        self.assertRegex(restore_preview["digest"], SHA256_RE)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertFalse(allowlist_out.exists())
        self.assertTrue(any(count >= 1 for count in transport.fetched_pack_counts))

        restored = self._call_github(
            self._restore_args(v1, allowlist_out=allowlist_out, approve=restore_preview["digest"]),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(restored["action"], "restore")
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(restored["commit"], v1)
        self.assertEqual(restored["destination"], str(self.dest / v1))

        delivered = self.dest / v1
        self.assertEqual(inventory(delivered), v1_expected)
        self.assertEqual((delivered / page_cn).read_bytes(), v1_cn_bytes)
        self.assertEqual((delivered / page_ascii).read_bytes(), v1_ascii_bytes)
        self.assertEqual((delivered / image_v1).read_bytes(), v1_img_bytes)
        self.assertFalse((delivered / ".git").exists())
        self.assertFalse((delivered / "manifest.json").exists())
        self.assertFalse((delivered / "新增").exists())
        self.assertFalse((delivered / image_v2).exists())

        allowlist_raw = allowlist_out.read_bytes()
        self.assertNotIn(b"\r", allowlist_raw)
        self.assertEqual(
            allowlist_raw.decode("utf-8"),
            "\n".join(sorted([page_ascii, page_cn])) + "\n",
        )

        # Rejection checks on a fresh empty destination.
        dest2 = self.folder / "恢复2"
        dest2.mkdir()

        # Abbreviated commit -> full_commit_required.
        self._call_github(
            self._restore_args(v1[:12], dest=dest2),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="full_commit_required",
        )
        # Unreachable/dangling commit -> unreachable_commit.
        self._call_github(
            self._restore_args(dangling_oid, dest=dest2),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="unreachable_commit",
        )
        # Wrong source -> source_mismatch.
        self._call_github(
            self._restore_args(v1, source="wrong-source", dest=dest2),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="source_mismatch",
        )
        # Pack exceeding max_pack_bytes -> pack_too_large; oversized remote metadata -> remote_repo_too_large.
        self._call_github(
            self._restore_args(v1, dest=dest2),
            metadata_client=client,
            transport=LocalBareGitTransport(self.remote_repo, max_pack_bytes=64),
            fails=True,
            expected_error="pack_too_large",
        )
        client.size_kib = wiki_github_remote.MAX_REMOTE_SIZE_KIB + 1
        self._call_github(
            self._restore_args(v1, dest=dest2),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error={"remote_repo_too_large", "pack_too_large"},
        )
        client.size_kib = 64

        # Corrupted packfile -> invalid_pack.
        self._call_github(
            self._restore_args(v1, dest=dest2),
            metadata_client=client,
            transport=LocalBareGitTransport(self.remote_repo, corrupt_pack_on_fetch=True),
            fails=True,
            expected_error="invalid_pack",
        )
        # Non-empty dest -> destination_not_empty.
        self._call_github(
            self._restore_args(v1, dest=self.dest),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="destination_not_empty",
        )
        # --allowlist-out inside dest -> overlap.
        self._call_github(
            self._restore_args(v1, dest=dest2, allowlist_out=dest2 / "inside.txt"),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="overlap",
        )
        # --allowlist-out already exists -> allowlist_exists.
        self._call_github(
            self._restore_args(v1, dest=dest2, allowlist_out=allowlist_out),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="allowlist_exists",
        )
        # Dest inside a Git repository -> inside_repository.
        git_checkout = self.folder / "fake-checkout"
        (git_checkout / ".git").mkdir(parents=True)
        dest_in_git = git_checkout / "empty-dest"
        dest_in_git.mkdir()
        self._call_github(
            self._restore_args(v1, dest=dest_in_git),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="inside_repository",
        )
        # Recreating an empty dir at the deleted original wiki path -> original_directory.
        self.source.mkdir()
        self._call_github(
            self._restore_args(v1, dest=self.source),
            metadata_client=client,
            transport=transport,
            fails=True,
            expected_error="original_directory",
        )
        self.assertEqual(list(dest2.iterdir()), [])
        self.assertEqual(list(self.source.iterdir()), [])

    @unittest.skipUnless(os.name == "nt" and os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
    def test_wsl_lab_restore_rebuild_independent_snapshot_and_scoped_lookup(self):
        """Task 4.1 (G4, G5): packed remote restore -> wiki_ctl snapshot -> wiki_runtime scoped lookup."""
        gbrain_bin = os.environ["EXO_GBRAIN_BIN"]
        real_daily_gbrain = Path.home() / ".gbrain"
        real_gbrain_before = (
            sorted((p.name, p.stat().st_mtime_ns) for p in real_daily_gbrain.iterdir())
            if real_daily_gbrain.is_dir()
            else None
        )
        daily_before = inventory(self.daily)
        gbrain_sentinel_before = inventory(self.daily_gbrain)

        # 1. Seed synthetic v1 (with approved local PNG image triggering P0 outside_link warning)
        #    and v2, save via P1, push both to local bare remote, then repack -ad.
        page_v1 = "guides/shared-topic.md"
        image_v1 = "attachments/diagram 1.png"
        v1_text = (
            "# 共享恢复主题\r\n\r\n"
            "离线远端恢复检索词 V1_RESTORED_BODY_SENTINEL\r\n\r\n"
            "![架构图](../attachments/diagram%201.png)\r\n"
        )
        v1_bytes = v1_text.encode("utf-8")
        self._write_file(self.source, page_v1, v1_bytes)
        self._write_file(self.source, image_v1, PNG + b"v1-diagram-bytes")
        self.pages.write_text(f"{page_v1}\n", encoding="utf-8")
        self.images.write_text(f"{image_v1}\n", encoding="utf-8")
        v1 = self._p1_save(source="restored-wiki", images=self.images)["commit"]

        client = FakeMetadataClient(self.remote_repo, base_env=self.env)
        transport = LocalBareGitTransport(self.remote_repo)
        p1 = self._call_github(
            self._push_args(source="restored-wiki"),
            metadata_client=client,
            transport=transport,
        )
        self._call_github(
            self._push_args(source="restored-wiki", approve=p1["digest"]),
            metadata_client=client,
            transport=transport,
        )

        page_v2 = "guides/v2-only.md"
        self._write_file(
            self.source,
            page_v2,
            "# V2 新增页\r\n\r\n离线远端恢复检索词 V2_ONLY_SENTINEL\r\n".encode("utf-8"),
        )
        self.pages.write_text(f"{page_v1}\n{page_v2}\n", encoding="utf-8")
        v2 = self._p1_save(source="restored-wiki", images=self.images)["commit"]
        self.assertNotEqual(v2, v1)
        p2 = self._call_github(
            self._push_args(source="restored-wiki"),
            metadata_client=client,
            transport=transport,
        )
        self._call_github(
            self._push_args(source="restored-wiki", approve=p2["digest"]),
            metadata_client=client,
            transport=transport,
        )

        subprocess.run(
            [
                str(self.git_exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "--git-dir",
                str(self.remote_repo),
                "repack",
                "-ad",
            ],
            cwd=self.folder,
            env=_clean_git_env(self.env),
            capture_output=True,
            timeout=60,
            check=True,
        )

        # 2. Delete both original wiki directory and P1 bare repo, then restore v1 with --allowlist-out.
        shutil.rmtree(self.source)
        shutil.rmtree(self.p1_repo, onerror=wiki_versions.remove_readonly)
        self.assertFalse(self.source.exists())
        self.assertFalse(self.p1_repo.exists())

        allowlist_out = self.folder / "restored-allowlist.txt"
        restore_preview = self._call_github(
            self._restore_args(v1, source="restored-wiki", allowlist_out=allowlist_out),
            metadata_client=client,
            transport=transport,
        )
        restored = self._call_github(
            self._restore_args(
                v1,
                source="restored-wiki",
                allowlist_out=allowlist_out,
                approve=restore_preview["digest"],
            ),
            metadata_client=client,
            transport=transport,
        )
        self.assertEqual(restored["status"], "restored")
        restored_dir = self.dest / v1
        self.assertEqual((restored_dir / page_v1).read_bytes(), v1_bytes)
        self.assertEqual(allowlist_out.read_text(encoding="utf-8"), f"{page_v1}\n")

        # 3. Inspect & build frozen independent snapshot for restored v1 via P0 wiki_ctl.
        snapshots_dir = self.folder / "snapshots"
        snapshots_dir.mkdir()
        restored_catalog = self.folder / "restored-catalog.json"

        other_wiki = self.folder / "other-wiki"
        other_wiki.mkdir()
        self._write_file(
            other_wiki,
            page_v1,
            "# 共享恢复主题\r\n\r\n离线远端恢复检索词 OTHER_SOURCE_BODY_SENTINEL\r\n".encode("utf-8"),
        )
        other_allowlist = self.folder / "other-allowlist.txt"
        other_allowlist.write_text(f"{page_v1}\n", encoding="utf-8")
        other_catalog = self.folder / "other-catalog.json"

        lab_env = dict(self.env, EXO_GBRAIN_BIN=gbrain_bin, EXO_WIKI_SNAPSHOTS=str(snapshots_dir))
        with patch.dict(os.environ, lab_env, clear=True):
            inspection = wiki_ctl.inspect_wiki(restored_dir, allowlist_out)
            self.assertTrue(inspection["ok"], inspection)
            self.assertEqual(inspection["blockers"], [])
            warning_codes = {w["code"] for w in inspection["warnings"]}
            self.assertIn("outside_link", warning_codes, inspection)

            # Without accept_warnings, build_snapshot refuses the outside_link warning.
            with self.assertRaises(ValueError):
                wiki_ctl.build_snapshot(
                    restored_dir,
                    allowlist_out,
                    "restored-wiki",
                    snapshots_dir,
                    restored_catalog,
                    accept_warnings=False,
                )

            restored_snap = wiki_ctl.build_snapshot(
                restored_dir,
                allowlist_out,
                "restored-wiki",
                snapshots_dir,
                restored_catalog,
                accept_warnings=True,
            )
            other_snap = wiki_ctl.build_snapshot(
                other_wiki,
                other_allowlist,
                "other",
                snapshots_dir,
                other_catalog,
                accept_warnings=False,
            )

            self.assertEqual(restored_snap["source"], "restored-wiki")
            self.assertEqual(restored_snap["page_count"], 1)
            restored_page = restored_snap["pages"][0]
            other_page = other_snap["pages"][0]
            self.assertEqual(restored_page["title"], other_page["title"])

            # 4. Scoped lookup via wiki_runtime.invoke returns ONLY restored v1 (zero cross-source leak).
            hits = wiki_runtime.invoke(
                restored_snap["snapshot"],
                "restored-wiki",
                restored_snap["pages"],
                "search",
                "离线远端恢复检索词",
            )
            self.assertEqual(hits, [restored_page["id"]])

            read_reply = wiki_runtime.invoke(
                restored_snap["snapshot"],
                "restored-wiki",
                restored_snap["pages"],
                "read",
                restored_page["id"],
            )
            self.assertEqual(read_reply["source_id"], "restored-wiki")
            self.assertEqual(read_reply["id"], restored_page["id"])
            self.assertEqual(read_reply["slug"], restored_page["slug"])
            self.assertEqual(
                hashlib.sha256(read_reply["body"].encode("utf-8")).hexdigest(),
                restored_page["body_sha256"],
            )
            self.assertIn("V1_RESTORED_BODY_SENTINEL", read_reply["body"])
            self.assertNotIn("V2_ONLY_SENTINEL", read_reply["body"])
            self.assertNotIn("OTHER_SOURCE_BODY_SENTINEL", read_reply["body"])

            # Cross-source mismatch must be rejected; competing source remains isolated in its own snapshot.
            with self.assertRaises(ValueError):
                wiki_runtime.invoke(
                    restored_snap["snapshot"],
                    "other",
                    other_snap["pages"],
                    "search",
                    "离线远端恢复检索词",
                )
            other_read = wiki_runtime.invoke(
                other_snap["snapshot"],
                "other",
                other_snap["pages"],
                "read",
                other_page["id"],
            )
            self.assertIn("OTHER_SOURCE_BODY_SENTINEL", other_read["body"])
            self.assertNotIn("V1_RESTORED_BODY_SENTINEL", other_read["body"])

        # 5. Daily ~/.gbrain sentinel (both isolated and real host directory if present) is untouched.
        self.assertEqual(inventory(self.daily), daily_before)
        self.assertEqual(inventory(self.daily_gbrain), gbrain_sentinel_before)
        if real_gbrain_before is not None:
            real_gbrain_after = sorted((p.name, p.stat().st_mtime_ns) for p in real_daily_gbrain.iterdir())
            self.assertEqual(real_gbrain_after, real_gbrain_before)


if __name__ == "__main__":
    unittest.main()
