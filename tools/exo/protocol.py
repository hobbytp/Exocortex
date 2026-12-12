"""Strict JSON contract for real subprocesses. Verification never retries a tool."""
from __future__ import annotations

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


def emit(message, code):
    payload = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    sys.stdout.buffer.write(payload.encode("utf-8") + b"\n")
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


def check_memory_result(msg, tool):
    result, args = msg["result"], msg["effective_args"]
    if (msg["exit_code"] != 0 or msg["output"] is not None or args["tool"] != tool
            or result["scope"] not in ("personal", "project", "default", "none")
            or result.get("topic") != args["topic"]):
        raise ValueError("invalid memory response")
    if result["scope"] == "project":
        valid_id(result["project_id"])
    if tool == "exo-learn":
        if (msg["checks"]["reread"] is not True or result["reread"] is not True
                or result["scope"] != args["scope"]):
            raise ValueError("memory write not confirmed")
        if args["action"] != "bind":
            entry = result["change"]
            valid_id(entry["id"])
            if (entry["topic"] != args["topic"] or entry["scope"] != args["scope"]
                    or entry["project_id"] != result["project_id"] or not entry["source"]
                    or entry["value"] != result["value"]):
                raise ValueError("memory change mismatch")
    else:
        if result["verified"] is not False:
            raise ValueError("unsupported source verification")
        if tool in ("exo-review", "exo-improve"):
            if (result["read_only"] is not True or not result["current_checks"] or not result["unverified"]
                    or (tool == "exo-improve" and result["candidate"]["published"] is not False)):
                raise ValueError("unconfirmed review")
        if result["record"] is not None:
            record = result["record"]
            valid_id(record["id"])
            if any(record[k] != result[k] for k in ("value", "topic", "scope", "project_id")):
                raise ValueError("memory read mismatch")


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


def check_result(expected, code, raw, *, installation=None, tool=None, action="preview"):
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
        if code == 1:
            if msg["output"] is not None or not msg["reason"] or not msg["checks"].get("stage"):
                raise ValueError("inconsistent failure")
            if tool == CLEANUP and (set(msg) != REQUIRED or set(msg["checks"]) != {"stage"}
                                    or msg["effective_args"] is not None):
                raise ValueError("invalid preview failure")
            return msg
        if installation is not None and any(not msg[k] or msg[k] != installation[k] for k in EVIDENCE):
            raise ValueError("release identity mismatch")
        from .release import MEMORY_SKILLS
        if tool in MEMORY_SKILLS:
            check_memory_result(msg, tool)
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
