"""Maintainer-only one-way GitHub Wiki backup (push) and commit restore. Both actions preview by default."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "tools"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from exo.files import _publish_new, directory_lock, staged_file
from exo.protocol import Arguments, emit
from exo.release import check_plain
from exo.storage import directory_id
from adapters import (
    wiki_github_remote as remote,
    wiki_version_files as files,
    wiki_version_git as git,
    wiki_versions as versions,
)
from adapters.wiki_version_files import Refused, binding, diagnostics, encode, sha

_COMMIT_RE = re.compile(
    rb"tree ([0-9a-f]{40})\n(?:parent ([0-9a-f]{40})\n)?"
    rb"author [^\n]+\ncommitter [^\n]+\n\n.*",
    re.S,
)
_PROTECTED_ENV_KEYS = (
    "EXOCORTEX_STATE_DIR",
    "EXOCORTEX_MEMORY_DIR",
    "EXO_WIKI_SNAPSHOTS",
    "GBRAIN_HOME",
    "GBRAIN_DIR",
    "EXOCORTEX_HOME",
)
_PUBLIC_REMOTE_KEYS = (
    "host",
    "repo_id",
    "full_name",
    "owner_login",
    "owner_type",
    "visibility",
    "is_fork",
    "archived",
    "authenticated_user",
    "collaborators",
    "teams",
)
_METADATA_CHANGED_ERRORS = frozenset({
    "visibility_forbidden",
    "fork_forbidden",
    "archived_repo_forbidden",
    "repo_id_mismatch",
    "account_mismatch",
    "personal_owner_forbidden_for_company",
    "org_owner_forbidden_for_personal",
    "invalid_owner_type",
    "owner_mismatch",
    "unexpected_collaborator",
    "unexpected_team",
})


def _public_remote(audit: dict) -> dict:
    return {key: audit[key] for key in _PUBLIC_REMOTE_KEYS}


def parse(argv):
    parser = Arguments(allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)

    push = actions.add_parser("push", allow_abbrev=False)
    push.add_argument("--repo", type=Path, required=True)
    push.add_argument("--accept-warnings", action="store_true")

    restore = actions.add_parser("restore", allow_abbrev=False)
    restore.add_argument("--commit", required=True)
    restore.add_argument("--dest", type=Path, required=True)
    restore.add_argument("--allowlist-out", type=Path, default=None)

    for action in (push, restore):
        action.add_argument("--source", required=True)
        action.add_argument("--classification", required=True)
        action.add_argument("--target", required=True)
        action.add_argument("--branch", required=True)
        action.add_argument("--policy", type=Path, default=None)
        action.add_argument("--approve", default=None)

    options = [arg.split("=", 1)[0] for arg in argv if isinstance(arg, str) and arg.startswith("--")]
    if len(options) != len(set(options)):
        raise Refused("duplicate_option")

    args = parser.parse_args(argv)
    if (
        args.source == "default"
        or not files.wiki._SOURCE_RE.fullmatch(args.source)
        or files.wiki._CREDENTIAL_TOKEN_RE.search(args.source)
        or remote.EXTRA_TOKEN_RE.search(args.source)
    ):
        raise Refused("invalid_source")
    if args.classification not in remote.TOKEN_ENV:
        raise Refused("invalid_classification")
    args.owner, args.remote_repo = remote.validate_target(args.target)
    args.branch = remote.validate_branch(args.branch)
    if args.action == "restore" and not git.OID.fullmatch(args.commit):
        raise Refused("full_commit_required")
    return args


def _check_isolated(paths: tuple[Path, ...], environ: dict | None = None) -> None:
    files.isolated(*paths)
    if environ is not None:
        extra_protected = [
            Path(environ[key]).absolute()
            for key in _PROTECTED_ENV_KEYS
            if environ.get(key)
        ]
        for path in paths:
            if any(path.is_relative_to(other) or other.is_relative_to(path) for other in extra_protected):
                raise Refused("overlap")


@contextmanager
def _temp_dir(parent: Path, prefix: str):
    stage = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    identity = None

    def check_stage():
        files.local(stage)
        if identity is None or directory_id(stage) != identity:
            raise Refused("stage_changed")

    try:
        identity = directory_id(stage)
        yield stage
    finally:
        try:
            check_stage()
            shutil.rmtree(stage, onerror=versions.remove_readonly)
        except (OSError, ValueError, Refused, KeyboardInterrupt):
            raise Refused("verify_stage", stage=str(stage)) from None


def push_locations(args, environ: dict | None = None) -> tuple[dict, str]:
    repo = args.repo
    isolated_paths = (repo, args.policy) if args.policy is not None else (repo,)
    _check_isolated(isolated_paths, environ)
    files.local(repo)
    files.outside_checkout(repo)
    if files.path_too_long(repo / "objects" / "00" / ("0" * 38)):
        raise Refused("repository_path_too_long")
    if not repo.exists():
        raise Refused("missing_repository")
    check_plain(repo)
    if not repo.is_dir():
        raise Refused("invalid_repository")
    try:
        local_head = git.head(repo)
    except (FileNotFoundError, NotADirectoryError):
        raise Refused("invalid_repository") from None
    return binding(repo), local_head


def _commit_chain(repo: Path, local_head: str) -> list[str]:
    chain: list[str] = []
    seen: set[str] = set()
    oid: str | None = local_head
    while oid:
        if oid in seen:
            raise Refused("invalid_repository")
        seen.add(oid)
        commit = git.read_object(repo, oid, b"commit", 4096)
        header = _COMMIT_RE.fullmatch(commit)
        git.require(header)
        chain.append(oid)
        oid = header[2].decode("ascii") if header[2] else None
    chain.reverse()
    return chain


def _scan_commit(repo: Path, local_head: str, oid: str, source: str) -> tuple[dict | None, list[dict]]:
    issues: list[dict] = []
    try:
        version, data = git.read_version(repo, local_head, oid, source, metadata_only=False)
    except Refused as exc:
        if exc.report.get("error") == "blocked" and isinstance(exc.report.get("issues"), list):
            for item in exc.report["issues"]:
                issues.append(
                    {
                        "commit": oid,
                        "path": item["path"],
                        "code": item["code"],
                        "count": item["count"],
                    }
                )
            return None, issues
        raise

    for name in data:
        if remote.EXTRA_TOKEN_RE.search(name):
            raise Refused("unsafe_path")

    try:
        checked = files.manifest(source, version["binding"], data, saving=True)
    except Refused as exc:
        if exc.report.get("error") == "blocked" and isinstance(exc.report.get("issues"), list):
            for item in exc.report["issues"]:
                issues.append(
                    {
                        "commit": oid,
                        "path": item["path"],
                        "code": item["code"],
                        "count": item["count"],
                    }
                )
        else:
            raise
    else:
        if checked != version:
            raise Refused("invalid_repository")

    extra_counts = Counter()
    for name, raw in data.items():
        if files.kind(name) != "markdown":
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            continue
        hits = len(remote.EXTRA_TOKEN_RE.findall(text))
        if hits:
            extra_counts[name, "github_token"] += hits
    for item in diagnostics(extra_counts):
        issues.append(
            {
                "commit": oid,
                "path": item["path"],
                "code": item["code"],
                "count": item["count"],
            }
        )
    return version, issues


def inspect_history(repo: Path, local_head: str, remote_head: str | None, source: str) -> dict:
    chain = _commit_chain(repo, local_head)
    if remote_head is not None:
        if remote_head not in chain:
            raise Refused("remote_diverged")
        commits_to_push = chain[chain.index(remote_head) + 1 :]
    else:
        commits_to_push = list(chain)

    commits_to_scan = commits_to_push if commits_to_push else [local_head]
    versions_by_oid: dict[str, dict] = {}
    all_issues: list[dict] = []
    for oid in commits_to_scan:
        version, commit_issues = _scan_commit(repo, local_head, oid, source)
        if commit_issues:
            all_issues.extend(commit_issues)
        if version is not None:
            versions_by_oid[oid] = version

    if all_issues:
        raise Refused("history_blocked", issues=all_issues)

    local_version = versions_by_oid[local_head]
    local_files = {entry["path"]: entry for entry in local_version["files"]}
    local_paths = set(local_files)

    if remote_head is not None:
        if remote_head == local_head:
            remote_version = local_version
        else:
            remote_version, _ = git.read_version(repo, local_head, remote_head, source, metadata_only=True)
        remote_files = {entry["path"]: entry for entry in remote_version["files"]}
        removed = sorted(set(remote_files) - local_paths)
        if removed:
            raise Refused("delete_propagation_blocked", removed=removed)
    else:
        remote_files = {}

    history_paths: set[str] = set()
    for oid in commits_to_push:
        history_paths.update(entry["path"] for entry in versions_by_oid[oid]["files"])
    history_only = sorted(history_paths - local_paths)
    if history_only:
        raise Refused("removed_files_in_history", paths=history_only)

    changes = {"added": [], "changed": [], "unchanged": [], "removed": []}
    for entry in local_version["files"]:
        path = entry["path"]
        if path not in remote_files:
            changes["added"].append(path)
        elif entry != remote_files[path]:
            changes["changed"].append(path)
        else:
            changes["unchanged"].append(path)

    warning_counts = Counter()
    for oid in commits_to_scan:
        for item in versions_by_oid[oid]["warnings"]:
            warning_counts[item["path"], item["code"]] += item["count"]

    return {
        "commits_to_push": commits_to_push,
        "local_version": local_version,
        "history_audit": [{"commit": oid, "version": versions_by_oid[oid]} for oid in commits_to_scan],
        "changes": changes,
        "warnings": diagnostics(warning_counts),
    }


def plan_push(args, *, metadata_client, transport, environ: dict | None):
    repo_binding, local_head = push_locations(args, environ)
    policy = remote.load_policy(
        args.policy,
        classification=args.classification,
        owner=args.owner,
        repo=args.remote_repo,
        branch=args.branch,
        isolated_with=(args.repo,),
    )
    if args.policy is not None:
        _check_isolated((args.policy,), environ)
    token = remote.resolve_token(args.classification, environ)

    client = metadata_client if metadata_client is not None else remote.GitHubApiClient()
    git_transport = transport if transport is not None else remote.GitHttpsTransport()

    audit = remote.audit_remote(
        client,
        classification=args.classification,
        owner=args.owner,
        repo=args.remote_repo,
        branch=args.branch,
        policy=policy,
        token=token,
    )
    live_refs = git_transport.ls_remote(args.repo.parent, args.owner, args.remote_repo, token)
    if live_refs != audit["refs"]:
        raise Refused("remote_changed")

    remote_head = audit["remote_head"]
    if remote_head is None and audit["refs"]:
        raise Refused("remote_not_clean")

    history_info = inspect_history(args.repo, local_head, remote_head, args.source)
    local_version = history_info["local_version"]
    if args.policy is not None:
        _check_not_original_directory(local_version["binding"], args.policy)

    report = {
        "ok": True,
        "action": "push",
        "status": "preview",
        "source": args.source,
        "repo": str(args.repo),
        "classification": args.classification,
        "target": f"{args.owner}/{args.remote_repo}",
        "branch": args.branch,
        "local_head": local_head,
        "remote_head": remote_head,
        "commits_to_push": history_info["commits_to_push"],
        "changes": history_info["changes"],
        "files": local_version["files"],
        "count": len(local_version["files"]),
        "warnings": history_info["warnings"],
        "remote": audit,
        "policy": policy,
    }
    report["digest"] = sha(
        encode(
            [
                {"rules": 1},
                report,
                repo_binding,
                policy,
                audit,
                local_version,
                history_info["history_audit"],
            ]
        )
    )
    ctx = {
        "repo_binding": repo_binding,
        "local_head": local_head,
        "remote_head": remote_head,
        "old_refs": dict(audit["refs"]),
        "policy": policy,
        "token": token,
        "client": client,
        "transport": git_transport,
    }
    return report, ctx


def execute_push(args, *, metadata_client, transport, environ: dict | None):
    push_locations(args, environ)
    with directory_lock(args.repo.parent):
        report, ctx = plan_push(
            args,
            metadata_client=metadata_client,
            transport=transport,
            environ=environ,
        )
        if args.approve != report.pop("digest"):
            raise Refused("preview_changed")
        if args.accept_warnings != bool(report["warnings"]):
            raise Refused(
                "accept_warnings_required" if report["warnings"] else "remove_accept_warnings"
            )
        local_head = ctx["local_head"]
        old_remote_head = ctx["remote_head"]
        if push_locations(args, environ) != (ctx["repo_binding"], local_head):
            raise Refused("preview_changed")

        commits_to_push = report["commits_to_push"]
        if not commits_to_push:
            report.update(status="unchanged", commit=local_head, pushed_commits=0)
            return report

        git_transport = ctx["transport"]
        token = ctx["token"]
        push_exc: BaseException | None = None

        with _temp_dir(args.repo.parent, ".wiki-push-") as stage_repo:
            shutil.copytree(args.repo, stage_repo, dirs_exist_ok=True, symlinks=True)
            if (
                git.head(stage_repo) != local_head
                or push_locations(args, environ) != (ctx["repo_binding"], local_head)
            ):
                raise Refused("preview_changed")
            try:
                git_transport.push_fast_forward(
                    stage_repo,
                    args.owner,
                    args.remote_repo,
                    args.branch,
                    local_head,
                    token,
                )
            except (Refused, OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
                push_exc = exc

        target_ref = f"refs/heads/{args.branch}"
        expected_refs = dict(ctx["old_refs"])
        expected_refs[target_ref] = local_head
        state = "unknown"
        post_refs: dict[str, str] | None = None
        try:
            post_refs = git_transport.ls_remote(args.repo.parent, args.owner, args.remote_repo, token)
            post_head = post_refs.get(target_ref)
            if post_refs == expected_refs:
                state = "present"
            elif post_head == local_head:
                state = "refs_changed"
            elif post_head == old_remote_head:
                state = "unchanged"
            else:
                state = "diverged"
        except (Refused, OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
            state = "unknown"

        if push_exc is not None:
            raise Refused("verify_remote", commit=local_head, state=state) from None
        if post_refs is None:
            raise Refused("verify_remote", commit=local_head, state="unknown")
        if post_refs != expected_refs:
            raise Refused(
                "verify_remote",
                commit=local_head,
                state="refs_changed" if post_refs.get(target_ref) == local_head else "diverged",
            )

        try:
            post_audit = remote.audit_remote(
                ctx["client"],
                classification=args.classification,
                owner=args.owner,
                repo=args.remote_repo,
                branch=args.branch,
                policy=ctx["policy"],
                token=token,
            )
        except Refused as exc:
            audit_state = (
                "metadata_changed"
                if exc.report.get("error") in _METADATA_CHANGED_ERRORS
                else "unknown"
            )
            raise Refused("verify_remote", commit=local_head, state=audit_state) from None
        except (OSError, ValueError, KeyboardInterrupt):
            raise Refused("verify_remote", commit=local_head, state="unknown") from None

        if (
            _public_remote(post_audit) != _public_remote(report["remote"])
            or post_audit["refs"] != expected_refs
        ):
            raise Refused("verify_remote", commit=local_head, state="metadata_changed")

        report.update(status="pushed", commit=local_head, pushed_commits=len(commits_to_push))
        return report


def _allowlist_binding(allowlist_out: Path) -> dict:
    return {
        "path": sha(allowlist_out.as_posix().encode()),
        "parent": binding(allowlist_out.parent),
    }


def restore_locations(args, environ: dict | None = None) -> tuple[dict, dict | None]:
    dest = args.dest
    allowlist_out = args.allowlist_out
    isolated_paths = tuple(p for p in (dest, allowlist_out, args.policy) if p is not None)
    _check_isolated(isolated_paths, environ)

    files.local(dest)
    files.outside_checkout(dest)
    if not dest.exists():
        raise Refused("missing_destination")
    check_plain(dest)
    if not dest.is_dir():
        raise Refused("invalid_destination")
    if any(dest.iterdir()):
        raise Refused("destination_not_empty")
    dest_binding = binding(dest)

    allowlist_bind = None
    if allowlist_out is not None:
        files.local(allowlist_out)
        files.outside_checkout(allowlist_out)
        if files.path_too_long(allowlist_out):
            raise Refused("path_too_long")
        if not allowlist_out.parent.exists():
            raise Refused("missing_allowlist_parent")
        check_plain(allowlist_out.parent)
        if not allowlist_out.parent.is_dir():
            raise Refused("invalid_allowlist_out")
        if os.path.lexists(allowlist_out):
            raise Refused("allowlist_exists")
        allowlist_bind = _allowlist_binding(allowlist_out)

    return dest_binding, allowlist_bind


def _path_matches_owner(owner: dict, path: Path) -> bool:
    if sha(path.as_posix().encode()) == owner["path"]:
        return True
    if path.is_dir():
        here = binding(path)
        if here["path"] == owner["path"] or here["identity"] == owner["identity"]:
            return True
    return False


def _check_not_original_directory(owner: dict, *paths: Path | None) -> None:
    seen: set[Path] = set()
    for target in paths:
        if target is None:
            continue
        for candidate in (target, *target.parents):
            if candidate in seen:
                continue
            seen.add(candidate)
            if _path_matches_owner(owner, candidate):
                raise Refused("original_directory")


def plan_restore(args, *, metadata_client, transport, environ: dict | None):
    loc_bindings = restore_locations(args, environ)
    dest_binding, allowlist_bind = loc_bindings
    isolated_with = (args.dest, args.allowlist_out) if args.allowlist_out is not None else (args.dest,)
    policy = remote.load_policy(
        args.policy,
        classification=args.classification,
        owner=args.owner,
        repo=args.remote_repo,
        branch=args.branch,
        isolated_with=isolated_with,
    )
    if args.policy is not None:
        _check_isolated((args.policy,), environ)
    token = remote.resolve_token(args.classification, environ)

    client = metadata_client if metadata_client is not None else remote.GitHubApiClient()
    git_transport = transport if transport is not None else remote.GitHttpsTransport()

    audit = remote.audit_remote(
        client,
        classification=args.classification,
        owner=args.owner,
        repo=args.remote_repo,
        branch=args.branch,
        policy=policy,
        token=token,
    )
    remote_head = audit["remote_head"]
    if not remote_head:
        raise Refused("missing_remote_branch")

    with _temp_dir(args.dest.parent, ".wiki-fetch-") as fetch_repo:
        fetched_oid = git_transport.fetch_to_loose_repo(
            fetch_repo,
            args.owner,
            args.remote_repo,
            args.branch,
            token,
        )
        if fetched_oid != remote_head:
            raise Refused("remote_changed")
        version, data = git.read_version(
            fetch_repo,
            fetched_oid,
            args.commit,
            args.source,
            metadata_only=False,
        )

    _check_not_original_directory(version["binding"], args.dest, args.allowlist_out, args.policy)

    destination = args.dest / args.commit
    issues = [
        dict(path=name, code="path_too_long", count=1)
        for name in sorted(data)
        if files.path_too_long(destination / name)
    ]
    if issues:
        raise Refused("path_too_long", issues=issues)

    markdown_files = sorted(name for name in data if files.kind(name) == "markdown")
    report = {
        "ok": True,
        "action": "restore",
        "status": "preview",
        "source": args.source,
        "classification": args.classification,
        "target": f"{args.owner}/{args.remote_repo}",
        "branch": args.branch,
        "remote_head": remote_head,
        "commit": args.commit,
        "destination": str(destination),
        "allowlist_out": str(args.allowlist_out) if args.allowlist_out is not None else None,
        "markdown_files": markdown_files,
        "files": version["files"],
        "count": len(data),
        "warnings": version["warnings"],
        "remote": audit,
        "policy": policy,
    }
    report["digest"] = sha(
        encode(
            [
                {"rules": 1},
                report,
                dest_binding,
                allowlist_bind,
                policy,
                audit,
                version,
            ]
        )
    )
    return report, version, data, loc_bindings


def _populate_and_verify_stage(stage: Path, args, version: dict, data: dict[str, bytes], loc_bindings, environ):
    for name, raw in data.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)
    restored = files.load(stage, list(data), files.V1_LIMITS, files.read_local)
    if files.manifest(args.source, version["binding"], restored) != version:
        raise Refused("restore_verification")
    versions.check_output(stage, git.nested(data))
    if restore_locations(args, environ) != loc_bindings:
        raise Refused("destination_changed")


def _publish_allowlist(al_stage: Path, allowlist_out: Path, expected_binding: dict) -> None:
    check_plain(allowlist_out.parent)
    if not allowlist_out.parent.is_dir() or _allowlist_binding(allowlist_out) != expected_binding:
        raise Refused("destination_changed")
    if os.path.lexists(allowlist_out):
        raise Refused("allowlist_exists")
    try:
        _publish_new(al_stage, allowlist_out)
    except FileExistsError:
        raise Refused("allowlist_exists") from None


def deliver_restore(args, report, version, data, loc_bindings, environ: dict | None = None):
    destination = Path(report["destination"])
    allowlist_out = args.allowlist_out
    if allowlist_out is not None:
        payload = ("\n".join(report["markdown_files"]) + "\n").encode("utf-8")
        with staged_file(allowlist_out) as al_stage:
            al_stage.write_bytes(payload)
            if files.regular(al_stage).st_size != len(payload) or al_stage.read_bytes() != payload:
                raise Refused("allowlist_write_failed")
            stage_id = None
            with versions.staging(args.dest.parent, destination) as stage:
                stage_id = directory_id(stage)
                _populate_and_verify_stage(stage, args, version, data, loc_bindings, environ)
            try:
                _publish_allowlist(al_stage, allowlist_out, loc_bindings[1])
            except (OSError, ValueError, Refused, KeyboardInterrupt):
                try:
                    files.local(destination)
                    check_plain(destination)
                    if not destination.is_dir() or directory_id(destination) != stage_id:
                        raise Refused("verify_stage", stage=str(destination))
                    shutil.rmtree(destination, onerror=versions.remove_readonly)
                    if os.path.lexists(destination):
                        raise Refused("verify_stage", stage=str(destination))
                except (OSError, ValueError, Refused, KeyboardInterrupt):
                    raise Refused("verify_stage", stage=str(destination)) from None
                raise
    else:
        with versions.staging(args.dest.parent, destination) as stage:
            _populate_and_verify_stage(stage, args, version, data, loc_bindings, environ)
    report["status"] = "restored"


def execute_restore(args, *, metadata_client, transport, environ: dict | None):
    restore_locations(args, environ)
    lock_dirs = [args.dest]
    if args.allowlist_out is not None and args.allowlist_out.parent != args.dest:
        lock_dirs.append(args.allowlist_out.parent)
    lock_dirs.sort(key=lambda p: str(p))
    with ExitStack() as stack:
        for lock_dir in lock_dirs:
            stack.enter_context(directory_lock(lock_dir))
        report, version, data, loc_bindings = plan_restore(
            args,
            metadata_client=metadata_client,
            transport=transport,
            environ=environ,
        )
        if args.approve != report.pop("digest"):
            raise Refused("preview_changed")
        deliver_restore(args, report, version, data, loc_bindings, environ)
        return report


def run(argv, *, metadata_client=None, transport=None, environ=None) -> dict:
    args = parse(argv)
    if args.approve is None:
        if getattr(args, "accept_warnings", False):
            raise Refused("approval_required")
        if args.action == "push":
            return plan_push(
                args,
                metadata_client=metadata_client,
                transport=transport,
                environ=environ,
            )[0]
        return plan_restore(
            args,
            metadata_client=metadata_client,
            transport=transport,
            environ=environ,
        )[0]
    if args.action == "push":
        return execute_push(
            args,
            metadata_client=metadata_client,
            transport=transport,
            environ=environ,
        )
    return execute_restore(
        args,
        metadata_client=metadata_client,
        transport=transport,
        environ=environ,
    )


def main(argv) -> None:
    try:
        result = run(argv)
    except Refused as exc:
        result = dict(ok=False, **exc.report)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError, KeyboardInterrupt):
        result = dict(ok=False, error="invalid_input")
    if not result["ok"]:
        result["action"] = argv[0] if argv and argv[0] in ("push", "restore") else None
    emit(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
