"""Constrain the installed manager to one library, then verify its reply without writing."""
import os
from pathlib import Path
import re

from . import skill_library as library, skill_package as package, skill_versions as versions
from .archive import Refused, encode, sha
from .protocol import EVIDENCE, REQUIRED, failure, request_id
from .release import LIBRARY, verify_installed

DIAGNOSTICS = {
    "invalid_request", "duplicate_option", "absolute_local_path_required", "path_alias",
    "protected_path", "overlap", "destination_exists", "missing_source", "invalid_page",
    "unknown_result_version", "input_changed", "verify_stage", "preview_changed", "credential",
    "invalid_metadata", "path_collision", "unsafe_path", "unreadable_stream", "alternate_stream",
    "too_many_entries", "package_too_large", "invalid_entry", "missing_reference", "lfs_pointer",
    "unknown_version", "initial_save_interrupted", "inside_repository", "unsafe_file",
    "exclusive_rename_unavailable", "stage_changed", "invalid_repository", "git_unavailable",
    "git_failed", "corrupt_object",
}


def request(argv):
    uid = request_id(argv)
    args = list(argv)
    if "--run-id" in args:
        pos = args.index("--run-id")
        del args[pos:pos + 2]
    else:
        args.remove("--run-id=" + uid)
    selected = os.environ.get("EXOCORTEX_SKILL_LIBRARY")
    if not selected:
        raise ValueError("missing library")
    args.extend(["--repo", selected])
    parsed = library.parse(args)
    return parsed, dict(tool=LIBRARY, action=parsed.action, request_sha256=sha(encode(args)))


def execute(home, argv):
    msg = failure("invalid_request", stage="skill_library")
    try:
        msg["run_id"] = request_id(argv)
        if str(home) != os.environ.get("EXOCORTEX_HOME"):
            raise ValueError("missing runtime")
        msg.update(verify_installed(home, LIBRARY, Path(os.environ["EXOCORTEX_SKILL_SOURCE"])))
        args, effective = request(argv)
        result = library.execute(args)
        msg.update(status="ok", exit_code=0, checks={"verified": True}, reason=None,
                   effective_args=effective, result=result)
    except Refused as exc:
        msg["reason"] = exc.report["error"]
        if "path" in exc.report:
            msg["checks"]["path"] = exc.report["path"]
        if msg["reason"] == "verify_repository":
            msg["reason"] += " " + exc.report["state"] + " " + exc.report["version"]
    except (*library.FAILURES, KeyError):
        pass
    return msg


def check_write(args, report):
    original = report.copy()
    status = original.pop("status")
    digest = original.pop("digest")
    if args.action == "save":
        oid = original.pop("version")
        expected = "unchanged" if original["unchanged"] else "saved"
    elif args.action == "record":
        oid = original.pop("record")
        expected = "recorded"
    else:
        expected = "created" if args.action == "draft" else "restored"
    if (status != expected or original["action"] != args.action or original["repo"] != str(args.repo)
            or digest != args.approve or sha(encode(original)) != digest):
        raise ValueError("unapproved result")
    if args.action in ("draft", "restore"):
        item = package.scan(args.dest, report["details"])
        if (str(args.dest) != original["destination"]
                or any(item.manifest[k] != original[k] for k in item.manifest)):
            raise ValueError("unexpected output")
        if args.action == "draft":
            if item.data != {"SKILL.md": args.text.encode()}:
                raise ValueError("unexpected draft")
        else:
            entry = versions.selected(args.repo, versions.head(args.repo), args.name, args.version)
            if args.version != report["version"] or versions.read(args.repo, entry) != item:
                raise ValueError("unexpected restoration")
        return
    head = versions.head(args.repo)
    if args.action == "record":
        entry = next(versions.history(args.repo, head))
        if (head != oid or entry.parent != report["base"] or entry.files
                or any(entry.meta[k] != original[k] or entry.meta[k] != getattr(args, k)
                       for k in library.ARGS["record"])):
            raise ValueError("unexpected record")
        return
    if ((status == "saved" and head != oid)
            or (status == "unchanged" and (head != report["base"] or oid != report["current"]))):
        raise ValueError("unexpected version")
    entry = versions.selected(args.repo, head, report["name"], oid)
    if (original["source"] != str(args.source) or library.details(args) != original["details"]
            or (status == "saved" and entry.parent != report["base"])
            or any(entry.meta[k] != original[k] for k in entry.meta)
            or versions.read(args.repo, entry) != package.scan(args.source, report["details"])):
        raise ValueError("unexpected content")


def check_receipt(msg, installation, argv):
    if not installation or any(not msg[k] or msg[k] != installation[k] for k in EVIDENCE):
        raise ValueError("release identity mismatch")
    if msg["exit_code"] == 1:
        reason = msg["reason"]
        checks = {"stage": "skill_library"}
        if "path" in msg["checks"]:
            try:
                args, _ = request(argv)
                if args.action in library.WRITES:
                    library.plan(args, library.paths(args))
            except Refused as exc:
                if exc.report["error"] == reason and "path" in exc.report:
                    checks["path"] = exc.report["path"]
            except library.FAILURES:
                raise ValueError("unconfirmed failure") from None
        if (set(msg) != REQUIRED or msg["output"] is not None or msg["effective_args"] is not None
                or msg["checks"] != checks
                or (reason not in DIAGNOSTICS and not re.fullmatch(
                    r"verify_repository (?:unknown|present|unchanged) [0-9a-f]{40}", reason))):
            raise ValueError("unexpected failure")
        return
    if (set(msg) != REQUIRED | {"result"} or msg["exit_code"] != 0 or msg["output"] is not None
            or msg["reason"] is not None or set(msg["checks"]) != {"verified"}
            or msg["checks"]["verified"] is not True or not isinstance(msg["result"], dict)):
        raise ValueError("invalid skill library response")
    try:
        args, effective = request(argv)
        if msg["effective_args"] != effective or request_id(argv) != msg["run_id"]:
            raise ValueError("mismatched operation")
        if args.action in library.WRITES and args.approve is not None:
            check_write(args, msg["result"])
        elif encode(library.execute(args)) != encode(msg["result"]):
            raise ValueError("preview or query changed")
    except library.FAILURES:
        raise ValueError("unconfirmed skill library response") from None
