"""Strict JSON contract for real subprocesses. Verification never retries a tool."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import uuid

from .files import sha256


STATUS = {0: "ok", 1: "failed", 3: "limited"}
CLEANUP = "windows-disk-cleanup"
EVIDENCE = ("skill_source", "source_digest", "rendered_digest", "tool_version")
REQUIRED = {"run_id", "status", "exit_code", "output", "checks", "reason",
            "effective_args", "applied_records", *EVIDENCE}


class Unconfirmed(ValueError):
    """The caller may not infer whether the output was already committed."""


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def valid_id(value: str) -> str:
    try:
        token = uuid.UUID(str(value))
    except ValueError:
        raise ValueError("run_id: a caller-generated UUID is required") from None
    if token.version != 4 or value != str(token):
        raise ValueError("run_id: use a fresh canonical UUID4")
    return value


def request_id(argv):
    ids = []
    for index, arg in enumerate(argv):
        if arg == "--run-id" and index + 1 < len(argv):
            ids.append(argv[index + 1])
        elif arg.startswith("--run-id="):
            ids.append(arg.split("=", 1)[1])
    if len(ids) != 1:
        raise ValueError("exactly one --run-id is required")
    return valid_id(ids[0])


def cleanup_action(argv, uid):
    """Bind the requested read-only mode independently of the response."""
    analyze = argv[-1:] == ["--analyze"]
    args = argv[:-1] if analyze else argv
    if args not in (["--run-id", uid], ["--run-id=" + uid]):
        raise ValueError("只读预览仅接受 --run-id 及末尾可选的 --analyze")
    return "analyze" if analyze else "preview"


def strict_json(raw: str):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON field: {key}")
            result[key] = value
        return result

    def invalid(value):
        raise ValueError(f"non-finite number: {value}")

    data = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(data, dict):
        raise ValueError("expected one JSON object")
    return data


def write_message(message):
    payload = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data = payload.encode("utf-8") + b"\n"
    if sys.stdout.buffer.write(data) != len(data):
        raise BrokenPipeError()


def emit(message, code):
    write_message(message)
    raise SystemExit(code)


def failure(reason, *, run_id=None, stage="input"):
    return dict(run_id=run_id, status="failed", exit_code=1, output=None,
                checks={"stage": stage}, reason=str(reason), effective_args=None,
                applied_records=[], **dict.fromkeys(EVIDENCE))


def _count(value):
    return type(value) is int and value > 0


def check_counts(tool, code, checks):
    if tool == "epub-to-pdf":
        total = checks["expected"]
        if (code != 0 or not _count(total) or not _count(checks["completed"])
                or checks["completed"] != total or len(checks["items"]) != total):
            raise ValueError("incomplete reading order")
        previous = 0
        for index, entry in enumerate(checks["items"], 1):
            if (not _count(entry["position"]) or entry["position"] != index
                    or not entry["idref"] or not entry["resource"]
                    or not _count(entry["first_page"]) or entry["first_page"] != previous + 1
                    or not _count(entry["last_page"]) or entry["last_page"] <= previous):
                raise ValueError("invalid or noncontiguous PDF page range")
            previous = entry["last_page"]
        if not _count(checks["pages"]) or previous != checks["pages"]:
            raise ValueError("incomplete page coverage")
    elif tool == "id-photo-sheet":
        placed, requested, capacity = (checks[k] for k in ("placed", "requested", "capacity"))
        if (not all(_count(x) for x in (placed, requested, capacity))
                or placed != min(requested, capacity)
                or type(checks["missing"]) is not int or checks["missing"] != requested - placed
                or code != (3 if requested > placed else 0)):
            raise ValueError("invalid sheet count or status")
    else:
        raise ValueError("unknown tool")


def check_references(msg):
    records = msg["applied_records"]
    args = msg["effective_args"]
    if not isinstance(records, list):
        raise ValueError("expected record references")
    if not args or args.get("tool") != "epub-to-pdf":
        if records:
            raise ValueError("records not applicable to this tool")
        return
    origin = args["width_source"]
    width = args["width"]
    if "argv" in args and args["argv"][-2:] != ["--width", width]:
        raise ValueError("worker width mismatch")
    if origin in ("default", "explicit"):
        if records or (origin == "default" and width != "1000px"):
            raise ValueError("unexpected source for default or explicit width")
        return
    if origin not in ("project", "personal") or len(records) != 1:
        raise ValueError("missing or ambiguous reference")
    row = records[0]
    if (not isinstance(row, dict) or set(row) != {"id", "scope", "source", "topic", "value"}
            or row["scope"] != origin or row["topic"] != "epub-to-pdf.width_px"
            or not _count(row["value"]) or str(row["value"]) + "px" != width
            or not isinstance(row["source"], str) or not row["source"].strip()):
        raise ValueError("invalid record reference")
    valid_id(row["id"])


def _check_page(result, args):
    from .history import PAGE_SIZE, WIDTH, brief
    page, total, items = result["page"], result["total"], result["items"]
    if (set(result) != {"scope", "root", "project_id", "verified", "page", "total", "items"}
            or result["verified"] is not False or not _natural(total)
            or not _count(page) or not _count(args["page"]) or page != args["page"]
            or not isinstance(items, list)
            or len(items) != min(PAGE_SIZE, max(0, total - (page - 1) * PAGE_SIZE))):
        raise ValueError("invalid lookup page")
    order = []
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"topic", "source", "id", "time"}
                or item["topic"] == WIDTH or not datetime.fromisoformat(item["time"]).tzinfo):
            raise ValueError("invalid note metadata")
        topic = brief(item["topic"], 100)
        brief(item["source"], 180)
        order.append((topic.casefold(), topic, valid_id(item["id"])))
    if (order != sorted(order) or len({t for _, t, _ in order}) != len(order)
            or len({uid for _, _, uid in order}) != len(order)):
        raise ValueError("duplicate or unordered notes")


def _check_note_receipt(scope, request, result):
    from .history import note_receipt, read
    current = read(scope, request.topic).describe()
    row = current["record"]
    if (not row or row["type"] != "note" or row["source"] != request.source
            or bool(row["replaces"]) != (request.action == "correct")):
        raise ValueError("unexpected current note")
    expected = note_receipt(current)
    if (expected["change"]["value_sha256"] != request.value_sha256
            or json.dumps(result, sort_keys=True) != json.dumps(expected, sort_keys=True)):
        raise ValueError("streamed note was not confirmed")


def _check_selected_note(scope, request, result):
    from .memory import selected_note
    if result != selected_note(scope, request) or result["verified"] is not False:
        raise ValueError("unconfirmed selected note")


def check_memory_result(msg, tool, argv, home, cwd):
    from .memory import WIDTH, arguments, current_project, effective_args
    from .scope import Store
    result, args = msg["result"], msg["effective_args"]
    if (set(msg) != REQUIRED | {"result"} or msg["reason"] is not None
            or msg["exit_code"] != 0 or msg["output"] is not None or args["tool"] != tool
            or not isinstance(result, dict) or set(msg["checks"]) != {"reread"}
            or msg["checks"]["reread"] is not (tool == "exo-learn")
            or result["scope"] not in ("personal", "project", "shared", "default", "none")
            or (args["scope"] != "visible" and result["scope"] != args["scope"])
            or result.get("topic") != args["topic"]):
        raise ValueError("invalid memory response")
    request = None
    lookup = args["action"] in ("search", "list")
    if argv is not None:
        request = arguments(Arguments(allow_abbrev=False, add_help=False), tool, argv)
        if request.run_id != msg["run_id"] or args != effective_args(tool, request):
            raise ValueError("memory request mismatch")
    guarded = "project_id" in args
    streamed = "value_sha256" in args
    selected = args.get("record_id") is not None
    if selected and (not request or not home or tool != "exo-recall"):
        raise ValueError("missing original selection")
    if streamed and (not request or not home or tool != "exo-learn" or not request.value_stdin):
        raise ValueError("missing original note request")
    if guarded and (not request or not home or result["scope"] != "project"
                    or args["project_id"] not in (None, result["project_id"])):
        raise ValueError("missing or mismatched project request")
    if result["scope"] == "shared":
        from .worktree import shared_scope
        if not request or not home or request.scope != "shared":
            raise ValueError("missing explicit shared request")
        with shared_scope(Store(Path(home)), cwd, request, verify=True) as book:
            if any(result[k] != v for k, v in book.describe().items()):
                raise ValueError("mismatched shared notebook")
            if streamed:
                return _check_note_receipt(book, request, result)
            if selected:
                return _check_selected_note(book, request, result)
    elif result["scope"] == "project":
        valid_id(result["project_id"])
        if not Path(result["root"]).is_absolute():
            raise ValueError("missing project root")
        if request and home:
            store = Store(Path(home))
            project = (current_project(store, request, cwd) if lookup or guarded else
                       store.project(cwd, root=request.root, workspace=request.workspace))
            if not project or any(result[k] != v for k, v in project.describe().items()):
                raise ValueError("mismatched project binding")
    elif result["root"] is not None or result["project_id"] is not None:
        raise ValueError("unexpected project metadata")
    if streamed or selected:
        from .scope import Scope
        scope = project if request.scope == "project" else Scope(Store(Path(home)))
        if selected:
            return _check_selected_note(scope, request, result)
        return _check_note_receipt(scope, request, result)
    if args["action"] in ("feedback", "withdraw-feedback", "review-feedback", "improve-feedback"):
        from . import feedback
        if not guarded:
            raise ValueError("missing feedback request")
        expected = feedback.confirm(project, request) if tool == "exo-learn" else feedback.review(project, request)
        # Check field sets and JSON types too (True == 1 in Python).
        if json.dumps(result, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("unconfirmed feedback")
        return
    if lookup:
        if not request or tool != "exo-recall" or args["topic"] is not None:
            raise ValueError("missing lookup request")
        _check_page(result, args)
        return
    if guarded:
        from .history import brief, read
        # Compare the actual version and contents, not just their shape.
        expected = read(project, brief(request.topic, 100)).describe()
        current = expected["record"]
        if not current:
            raise ValueError("selected record is no longer current")
        if tool == "exo-learn":
            expected.update(change=current, reread=True)
        if result != expected or result["verified"] is not False:
            raise ValueError("unconfirmed project note")
    if tool == "exo-learn":
        if result["reread"] is not True or result["scope"] != args["scope"]:
            raise ValueError("memory write not confirmed")
        if args["action"] in ("join", "leave"):
            if (args["scope"] != "shared" or set(result) != {"scope", "root", "project_id", "member", "reread"}
                    or result["member"] is not (args["action"] == "join")):
                raise ValueError("invalid membership confirmation")
        elif args["action"] == "bind":
            if args["scope"] != "project" or set(result) != {"scope", "root", "project_id", "reread"}:
                raise ValueError("invalid binding")
        else:
            entry = result["change"]
            valid_id(entry["id"])
            if (entry["topic"] != args["topic"] or entry["scope"] != args["scope"]
                    or entry["project_id"] != result["project_id"] or not entry["source"]
                    or entry["value"] != result["value"]
                    or entry["status"] != ("withdrawal" if args["action"] == "withdraw" else "active")
                    or bool(entry["replaces"]) != (args["action"] != "save")
                    or result["record"] != (None if args["action"] == "withdraw" else entry)):
                raise ValueError("memory change mismatch")
            if request:
                value = request.value
                if request.topic == WIDTH and value is not None:
                    value = int(value)
                if entry["value"] != value or entry["source"] != request.source:
                    raise ValueError("saved content mismatch")
    else:
        if args["action"] != "read" or result["verified"] is not False:
            raise ValueError("unsupported source verification")
        if request and tool == "exo-recall" and request.history != ("history" in result) and result["scope"] in (
                "project", "personal", "shared"):
            raise ValueError("history request mismatch")
        if "history" in result:
            from .history import ABSENT, validate
            rows = result["history"]
            if result["version"] == ABSENT:
                if rows != []:
                    raise ValueError("unexpected history")
            else:
                if not re.fullmatch("[0-9a-f]{64}", result["version"]):
                    raise ValueError("invalid history version")
                validate(result["scope"], result["project_id"], result["topic"], rows)
            active = [r for r in rows if r["status"] == "active"]
            if (any(r["value"] != result["value"] for r in active)
                    or result["record"] != (active[-1] if active else None)):
                raise ValueError("current record disagrees with history")
        if tool in ("exo-review", "exo-improve"):
            if (result["read_only"] is not True or not result["current_checks"] or not result["unverified"]
                    or (tool == "exo-improve" and result["candidate"]["published"] is not False)):
                raise ValueError("unconfirmed review")
        if result["record"] is not None:
            record = result["record"]
            valid_id(record["id"])
            if record["status"] != "active" or any(
                    record[k] != result[k] for k in ("value", "topic", "scope", "project_id")):
                raise ValueError("memory read mismatch")
        elif result["scope"] != "default" and result["value"] is not None:
            raise ValueError("value without a current record")


def _natural(value):
    return type(value) is int and value >= 0


def _skips(skipped, reasons):
    return (isinstance(skipped, dict) and skipped.keys() <= reasons.keys()
            and all(_count(count) for count in skipped.values()))


def _check_categories(checks, labels, reasons, limits, field):
    groups = checks["categories"]
    if (not isinstance(groups, dict) or groups.keys() != labels.keys()
            or not _natural(checks["files"]) or not _natural(checks[field])):
        raise ValueError("invalid preview totals")
    files = size = 0
    limited = False
    for row in groups.values():
        if (not isinstance(row, dict) or set(row) != {"files", field, "skipped"}
                or not _natural(row["files"]) or not _natural(row[field])
                or (not row["files"] and row[field]) or not _skips(row["skipped"], reasons)):
            raise ValueError("invalid preview category")
        limited |= bool(row["skipped"].keys() & limits)
        files += row["files"]
        size += row[field]
    if checks["files"] != files or checks[field] != size:
        raise ValueError("inconsistent preview totals")
    return limited


def _check_analysis(checks, args):
    from windows_disk_cleanup import nvidia, usage

    if (args != dict(tool=CLEANUP, action="analyze", drive="C", days=180, keep=2)
            or type(args["days"]) is not int or type(args["keep"]) is not int
            or set(checks) != {"categories", "read_only", "deleted", "files", "allocated_bytes",
                               "duplicates", "capacity_bytes", "free_bytes", "nvidia"}
            or not _count(checks["capacity_bytes"]) or not _natural(checks["free_bytes"])
            or checks["free_bytes"] > checks["capacity_bytes"] or not _natural(checks["duplicates"])
            or (not checks["files"] and checks["duplicates"])):
        raise ValueError("invalid usage analysis")
    limited = _check_categories(checks, usage.LABELS, usage.REASONS,
                                usage.REASONS.keys(), "allocated_bytes")
    row = checks["nvidia"]
    if (not isinstance(row, dict) or set(row) != {"groups", "files", "bytes", "skipped", "blocked"}
            or not all(_natural(row[k]) for k in ("groups", "files", "bytes"))
            or not _skips(row["skipped"], nvidia.REASONS)
            or row["groups"] != row["files"] + sum(row["skipped"].values())
            or row["bytes"] < row["files"] or (not row["files"] and row["bytes"])
            or ((row["files"] or "recent" in row["skipped"]) and row["skipped"].get("retained", 0) < 2)
            or (row["blocked"] is not None and row["blocked"] not in nvidia.BLOCKS)
            or (row["blocked"] in ("running", "process_unknown") and not row["files"])
            or (row["blocked"] in ("unsafe_root", "unavailable_root") and row["groups"])):
        raise ValueError("invalid installer estimate")
    return bool(limited or row["blocked"] or nvidia.LIMITS.intersection(row["skipped"])), usage.PARTIAL


def _check_ordinary(checks, args):
    from windows_disk_cleanup.scan import LABELS, LIMITS, PARTIAL, REASONS

    if (args != dict(tool=CLEANUP, action="preview", drive="C", days=7)
            or type(args["days"]) is not int
            or set(checks) != {"categories", "read_only", "deleted", "files", "bytes"}):
        raise ValueError("invalid ordinary preview")
    limited = _check_categories(checks, LABELS, REASONS, LIMITS, "bytes")
    for name, row in checks["categories"].items():
        skipped = row["skipped"]
        if ((name != "temp" and "recent" in skipped)
                or (skipped.keys() & {"running", "process_unknown"}
                    and (name == "temp" or row["files"] or sum(skipped.values()) != 1))):
            raise ValueError("invalid preview limitation")
    return limited, PARTIAL


def check_preview(msg, action="preview"):
    """Accept a fixed aggregate, never paths or a response from a different mode."""
    checks, args = msg["checks"], msg["effective_args"]
    if (set(msg) != REQUIRED or msg["output"] is not None or msg["applied_records"] != []
            or action not in ("preview", "analyze") or args["action"] != action
            or checks["read_only"] is not True or not _natural(checks["deleted"]) or checks["deleted"]):
        raise ValueError("invalid read-only preview")
    validate = _check_analysis if action == "analyze" else _check_ordinary
    limited, partial = validate(checks, args)
    if msg["exit_code"] != (3 if limited else 0) or msg["reason"] != (partial if limited else None):
        raise ValueError("inconsistent preview status")


def check_result(expected, code, raw, *, installation=None, tool=None, action="preview",
                 argv=None, home=None, cwd=None, wiki_delivery=None):
    """Caller supplies its own id and the actual exit code, never recovered from JSON."""
    try:
        valid_id(expected)
        msg = strict_json(raw)
        if (not REQUIRED.issubset(msg) or msg["run_id"] != expected or type(code) is not int
                or type(msg["exit_code"]) is not int or code != msg["exit_code"]
                or code not in STATUS or msg["status"] != STATUS[code]
                or not isinstance(msg["checks"], dict)
                or (msg["effective_args"] is not None and not isinstance(msg["effective_args"], dict))):
            raise ValueError("missing fields or mismatched id, status or exit code")
        check_references(msg)
        from .release import LIBRARY, MEMORY_SKILLS, WIKI
        if tool == LIBRARY:
            from .skill_client import check_receipt
            check_receipt(msg, installation, argv)
            return msg
        if tool == WIKI:
            from .wiki import check_receipt
            verified = check_receipt(msg, installation, argv, home, cwd or Path.cwd())
            if wiki_delivery is not None:
                wiki_delivery(msg, *verified)
            return msg
        if code == 1:
            if msg["output"] is not None or not msg["reason"] or not msg["checks"].get("stage"):
                raise ValueError("inconsistent failure")
            if tool in MEMORY_SKILLS and (set(msg) != REQUIRED or msg["effective_args"] is not None):
                raise ValueError("invalid memory failure")
            if tool == CLEANUP and (set(msg) != REQUIRED or set(msg["checks"]) != {"stage"}
                                    or msg["effective_args"] is not None):
                raise ValueError("invalid preview failure")
            return msg
        if installation is not None and any(not msg[k] or msg[k] != installation[k] for k in EVIDENCE):
            raise ValueError("release identity mismatch")
        if tool in MEMORY_SKILLS:
            if installation is None and {"project_id", "record_id", "value_sha256"}.intersection(msg["effective_args"]):
                raise ValueError("missing installation evidence")
            check_memory_result(msg, tool, argv, home, cwd or Path.cwd())
            return msg
        if tool is not None and msg["effective_args"]["tool"] != tool:
            raise ValueError("tool name mismatch")
        if msg["effective_args"]["tool"] == CLEANUP:
            check_preview(msg, action)
            return msg
        if code == 3 and not msg["reason"]:
            raise ValueError("missing limitation")
        check_counts(msg["effective_args"]["tool"], code, msg["checks"])
        path = Path(msg["output"])
        if (not path.is_absolute() or not path.is_file() or path.is_symlink()
                or not re.fullmatch(r"[0-9a-f]{64}", msg["checks"]["sha256"])
                or sha256(path) != msg["checks"]["sha256"]):
            raise ValueError("artifact missing or digest differs")
        return msg
    except (KeyError, TypeError, ValueError, OSError, OverflowError, RecursionError) as exc:
        raise Unconfirmed("结果待核实，请勿交付或自动重试覆盖。") from exc
