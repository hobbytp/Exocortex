"""Read-only GitHub REST metadata client, classification policy audit, and isolated HTTPS Git transport."""
from __future__ import annotations

from contextlib import contextmanager
import http.client
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "tools"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from exo.protocol import strict_json
from exo.release import check_plain
from adapters import wiki_version_files as files, wiki_version_git as git
from adapters.wiki_version_files import Refused

GITHUB_HOST = "github.com"
API_BASE = "https://api.github.com"
MAX_API_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
MAX_REMOTE_SIZE_KIB = 256 * 1024
MAX_PACK_BYTES = 128 * 1024 * 1024
TOKEN_ENV = {
    "personal": "EXO_GITHUB_PERSONAL_TOKEN",
    "company": "EXO_GITHUB_COMPANY_TOKEN",
}
EXTRA_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:github_pat_[A-Za-z0-9_]{20,}|gh[ousr]_[A-Za-z0-9]{20,})"
)

_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
_REPO_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")
_POLICY_KEYS = frozenset({
    "classification",
    "host",
    "owner",
    "repo",
    "repo_id",
    "branch",
    "visibility",
    "approval_ref",
    "allowed_collaborators",
    "allowed_teams",
    "expected_user",
})
_VISIBILITIES = frozenset({"private", "internal", "public"})
_COMPANY_VISIBILITIES = frozenset({"private", "internal"})
_BASE_ENV_KEYS = frozenset({"SYSTEMROOT", "WINDIR", "PATH", "COMSPEC", "PATHEXT"})
_LINK_PART_RE = re.compile(r'\s*<([^<>]+)>\s*((?:;\s*[^,;]+)*)\s*(?:,|$)')
_REL_PARAM_RE = re.compile(r'^\s*rel\s*=\s*(?:"([^"]*)"|([^\s;]+))\s*$', re.IGNORECASE)
_ASKPASS_PY = (
    "import os, re, sys\n"
    "prompt = sys.argv[1] if len(sys.argv) > 1 else ''\n"
    "if re.fullmatch(r\"Username for 'https://github\\.com(?:/[A-Za-z0-9._/-]*)?':\\s*\", prompt):\n"
    "    sys.stdout.buffer.write(b'x-access-token\\n')\n"
    "elif re.fullmatch(r\"Password for 'https://(?:x-access-token@)?github\\.com(?:/[A-Za-z0-9._/-]*)?':\\s*\", prompt):\n"
    "    secret = os.environ.get('EXO_ASKPASS_SECRET', '')\n"
    "    if secret:\n"
    "        sys.stdout.buffer.write(secret.encode('utf-8') + b'\\n')\n"
)


def _has_control_or_space(value: str) -> bool:
    return any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _has_credential(value: str) -> bool:
    return bool(
        files.wiki._PRIVATE_KEY_RE.search(value)
        or files.wiki._CREDENTIAL_TOKEN_RE.search(value)
        or files.wiki._CREDENTIAL_ASSIGN_RE.search(value)
        or EXTRA_TOKEN_RE.search(value)
    )


def _nonempty_printable(value, *, max_len: int = 128, allow_space: bool = False) -> str | None:
    if not isinstance(value, str) or not value or len(value) > max_len:
        return None
    if value != value.strip() or not value.isprintable():
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return None
    if not allow_space and any(ch.isspace() for ch in value):
        return None
    return value


def validate_target(target: str) -> tuple[str, str]:
    if (
        not isinstance(target, str)
        or not target
        or not target.isascii()
        or not target.isprintable()
        or _has_control_or_space(target)
        or target.count("/") != 1
        or _has_credential(target)
    ):
        raise Refused("invalid_target")
    owner, repo = target.split("/", 1)
    if not _OWNER_RE.fullmatch(owner) or "--" in owner:
        raise Refused("invalid_target")
    if (
        not _REPO_RE.fullmatch(repo)
        or repo in (".", "..")
        or repo.startswith(".")
        or repo.endswith(".")
        or ".." in repo
        or repo.casefold().endswith(".git")
    ):
        raise Refused("invalid_target")
    return owner, repo


def validate_branch(branch: str) -> str:
    if (
        not isinstance(branch, str)
        or not branch
        or len(branch) > 128
        or not branch.isprintable()
        or _has_control_or_space(branch)
        or _has_credential(branch)
        or branch.casefold().startswith("refs/")
        or branch in ("HEAD", "@")
        or branch.startswith(("-", ".", "/"))
        or branch.endswith((".", "/"))
        or branch.endswith(".lock")
        or ".." in branch
        or "//" in branch
        or "@{" in branch
        or any(ch in branch for ch in "~^:*?[\\")
    ):
        raise Refused("invalid_branch")
    for part in branch.split("/"):
        if not part or part.startswith(".") or part.endswith(".") or part.endswith(".lock"):
            raise Refused("invalid_branch")
    return branch


def resolve_token(classification: str, environ: dict | None = None) -> str:
    if classification not in TOKEN_ENV:
        raise Refused("invalid_classification")
    env = os.environ if environ is None else environ
    token = env.get(TOKEN_ENV[classification])
    if (
        not isinstance(token, str)
        or len(token) < 8
        or not token.isprintable()
        or _has_control_or_space(token)
    ):
        raise Refused("missing_token", classification=classification)
    personal = env.get(TOKEN_ENV["personal"])
    company = env.get(TOKEN_ENV["company"])
    if (
        isinstance(personal, str)
        and isinstance(company, str)
        and personal
        and company
        and personal == company
    ):
        raise Refused("shared_classification_token")
    return token


def _parse_policy_ident_list(raw_list) -> list[str]:
    if not isinstance(raw_list, list):
        raise Refused("invalid_policy")
    result = set()
    for item in raw_list:
        checked = _nonempty_printable(item, max_len=128, allow_space=False)
        if checked is None or _has_credential(checked):
            raise Refused("invalid_policy")
        result.add(checked.lower())
    return sorted(result)


def load_policy(
    path: Path | None,
    *,
    classification: str,
    owner: str,
    repo: str,
    branch: str,
    isolated_with: tuple[Path, ...] = (),
) -> dict | None:
    if classification not in TOKEN_ENV:
        raise Refused("invalid_classification")
    validate_target(f"{owner}/{repo}")
    validate_branch(branch)
    if classification == "company" and path is None:
        raise Refused("company_export_not_authorized")
    if path is None:
        return None
    if not isinstance(path, Path):
        if isinstance(path, str):
            path = Path(path)
        else:
            raise Refused("invalid_policy")

    files.isolated(*isolated_with, path)
    try:
        files.local(path, source=False)
    except Refused:
        raise
    except (OSError, ValueError):
        raise Refused("invalid_policy") from None
    files.outside_checkout(path)

    try:
        info = files.regular(path)
        if info.st_size > files.MIB:
            raise Refused("invalid_policy")
        with path.open("rb") as stream:
            raw = stream.read(files.MIB + 1)
    except Refused:
        raise
    except (OSError, ValueError):
        raise Refused("invalid_policy") from None
    if len(raw) > files.MIB:
        raise Refused("invalid_policy")

    try:
        data = strict_json(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise Refused("invalid_policy") from None
    if not isinstance(data, dict) or not set(data).issubset(_POLICY_KEYS):
        raise Refused("invalid_policy")

    pol_cls = data.get("classification")
    if not isinstance(pol_cls, str) or pol_cls not in TOKEN_ENV:
        raise Refused("invalid_policy")
    if pol_cls != classification:
        raise Refused("policy_mismatch")

    if "host" in data:
        host = data["host"]
        if not isinstance(host, str):
            raise Refused("invalid_policy")
        if host != GITHUB_HOST:
            raise Refused("unsupported_host")

    pol_owner = _nonempty_printable(data.get("owner"), max_len=128, allow_space=False)
    pol_repo = _nonempty_printable(data.get("repo"), max_len=128, allow_space=False)
    if pol_owner is None or pol_repo is None:
        raise Refused("invalid_policy")
    if pol_owner.lower() != owner.lower() or pol_repo.lower() != repo.lower():
        raise Refused("policy_mismatch")

    normalized: dict = {
        "classification": classification,
        "host": GITHUB_HOST,
        "owner": pol_owner,
        "repo": pol_repo,
        "policy_sha256": files.sha(raw),
    }

    if "branch" in data:
        pol_branch = data["branch"]
        if not isinstance(pol_branch, str) or not pol_branch:
            raise Refused("invalid_policy")
        if pol_branch != branch:
            raise Refused("policy_mismatch")
        normalized["branch"] = pol_branch

    if "repo_id" in data:
        repo_id = data["repo_id"]
        if type(repo_id) is not int or repo_id <= 0:
            raise Refused("invalid_policy")
        normalized["repo_id"] = repo_id

    if classification == "company":
        if "visibility" not in data:
            raise Refused("invalid_policy")
        vis = data["visibility"]
        if not isinstance(vis, list) or not vis or not all(isinstance(v, str) for v in vis):
            raise Refused("invalid_policy")
        if "public" in vis:
            raise Refused("visibility_forbidden")
        if any(v not in _COMPANY_VISIBILITIES for v in vis):
            raise Refused("invalid_policy")
        normalized["visibility"] = sorted(set(vis))
    elif "visibility" in data:
        vis = data["visibility"]
        if not isinstance(vis, list) or not vis or not all(isinstance(v, str) for v in vis):
            raise Refused("invalid_policy")
        if set(vis) != {"private"}:
            raise Refused("visibility_forbidden")
        normalized["visibility"] = ["private"]

    if "approval_ref" in data:
        approval_ref = _nonempty_printable(data["approval_ref"], max_len=128, allow_space=True)
        if approval_ref is None or _has_credential(approval_ref):
            raise Refused("invalid_policy")
        normalized["approval_ref"] = approval_ref
    elif classification == "company":
        raise Refused("invalid_policy")

    if "allowed_collaborators" in data:
        normalized["allowed_collaborators"] = _parse_policy_ident_list(data["allowed_collaborators"])

    if "allowed_teams" in data:
        normalized["allowed_teams"] = _parse_policy_ident_list(data["allowed_teams"])

    if "expected_user" in data:
        expected_user = _nonempty_printable(data["expected_user"], max_len=128, allow_space=False)
        if expected_user is None or _has_credential(expected_user):
            raise Refused("invalid_policy")
        normalized["expected_user"] = expected_user

    return normalized


def _role_from_permissions(perms) -> str | None:
    if not isinstance(perms, dict):
        return None
    for key, label in (
        ("admin", "admin"),
        ("maintain", "maintain"),
        ("push", "write"),
        ("triage", "triage"),
        ("pull", "read"),
    ):
        if perms.get(key) is True:
            return label
    return None


def _perm_from_permissions(perms) -> str | None:
    if not isinstance(perms, dict):
        return None
    for key in ("admin", "maintain", "push", "triage", "pull"):
        if perms.get(key) is True:
            return key
    return None


def _parse_user_login(raw_user) -> str:
    if isinstance(raw_user, dict):
        login = raw_user.get("login")
    else:
        login = raw_user
    checked = _nonempty_printable(login, max_len=128, allow_space=False)
    if checked is None or _has_credential(checked):
        raise Refused("invalid_github_response")
    return checked


def _parse_repo_metadata(raw_repo) -> dict:
    if not isinstance(raw_repo, dict):
        raise Refused("invalid_github_response")

    if "repo_id" in raw_repo:
        repo_id = raw_repo["repo_id"]
        if "id" in raw_repo and raw_repo["id"] != repo_id:
            raise Refused("invalid_github_response")
    elif "id" in raw_repo:
        repo_id = raw_repo["id"]
    else:
        raise Refused("invalid_github_response")
    if type(repo_id) is not int or repo_id <= 0:
        raise Refused("invalid_github_response")

    full_name = _nonempty_printable(raw_repo.get("full_name"), max_len=256, allow_space=False)
    if full_name is None or full_name.count("/") != 1:
        raise Refused("invalid_github_response")

    if "owner_login" in raw_repo or "owner_type" in raw_repo:
        owner_login = _nonempty_printable(raw_repo.get("owner_login"), max_len=128, allow_space=False)
        owner_type = _nonempty_printable(raw_repo.get("owner_type"), max_len=64, allow_space=False)
    else:
        owner_obj = raw_repo.get("owner")
        if not isinstance(owner_obj, dict):
            raise Refused("invalid_github_response")
        owner_login = _nonempty_printable(owner_obj.get("login"), max_len=128, allow_space=False)
        owner_type = _nonempty_printable(owner_obj.get("type"), max_len=64, allow_space=False)
    if owner_login is None or owner_type is None:
        raise Refused("invalid_github_response")

    visibility = raw_repo.get("visibility")
    if not isinstance(visibility, str) or visibility not in _VISIBILITIES:
        raise Refused("invalid_github_response")
    if "private" in raw_repo:
        priv = raw_repo["private"]
        if type(priv) is not bool or priv != (visibility != "public"):
            raise Refused("invalid_github_response")

    if "is_fork" in raw_repo:
        is_fork = raw_repo["is_fork"]
        if "fork" in raw_repo and raw_repo["fork"] is not is_fork:
            raise Refused("invalid_github_response")
    elif "fork" in raw_repo:
        is_fork = raw_repo["fork"]
    else:
        raise Refused("invalid_github_response")
    if type(is_fork) is not bool:
        raise Refused("invalid_github_response")

    archived = raw_repo.get("archived")
    if type(archived) is not bool:
        raise Refused("invalid_github_response")

    if "size_kib" in raw_repo:
        size_kib = raw_repo["size_kib"]
        if "size" in raw_repo and raw_repo["size"] != size_kib:
            raise Refused("invalid_github_response")
    elif "size" in raw_repo:
        size_kib = raw_repo["size"]
    else:
        raise Refused("invalid_github_response")
    if type(size_kib) is not int or size_kib < 0:
        raise Refused("invalid_github_response")

    return {
        "repo_id": repo_id,
        "full_name": full_name,
        "owner_login": owner_login,
        "owner_type": owner_type,
        "visibility": visibility,
        "is_fork": is_fork,
        "archived": archived,
        "size_kib": size_kib,
    }


def _parse_collaborators(raw_collabs) -> list[dict]:
    if not isinstance(raw_collabs, list):
        raise Refused("invalid_github_response")
    items = []
    for entry in raw_collabs:
        if not isinstance(entry, dict):
            raise Refused("invalid_github_response")
        login = _nonempty_printable(entry.get("login"), max_len=128, allow_space=False)
        raw_role = entry.get("role") if "role" in entry else entry.get("role_name")
        if raw_role is None and "permissions" in entry:
            raw_role = _role_from_permissions(entry.get("permissions"))
        role = _nonempty_printable(raw_role, max_len=128, allow_space=True)
        if login is None or role is None:
            raise Refused("invalid_github_response")
        items.append({"login": login, "role": role})
    items.sort(key=lambda row: (row["login"].lower(), row["login"], row["role"]))
    return items


def _parse_teams(raw_teams) -> list[dict]:
    if not isinstance(raw_teams, list):
        raise Refused("invalid_github_response")
    items = []
    for entry in raw_teams:
        if not isinstance(entry, dict):
            raise Refused("invalid_github_response")
        slug = _nonempty_printable(entry.get("slug"), max_len=128, allow_space=False)
        raw_perm = entry.get("permission")
        if raw_perm is None and "permissions" in entry:
            raw_perm = _perm_from_permissions(entry.get("permissions"))
        permission = _nonempty_printable(raw_perm, max_len=128, allow_space=False)
        if slug is None or permission is None:
            raise Refused("invalid_github_response")
        items.append({"slug": slug, "permission": permission})
    items.sort(key=lambda row: (row["slug"].lower(), row["slug"], row["permission"]))
    return items


def _parse_refs(raw_refs) -> dict[str, str]:
    if not isinstance(raw_refs, dict):
        raise Refused("invalid_github_response")
    refs = {}
    for ref_name, oid in raw_refs.items():
        name = _nonempty_printable(ref_name, max_len=512, allow_space=False)
        if name is None or not name.startswith("refs/"):
            raise Refused("invalid_github_response")
        if not isinstance(oid, str) or not git.OID.fullmatch(oid):
            raise Refused("invalid_github_response")
        refs[name] = oid
    return dict(sorted(refs.items()))


def audit_remote(
    metadata_client,
    *,
    classification: str,
    owner: str,
    repo: str,
    branch: str,
    policy: dict | None,
    token: str,
) -> dict:
    if classification not in TOKEN_ENV:
        raise Refused("invalid_classification")
    owner, repo = validate_target(f"{owner}/{repo}")
    branch = validate_branch(branch)
    if classification == "company" and policy is None:
        raise Refused("company_export_not_authorized")
    if policy is not None:
        if not isinstance(policy, dict):
            raise Refused("invalid_policy")
        if "classification" in policy and policy["classification"] != classification:
            raise Refused("policy_mismatch")

    authenticated_user = _parse_user_login(metadata_client.get_authenticated_user(token))
    repo_info = _parse_repo_metadata(metadata_client.get_repository(owner, repo, token))

    repo_id = repo_info["repo_id"]
    full_name = repo_info["full_name"]
    owner_login = repo_info["owner_login"]
    owner_type = repo_info["owner_type"]
    visibility = repo_info["visibility"]
    is_fork = repo_info["is_fork"]
    archived = repo_info["archived"]
    size_kib = repo_info["size_kib"]

    if is_fork:
        raise Refused("fork_forbidden")
    if archived:
        raise Refused("archived_repo_forbidden")
    if size_kib > MAX_REMOTE_SIZE_KIB:
        raise Refused("remote_repo_too_large")
    if policy is not None and "repo_id" in policy and repo_id != policy["repo_id"]:
        raise Refused("repo_id_mismatch")
    if (
        policy is not None
        and "expected_user" in policy
        and authenticated_user.lower() != policy["expected_user"].lower()
    ):
        raise Refused("account_mismatch")

    if classification == "company":
        if owner_type == "User":
            raise Refused("personal_owner_forbidden_for_company")
        if owner_type != "Organization":
            raise Refused("invalid_owner_type")
        policy_owner = policy.get("owner")
        if (
            not isinstance(policy_owner, str)
            or owner_login.lower() != policy_owner.lower()
            or owner_login.lower() != owner.lower()
        ):
            raise Refused("owner_mismatch")
        allowed_vis = policy.get("visibility", ())
        if visibility not in _COMPANY_VISIBILITIES or visibility not in allowed_vis:
            raise Refused("visibility_forbidden")
    else:
        if owner_type != "User":
            raise Refused("org_owner_forbidden_for_personal")
        if owner_login.lower() != owner.lower():
            raise Refused("owner_mismatch")
        if owner_login.lower() != authenticated_user.lower():
            raise Refused("account_mismatch")
        if visibility != "private":
            raise Refused("visibility_forbidden")

    if full_name.lower() != f"{owner_login}/{repo}".lower():
        raise Refused("invalid_github_response")

    sorted_collabs = _parse_collaborators(metadata_client.list_collaborators(owner, repo, token))
    if classification == "company":
        if "allowed_collaborators" in policy:
            allowed_collabs = {c.lower() for c in policy["allowed_collaborators"]}
            if any(row["login"].lower() not in allowed_collabs for row in sorted_collabs):
                raise Refused("unexpected_collaborator")
    else:
        allowed_external = (
            {c.lower() for c in policy["allowed_collaborators"]}
            if policy is not None and "allowed_collaborators" in policy
            else set()
        )
        for row in sorted_collabs:
            login_lower = row["login"].lower()
            if login_lower != owner_login.lower() and login_lower not in allowed_external:
                raise Refused("unexpected_collaborator")

    if owner_type == "Organization":
        sorted_teams = _parse_teams(metadata_client.list_teams(owner, repo, token))
        if classification == "company" and "allowed_teams" in policy:
            allowed_teams = {t.lower() for t in policy["allowed_teams"]}
            if any(row["slug"].lower() not in allowed_teams for row in sorted_teams):
                raise Refused("unexpected_team")
    else:
        sorted_teams = []

    refs = _parse_refs(metadata_client.list_refs(owner, repo, token))

    return {
        "host": GITHUB_HOST,
        "repo_id": repo_id,
        "full_name": full_name,
        "owner_login": owner_login,
        "owner_type": owner_type,
        "visibility": visibility,
        "is_fork": is_fork,
        "archived": archived,
        "size_kib": size_kib,
        "authenticated_user": authenticated_user,
        "collaborators": sorted_collabs,
        "teams": sorted_teams,
        "refs": refs,
        "remote_head": refs.get(f"refs/heads/{branch}"),
    }


def _validate_api_url(url: str) -> str:
    if (
        not isinstance(url, str)
        or not url.startswith(API_BASE + "/")
        or _has_control_or_space(url)
    ):
        raise Refused("unsafe_pagination_url")
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc != "api.github.com"
        or not parts.path.startswith("/")
        or parts.fragment
    ):
        raise Refused("unsafe_pagination_url")
    return url


def _next_link(header: str | None) -> str | None:
    if not header:
        return None
    if not isinstance(header, str):
        raise Refused("unsafe_pagination_url")
    next_urls = []
    pos = 0
    length = len(header)
    while pos < length:
        match = _LINK_PART_RE.match(header, pos)
        if not match:
            raise Refused("unsafe_pagination_url")
        pos = match.end()
        url = match.group(1)
        params = match.group(2)
        for part in params.split(";"):
            part = part.strip()
            if not part:
                continue
            rel_match = _REL_PARAM_RE.match(part)
            if rel_match:
                rel_val = rel_match.group(1) if rel_match.group(1) is not None else rel_match.group(2)
                if "next" in [tok.lower() for tok in rel_val.split()]:
                    next_urls.append(url)
    if len(next_urls) > 1:
        raise Refused("unsafe_pagination_url")
    return next_urls[0] if next_urls else None


def _strict_json_value(text: str, *, expect: type):
    if expect is dict:
        return strict_json(text)
    if expect is list:
        stripped = text.lstrip()
        if not stripped.startswith("["):
            raise ValueError("expected JSON array")
        wrapped = strict_json('{"v":' + text + "}")
        if list(wrapped.keys()) != ["v"] or not isinstance(wrapped["v"], list):
            raise ValueError("expected JSON array")
        return wrapped["v"]
    raise ValueError("unsupported JSON expectation")


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        raise Refused("redirect_forbidden")

    def http_error_302(self, req, fp, code, msg, headers):
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        raise Refused("redirect_forbidden")

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class GitHubApiClient:
    def __init__(
        self,
        *,
        opener=None,
        timeout: int = 30,
        max_bytes: int = MAX_API_BYTES,
        max_pages: int = MAX_PAGES,
    ):
        self.opener = opener if opener is not None else build_opener(NoRedirectHandler())
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_pages = max_pages

    def _map_http_error(self, code: int, *, endpoint: str, page: int):
        if code in (301, 302, 303, 307, 308):
            raise Refused("redirect_forbidden")
        if endpoint == "refs" and code == 409 and page == 1:
            return None
        if endpoint in ("collaborators", "teams") and code in (401, 403, 404):
            raise Refused("collaborator_audit_unavailable")
        if endpoint == "user" and code in (401, 403):
            raise Refused("authentication_failed")
        if endpoint == "repo":
            if code == 404:
                raise Refused("repository_not_found")
            if code in (401, 403):
                raise Refused("repository_access_denied")
        raise Refused("github_api_failed")

    def _request_json(self, url: str, token: str, *, expect: type, endpoint: str, page: int = 1):
        _validate_api_url(url)
        if not isinstance(token, str) or not token or _has_control_or_space(token):
            raise Refused("authentication_failed")
        req = Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "Exocortex-Wiki-Backup/1",
            },
            method="GET",
        )
        http_error_code: int | None = None
        try:
            resp = self.opener.open(req, timeout=self.timeout)
        except Refused:
            raise
        except HTTPError as exc:
            http_error_code = exc.code
            try:
                exc.close()
            except Exception:
                pass
        except (URLError, TimeoutError, OSError, http.client.HTTPException):
            raise Refused("github_api_failed") from None

        if http_error_code is not None:
            mapped = self._map_http_error(http_error_code, endpoint=endpoint, page=page)
            return mapped, None

        try:
            status = getattr(resp, "status", None)
            if status is None and callable(getattr(resp, "getcode", None)):
                status = resp.getcode()
            if status is not None and not (200 <= status < 300):
                mapped = self._map_http_error(status, endpoint=endpoint, page=page)
                return mapped, None
            raw = resp.read(self.max_bytes + 1)
            headers = getattr(resp, "headers", None)
            link_header = None
            if headers is not None:
                get_all = getattr(headers, "get_all", None)
                if callable(get_all):
                    all_links = get_all("Link")
                    if all_links:
                        if any(not isinstance(item, str) for item in all_links):
                            raise Refused("unsafe_pagination_url")
                        non_empty = [item for item in all_links if item]
                        link_header = ", ".join(non_empty) if non_empty else None
                else:
                    link_header = headers.get("Link")
        except Refused:
            raise
        except (URLError, TimeoutError, OSError, http.client.HTTPException):
            raise Refused("github_api_failed") from None
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

        if not isinstance(raw, (bytes, bytearray)) or len(raw) > self.max_bytes:
            raise Refused("api_response_too_large")
        try:
            data = _strict_json_value(bytes(raw).decode("utf-8"), expect=expect)
        except (UnicodeError, ValueError):
            raise Refused("invalid_github_response") from None
        return data, link_header

    def _paginate_list(self, initial_url: str, token: str, *, endpoint: str, page_limit_error: str):
        items = []
        seen_urls = set()
        next_url: str | None = _validate_api_url(initial_url)
        page = 0
        while next_url is not None:
            page += 1
            if page > self.max_pages:
                raise Refused(page_limit_error)
            if next_url in seen_urls:
                raise Refused(page_limit_error)
            seen_urls.add(next_url)
            chunk, link_header = self._request_json(
                next_url, token, expect=list, endpoint=endpoint, page=page
            )
            if chunk is None:
                return None
            items.extend(chunk)
            candidate = _next_link(link_header)
            next_url = _validate_api_url(candidate) if candidate is not None else None
        return items

    def get_authenticated_user(self, token: str) -> str:
        data, _ = self._request_json(f"{API_BASE}/user", token, expect=dict, endpoint="user")
        return _parse_user_login(data)

    def get_repository(self, owner: str, repo: str, token: str) -> dict:
        owner, repo = validate_target(f"{owner}/{repo}")
        url = f"{API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
        data, _ = self._request_json(url, token, expect=dict, endpoint="repo")
        return _parse_repo_metadata(data)

    def list_collaborators(self, owner: str, repo: str, token: str) -> list[dict]:
        owner, repo = validate_target(f"{owner}/{repo}")
        url = (
            f"{API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            "/collaborators?affiliation=all&per_page=100"
        )
        raw_items = self._paginate_list(
            url, token, endpoint="collaborators", page_limit_error="collaborator_audit_unavailable"
        )
        return _parse_collaborators(raw_items)

    def list_teams(self, owner: str, repo: str, token: str) -> list[dict]:
        owner, repo = validate_target(f"{owner}/{repo}")
        url = (
            f"{API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            "/teams?per_page=100"
        )
        raw_items = self._paginate_list(
            url, token, endpoint="teams", page_limit_error="collaborator_audit_unavailable"
        )
        return _parse_teams(raw_items)

    def list_refs(self, owner: str, repo: str, token: str) -> dict[str, str]:
        owner, repo = validate_target(f"{owner}/{repo}")
        url = (
            f"{API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            "/git/refs?per_page=100"
        )
        raw_items = self._paginate_list(
            url, token, endpoint="refs", page_limit_error="github_api_failed"
        )
        if raw_items is None:
            return {}
        refs: dict[str, str] = {}
        for entry in raw_items:
            if not isinstance(entry, dict):
                raise Refused("invalid_github_response")
            ref_name = _nonempty_printable(entry.get("ref"), max_len=512, allow_space=False)
            obj = entry.get("object")
            if ref_name is None or not ref_name.startswith("refs/") or not isinstance(obj, dict):
                raise Refused("invalid_github_response")
            oid = obj.get("sha")
            if not isinstance(oid, str) or not git.OID.fullmatch(oid):
                raise Refused("invalid_github_response")
            if ref_name in refs and refs[ref_name] != oid:
                raise Refused("invalid_github_response")
            refs[ref_name] = oid
        return dict(sorted(refs.items()))


def isolated_git_env(
    base_env=None,
    *,
    allow_protocol: str = "https",
    askpass: Path | None = None,
) -> dict:
    source = os.environ if base_env is None else base_env
    env = {}
    for key, value in source.items():
        upper = key.upper()
        if upper in _BASE_ENV_KEYS:
            env[upper] = value
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL=allow_protocol,
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_AUTHOR_NAME="Local Wiki",
        GIT_COMMITTER_NAME="Local Wiki",
        GIT_AUTHOR_EMAIL="wiki@localhost",
        GIT_COMMITTER_EMAIL="wiki@localhost",
    )
    if askpass is not None:
        env["GIT_ASKPASS"] = str(askpass)
    return env


def _remove_readonly(func, path, exc):
    if os.name != "nt" or func not in (os.remove, os.unlink):
        raise exc[1]
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _make_writable(path: Path) -> None:
    if os.name == "nt":
        try:
            os.chmod(path, stat.S_IWRITE)
        except OSError:
            pass


def _remove_path(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISDIR(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400):
        shutil.rmtree(path, onerror=_remove_readonly)
    else:
        _make_writable(path)
        path.unlink()


def _extract_wiki_oid(stage_repo: Path) -> str:
    ref_file = stage_repo / "refs" / "heads" / "wiki"
    if os.path.lexists(ref_file):
        info = files.regular(ref_file)
        if info.st_size > 64:
            raise Refused("invalid_repository")
        try:
            oid = ref_file.read_bytes().strip().decode("ascii")
        except (OSError, UnicodeError):
            raise Refused("invalid_repository") from None
        if git.OID.fullmatch(oid):
            return oid
        raise Refused("invalid_repository")

    packed_refs = stage_repo / "packed-refs"
    if os.path.lexists(packed_refs):
        info = files.regular(packed_refs)
        if info.st_size > files.MIB:
            raise Refused("invalid_repository")
        try:
            text = packed_refs.read_bytes().decode("utf-8")
        except (OSError, UnicodeError):
            raise Refused("invalid_repository") from None
        for line in text.splitlines():
            if not line or line.startswith(("#", "^")):
                continue
            parts = line.split(" ", 1)
            if len(parts) == 2 and parts[1] == git.REF and git.OID.fullmatch(parts[0]):
                return parts[0]
    raise Refused("invalid_repository")


def unpack_and_normalize_bare(
    stage_repo: Path,
    *,
    git_exe: Path,
    env: dict,
    max_pack_bytes: int = MAX_PACK_BYTES,
) -> str:
    if type(max_pack_bytes) is not int or max_pack_bytes <= 0:
        raise Refused("invalid_pack")
    try:
        check_plain(stage_repo)
        objects_dir = stage_repo / "objects"
        check_plain(objects_dir)
    except (OSError, ValueError):
        raise Refused("invalid_repository") from None

    pack_dir = objects_dir / "pack"
    if os.path.lexists(pack_dir):
        try:
            check_plain(pack_dir)
        except (OSError, ValueError):
            raise Refused("invalid_pack") from None
        children = sorted(pack_dir.iterdir())
        pack_files = []
        total_pack_bytes = 0
        for child in children:
            info = files.regular(child)
            if child.suffix == ".pack":
                total_pack_bytes += info.st_size
                pack_files.append(child)
        if total_pack_bytes > max_pack_bytes:
            raise Refused("pack_too_large")
        if children and not pack_files:
            raise Refused("invalid_pack")
        if pack_files:
            temp_pack_dir = Path(tempfile.mkdtemp(prefix=".pack-", dir=stage_repo.parent))
            moved: list[Path] = []
            try:
                for p in pack_files:
                    _make_writable(p)
                    dest = temp_pack_dir / p.name
                    os.rename(p, dest)
                    moved.append(dest)
                for leftover in list(pack_dir.iterdir()):
                    _remove_path(leftover)
                for pack_file in moved:
                    if files.regular(pack_file).st_size > max_pack_bytes:
                        raise Refused("pack_too_large")
                    with pack_file.open("rb") as stream:
                        result = subprocess.run(
                            [
                                str(git_exe),
                                "--git-dir",
                                str(stage_repo),
                                "-c",
                                "core.hooksPath=" + os.devnull,
                                "-c",
                                "transfer.fsckObjects=true",
                                "unpack-objects",
                                "--strict",
                                f"--max-input-size={max_pack_bytes}",
                            ],
                            stdin=stream,
                            cwd=stage_repo,
                            env=env,
                            capture_output=True,
                            timeout=120,
                        )
                    if result.returncode != 0:
                        raise Refused("invalid_pack")
            except Refused:
                raise
            except (OSError, ValueError, subprocess.SubprocessError):
                raise Refused("invalid_pack") from None
            finally:
                try:
                    shutil.rmtree(temp_pack_dir, onerror=_remove_readonly)
                    if os.path.lexists(temp_pack_dir):
                        raise Refused("verify_stage", stage=str(temp_pack_dir))
                except (OSError, ValueError, Refused, KeyboardInterrupt):
                    raise Refused("verify_stage", stage=str(temp_pack_dir)) from None

    oid = _extract_wiki_oid(stage_repo)

    for child in list(stage_repo.iterdir()):
        if child.name not in {"HEAD", "config", "objects", "refs"}:
            _remove_path(child)

    refs_dir = stage_repo / "refs"
    refs_dir.mkdir(exist_ok=True)
    for child in list(refs_dir.iterdir()):
        if child.name not in {"heads", "tags"}:
            _remove_path(child)
    heads_dir = refs_dir / "heads"
    tags_dir = refs_dir / "tags"
    heads_dir.mkdir(exist_ok=True)
    tags_dir.mkdir(exist_ok=True)
    for child in list(heads_dir.iterdir()):
        _remove_path(child)
    for child in list(tags_dir.iterdir()):
        _remove_path(child)

    info_dir = objects_dir / "info"
    info_dir.mkdir(exist_ok=True)
    pack_dir.mkdir(exist_ok=True)
    for child in list(info_dir.iterdir()):
        _remove_path(child)
    for child in list(pack_dir.iterdir()):
        _remove_path(child)

    for target_file, payload in (
        (heads_dir / "wiki", f"{oid}\n".encode("ascii")),
        (stage_repo / "HEAD", git.HEAD),
        (stage_repo / "config", git.CONFIG),
    ):
        if os.path.lexists(target_file):
            _make_writable(target_file)
            target_file.unlink()
        target_file.write_bytes(payload)

    verified = git.head(stage_repo)
    if verified != oid:
        raise Refused("invalid_repository")
    return oid


class GitHttpsTransport:
    def __init__(self, *, git_exe: Path | None = None, timeout: int = 120):
        self.git_exe = git_exe
        self.timeout = timeout

    def _remote_url(self, owner: str, repo: str) -> str:
        owner, repo = validate_target(f"{owner}/{repo}")
        return f"https://{GITHUB_HOST}/{owner}/{repo}.git"

    @contextmanager
    def _askpass_script(self, parent_dir: Path, token: str):
        if not isinstance(token, str) or not token or _has_control_or_space(token):
            raise Refused("authentication_failed")
        tmp_dir = Path(tempfile.mkdtemp(prefix=".askpass-", dir=parent_dir))
        try:
            helper_py = tmp_dir / "askpass.py"
            helper_py.write_text(_ASKPASS_PY, encoding="utf-8")
            if os.name == "nt":
                script = tmp_dir / "askpass.cmd"
                script.write_text(
                    "@echo off\r\n"
                    "setlocal DisableDelayedExpansion\r\n"
                    '"%EXO_ASKPASS_PYTHON%" -IBs "%EXO_ASKPASS_SCRIPT%" "%~1"\r\n',
                    encoding="ascii",
                )
            else:
                script = tmp_dir / "askpass.sh"
                script.write_text(
                    "#!/bin/sh\n"
                    'exec "$EXO_ASKPASS_PYTHON" -IBs "$EXO_ASKPASS_SCRIPT" "$1"\n',
                    encoding="utf-8",
                )
                os.chmod(script, 0o700)
            yield script, {
                "EXO_ASKPASS_SECRET": token,
                "EXO_ASKPASS_PYTHON": sys.executable,
                "EXO_ASKPASS_SCRIPT": str(helper_py),
            }
        finally:
            shutil.rmtree(tmp_dir, onerror=_remove_readonly)

    def ls_remote(self, work_dir: Path, owner: str, repo: str, token: str) -> dict[str, str]:
        url = self._remote_url(owner, repo)
        git_exe = self.git_exe or git.find_git(work_dir)
        with self._askpass_script(work_dir, token) as (askpass, extra_env):
            env = isolated_git_env(allow_protocol="https", askpass=askpass)
            env.update(extra_env)
            cmd = [
                str(git_exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "credential.helper=",
                "-c",
                "http.followRedirects=false",
                "ls-remote",
                "--refs",
                "--",
                url,
            ]
            try:
                result = subprocess.run(
                    cmd, cwd=work_dir, env=env, capture_output=True, timeout=self.timeout
                )
            except (OSError, subprocess.SubprocessError):
                raise Refused("ls_remote_failed") from None
        if result.returncode != 0:
            raise Refused("ls_remote_failed")
        try:
            text = result.stdout.decode("utf-8")
        except UnicodeError:
            raise Refused("ls_remote_failed") from None
        refs: dict[str, str] = {}
        for line in text.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t", 1)
            if len(parts) != 2:
                raise Refused("ls_remote_failed")
            oid, ref_name = parts
            if ref_name == "HEAD" or ref_name.endswith("^{}"):
                continue
            if not git.OID.fullmatch(oid) or not ref_name.startswith("refs/"):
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
        url = self._remote_url(owner, repo)
        branch = validate_branch(branch)
        if not isinstance(local_head, str) or not git.OID.fullmatch(local_head):
            raise Refused("invalid_commit")
        git_exe = self.git_exe or git.find_git(stage_repo)
        with self._askpass_script(stage_repo.parent, token) as (askpass, extra_env):
            env = isolated_git_env(allow_protocol="https", askpass=askpass)
            env.update(extra_env)
            cmd = [
                str(git_exe),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "credential.helper=",
                "-c",
                "transfer.fsckObjects=true",
                "-c",
                "http.followRedirects=false",
                "push",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                url,
                f"{local_head}:refs/heads/{branch}",
            ]
            try:
                result = subprocess.run(
                    cmd, cwd=stage_repo, env=env, capture_output=True, timeout=self.timeout
                )
            except (OSError, subprocess.SubprocessError):
                raise Refused("push_failed") from None
        if result.returncode != 0:
            raise Refused("push_failed")

    def fetch_to_loose_repo(
        self,
        stage_repo: Path,
        owner: str,
        repo: str,
        branch: str,
        token: str,
        *,
        max_pack_bytes: int = MAX_PACK_BYTES,
    ) -> str:
        url = self._remote_url(owner, repo)
        branch = validate_branch(branch)
        if type(max_pack_bytes) is not int or max_pack_bytes <= 0:
            raise Refused("invalid_pack")
        stage_repo.mkdir(parents=True, exist_ok=True)
        git_exe = self.git_exe or git.find_git(stage_repo)
        local_env = isolated_git_env(allow_protocol="")
        init_cmd = [
            str(git_exe),
            "-c",
            "core.hooksPath=" + os.devnull,
            "init",
            "--quiet",
            "--bare",
            "--template=",
            "--initial-branch=wiki",
            ".",
        ]
        try:
            init_res = subprocess.run(
                init_cmd, cwd=stage_repo, env=local_env, capture_output=True, timeout=self.timeout
            )
        except (OSError, subprocess.SubprocessError):
            raise Refused("fetch_failed") from None
        if init_res.returncode != 0:
            raise Refused("fetch_failed")

        with self._askpass_script(stage_repo.parent, token) as (askpass, extra_env):
            env = isolated_git_env(allow_protocol="https", askpass=askpass)
            env.update(extra_env)
            fetch_cmd = [
                str(git_exe),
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
                "-c",
                "http.followRedirects=false",
                "-c",
                "transfer.unpackLimit=1",
                "-c",
                "fetch.unpackLimit=1",
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                url,
                f"refs/heads/{branch}:refs/heads/wiki",
            ]
            try:
                fetch_res = subprocess.run(
                    fetch_cmd, cwd=stage_repo, env=env, capture_output=True, timeout=self.timeout
                )
            except (OSError, subprocess.SubprocessError):
                raise Refused("fetch_failed") from None
        if fetch_res.returncode != 0:
            raise Refused("fetch_failed")

        return unpack_and_normalize_bare(
            stage_repo, git_exe=git_exe, env=local_env, max_pack_bytes=max_pack_bytes
        )
