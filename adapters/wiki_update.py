"""Offline, maintainer-approved publication of one curated Wiki page."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

from exo.files import _publish_new, directory_lock
from exo.protocol import Arguments, emit, strict_json
from adapters import wiki_update_draft as draft, wiki_version_files as files
from adapters.wiki_version_files import Refused, binding, encode, sha

FAILURES = (OSError, ValueError, RecursionError, Refused, KeyboardInterrupt)


def credential(text):
    return any(pattern.search(text) for kind, pattern in draft.CHECKS if kind == "credential")


def parse(argv):
    parser = Arguments(allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("draft", allow_abbrev=False)
    origin = prepare.add_mutually_exclusive_group(required=True)
    origin.add_argument("--from-note", action="store_true")
    origin.add_argument("--from-file", type=Path)
    prepare.add_argument("--scope", choices=("personal", "project", "shared"))
    prepare.add_argument("--project-root", type=Path)
    prepare.add_argument("--out", type=Path)
    for field in ("topic", "record-id", "title", "source-basis", "revision-rationale",
                  "limitations", "reviewed-at", "revision", "tags"):
        prepare.add_argument("--" + field)

    write = actions.add_parser("write", allow_abbrev=False)
    write.add_argument("--mode", required=True, choices=("create", "update"))
    write.add_argument("--target-path", required=True)
    write.add_argument("--draft", required=True, type=Path)
    lists = write.add_mutually_exclusive_group(required=True)
    lists.add_argument("--allowlist", type=Path)
    lists.add_argument("--new-wiki", action="store_true")
    write.add_argument("--images", type=Path)
    write.add_argument("--backup-dir", type=Path)
    write.add_argument("--allowlist-out", type=Path)
    write.add_argument("--accept-warnings", action="store_true")

    rollback = actions.add_parser("rollback", allow_abbrev=False)
    rollback.add_argument("--backup-snapshot", required=True, type=Path)
    for action in (write, rollback):
        action.add_argument("--source", required=True)
        action.add_argument("--wiki-root", required=True, type=Path)
        action.add_argument("--approve")
    options = [arg.split("=", 1)[0] for arg in argv if arg.startswith("--")]
    if len(set(options)) != len(options):
        raise Refused("duplicate_option")
    args = parser.parse_args(argv)
    if args.action != "draft" and (args.source == "default" or credential(args.source)
                                   or not files.wiki._SOURCE_RE.fullmatch(args.source)):
        raise Refused("invalid_source")
    if args.action == "write":
        if args.mode == "update" and (args.new_wiki or not args.backup_dir):
            raise Refused("allowlist_and_backup_required")
        if args.accept_warnings and not args.approve:
            raise Refused("approval_required")
    return args


def check_path(path, *, external=False):
    if files.path_too_long(path):
        raise Refused("path_too_long")
    if credential(path.as_posix()):
        raise Refused("unsafe_path")
    files.local(path, source=not external)
    if external:
        files.outside_checkout(path)


def output_location(path):
    check_path(path, external=True)
    if os.path.lexists(path):
        raise Refused("output_exists")
    return binding(path.parent)


def locations(args):
    root = args.wiki_root
    paths = [v for v in vars(args).values() if isinstance(v, Path)]
    draft.isolated(*paths)
    check_path(root)
    locations = {root: binding(root)}
    if args.action == "rollback":
        backup = args.backup_snapshot
    else:
        for path in (args.draft, args.allowlist, args.images):
            if path:
                check_path(path)
                files.regular(path)
        if args.allowlist_out:
            locations[args.allowlist_out.parent] = output_location(args.allowlist_out)
        backup = args.backup_dir
    if backup:
        check_path(backup, external=True)
        files.outside_checkout(backup / "previous.md")
        locations[backup] = binding(backup)
    return locations


def read(path, limit):
    check_path(path)
    info = files.regular(path)
    data = files.read_local(path.parent, path.name, limit)
    if not data:
        raise Refused("invalid_file_size")
    return data, (info.st_dev, info.st_ino, info.st_mtime_ns, sha(data))


def selection(path, group, inputs):
    if not path:
        return []
    _, stamp = read(path, files.MIB)
    names = files.load_allowlist(path)
    if read(path, files.MIB)[1] != stamp:
        raise Refused("input_changed")
    inputs[group] = (str(path), stamp)
    if len(names) > files.V1_LIMITS[group][0]:
        raise Refused("file_count")
    files.validate_names(names)
    if any(files.group(name) != group for name in names):
        raise Refused("wrong_list")
    return names


def collect(root, names, group, inputs):
    _, limit, remaining = files.V1_LIMITS[group]
    values = {}
    for name in sorted(names):
        path = root / name
        raw, stamp = read(path, min(limit, remaining))
        if path.resolve(strict=True).parts[len(root.parts):] != tuple(name.split("/")):
            raise Refused("path_alias")
        values[name] = raw
        inputs[name] = stamp
        remaining -= len(raw)
    return values


@dataclass
class Plan:
    report: dict
    path: Path
    original: bytes | None
    stamp: tuple | None
    content: bytes
    listing: bytes | None = None
    backup: dict | None = None


def verify_parent_spelling(root, target):
    root_parts = root.resolve(strict=True).parts
    current = root
    expected = []
    for part in target.split("/")[:-1]:
        current = current / part
        expected.append(part)
        if not os.path.lexists(current):
            break
        check_path(current)
        if not current.is_dir():
            raise Refused("unsafe_path")
        if current.resolve(strict=True).parts[len(root_parts):] != tuple(expected):
            raise Refused("path_alias")


def write_plan(args, inputs):
    root, target = args.wiki_root, args.target_path
    page_names = selection(args.allowlist, "markdown", inputs)
    image_names = selection(args.images, "image", inputs)
    resulting = list(page_names)
    if args.mode == "create":
        if target in page_names:
            raise Refused("target_exists")
        resulting.append(target)
    elif target not in page_names:
        raise Refused("target_not_allowed")
    files.validate_names(resulting + image_names)
    if files.group(target) != "markdown":
        raise Refused("unsupported_file")
    count, limit, total = files.V1_LIMITS["markdown"]
    if len(resulting) > count:
        raise Refused("file_count")
    path = root / target
    check_path(path)
    if args.mode == "create":
        if os.path.lexists(path):
            raise Refused("target_exists")
        verify_parent_spelling(root, target)
    if args.backup_dir:
        example = args.backup_dir / (args.source + "-" + "0" * 12 + "-20000101T000000Z-00000000")
        check_path(example / "rollback.json", external=True)
    content, inputs["draft"] = read(args.draft, limit)
    pages = collect(root, page_names, "markdown", inputs)
    images = collect(root, image_names, "image", inputs)
    if len(content) + sum(len(raw) for name, raw in pages.items() if name != target) > total:
        raise Refused("markdown_size")
    sensitive = tuple(p for p in (root, args.backup_dir, args.draft) if p)
    analysis = draft.analyze(content, target, args.mode, pages, images, sensitive)
    previous = pages.get(target)
    report = dict(mode=args.mode, target_path=target, draft_sha256=sha(content),
                  previous_sha256=sha(previous) if previous else None, **analysis)
    return Plan(report, path, previous, inputs.get(target), content, encode(sorted(resulting)) + b"\n")


def rollback_plan(args, inputs):
    snapshot = args.backup_snapshot
    manifest, inputs["manifest"] = read(snapshot / "rollback.json", files.MIB)
    data = strict_json(manifest.decode())
    previous, inputs["previous"] = read(snapshot / "previous.md", files.V1_LIMITS["markdown"][1])
    target = data.get("target_path")
    checksum = data.pop("manifest_sha256", None)
    if (checksum != sha(encode(data)) or data.get("source") != args.source
            or data.get("wiki_binding") != binding(args.wiki_root)
            or data.get("previous_sha256") != sha(previous) or data.get("snapshot") != snapshot.name
            or data.get("format") != 1 or encode(dict(data, manifest_sha256=checksum)) != manifest
            or not isinstance(target, str)):
        raise Refused("invalid_backup")
    files.validate_names([target])
    if files.group(target) != "markdown":
        raise Refused("invalid_backup")
    path = args.wiki_root / target
    current, stamp = read(path, files.V1_LIMITS["markdown"][1])
    if data.get("written_sha256") != sha(current):
        raise Refused("preview_changed")
    inputs["target"] = stamp
    report = dict(mode="rollback", target_path=target, previous_sha256=sha(previous),
                  current_sha256=sha(current), backup_snapshot=str(snapshot))
    return Plan(report, path, current, stamp, previous,
                backup={"previous.md": inputs["previous"], "rollback.json": inputs["manifest"]})


def plan(args, dirs):
    inputs = dict(paths={k: str(v) for k, v in vars(args).items() if isinstance(v, Path)},
                  directories={str(k): v for k, v in dirs.items()})
    result = write_plan(args, inputs) if args.action == "write" else rollback_plan(args, inputs)
    report = result.report
    report.update(ok=True, status="preview", action=args.action, source=args.source)
    report["digest"] = sha(encode([report, inputs]))
    return result


@contextmanager
def staged(path, data):
    # staged_file unlinks by name even if another writer has replaced the stage.
    parent = binding(path.parent)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".exo-", suffix=path.suffix)
    stage = Path(name)
    identity = None
    try:
        with os.fdopen(fd, "wb") as stream:
            identity = os.fstat(fd)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        raw, stamp = read(stage, len(data))
        if raw != data or stamp[:2] != (identity.st_dev, identity.st_ino):
            raise Refused("stage_changed")
        yield stage, stamp
    finally:
        try:
            check_path(stage.parent)
            if binding(stage.parent) != parent:
                raise Refused("changed")
            if os.path.lexists(stage):
                if identity is None or not os.path.samestat(identity, stage.lstat()):
                    raise Refused("changed")
                stage.unlink()
        except FAILURES:
            raise Refused("verify_stage", stage=str(stage)) from None


def publish_new(path, data, parent, *, published=None):
    check_path(path)
    if binding(path.parent) != parent:
        raise Refused("preview_changed")
    with staged(path, data) as (stage, stamp):
        check_path(path)
        if binding(path.parent) != parent or read(stage, len(data))[1] != stamp:
            raise Refused("preview_changed")
        _publish_new(stage, path)
        if published is not None:
            published.append(stamp)
    try:
        if read(path, len(data))[1] != stamp:
            raise Refused("changed")
    except FAILURES:
        raise Refused("verify_target", target_path=path.name) from None
    return stamp


def prepare(args):
    if args.from_file:
        check_path(args.from_file)
        draft.isolated(args.from_file)
        files.regular(args.from_file)
    if args.out:
        draft.isolated(*(p for p in (args.out, args.project_root or args.from_file) if p))
        parent = output_location(args.out)
    raw, report = draft.prepare(args)
    if args.out:
        with directory_lock(args.out.parent):
            if output_location(args.out) != parent:
                raise Refused("preview_changed")
            publish_new(args.out, raw, parent)
    return dict(report, ok=True, action="draft", status="drafted" if args.out else "preview",
                draft_sha256=sha(raw))


def backup_page(args, item, dirs):
    check_path(args.backup_dir, external=True)
    if binding(args.backup_dir) != dirs[args.backup_dir]:
        raise Refused("preview_changed")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    previous = sha(item.original)
    snapshot = args.backup_dir / f"{args.source}-{previous[:12]}-{timestamp}-{secrets.token_hex(4)}"
    snapshot.mkdir(mode=0o700)
    owner = binding(snapshot)
    manifest = dict(format=1, source=args.source, wiki_binding=dirs[args.wiki_root],
                    target_path=args.target_path, previous_sha256=previous,
                    written_sha256=sha(item.content), snapshot=snapshot.name)
    manifest["manifest_sha256"] = sha(encode(manifest))
    item.backup = {
        "previous.md": publish_new(snapshot / "previous.md", item.original, owner),
        "rollback.json": publish_new(snapshot / "rollback.json", encode(manifest), owner),
    }
    return snapshot


def replace_page(item, root, owner):
    path = item.path
    snapshot = Path(item.report["backup_snapshot"])
    check_path(path)
    parent = binding(path.parent)
    with staged(path, item.content) as (stage, stamp):
        for attempt in range(4):
            for name, expected in item.backup.items():
                if read(snapshot / name, files.MIB)[1] != expected:
                    raise Refused("preview_changed")
            check_path(path)
            if (binding(root) != owner or binding(path.parent) != parent
                    or read(stage, len(item.content))[1] != stamp
                    or read(path, len(item.original))[1] != item.stamp):
                raise Refused("preview_changed")
            try:
                os.replace(stage, path)
                break
            except PermissionError as exc:
                if attempt == 3 or getattr(exc, "winerror", None) not in (5, 32):
                    raise
                time.sleep(0.05)
    if read(path, len(item.content))[1] != stamp:
        raise Refused("verify_target")


def restore_or_update(args, item, dirs):
    if args.action == "write":
        item.report["backup_snapshot"] = str(backup_page(args, item, dirs))
    details = dict(backup_snapshot=item.report["backup_snapshot"], target_path=item.report["target_path"])
    try:
        replace_page(item, args.wiki_root, dirs[args.wiki_root])
    except FAILURES as exc:
        if isinstance(exc, Refused) and exc.report["error"] in ("preview_changed", "verify_stage"):
            exc.report.update(details)
            raise
        try:
            intact = read(item.path, len(item.original))[1] == item.stamp
        except FAILURES:
            intact = False
        raise Refused("write_failed_previous_preserved" if intact else "verify_target", **details) from None


def create_page(args, item, dirs):
    created = {}
    page_published = []
    list_published = []
    try:
        if binding(args.wiki_root) != dirs[args.wiki_root]:
            raise Refused("preview_changed")
        root_parts = args.wiki_root.resolve(strict=True).parts
        parent = args.wiki_root
        expected = []
        for part in args.target_path.split("/")[:-1]:
            parent /= part
            expected.append(part)
            check_path(parent)
            if not os.path.lexists(parent):
                parent.mkdir()
                created[parent] = binding(parent)
            elif not parent.is_dir():
                raise Refused("unsafe_path")
            if parent.resolve(strict=True).parts[len(root_parts):] != tuple(expected):
                raise Refused("path_alias")
        publish_new(item.path, item.content, binding(parent), published=page_published)
        if args.allowlist_out:
            publish_new(args.allowlist_out, item.listing, dirs[args.allowlist_out.parent],
                        published=list_published)
    except FAILURES:
        details = dict(target_path=args.target_path)
        if list_published:
            try:
                check_path(args.allowlist_out, external=True)
                if binding(args.allowlist_out.parent) != dirs[args.allowlist_out.parent]:
                    raise Refused("changed")
                if read(args.allowlist_out, len(item.listing))[1] != list_published[0]:
                    raise Refused("changed")
                args.allowlist_out.unlink()
            except FAILURES:
                details["allowlist_out"] = str(args.allowlist_out)
                raise Refused("verify_target", **details) from None
        try:
            if page_published:
                if (binding(args.wiki_root) != dirs[args.wiki_root]
                        or read(item.path, len(item.content))[1] != page_published[0]):
                    raise Refused("changed")
                item.path.unlink()
            for directory in reversed(created):
                check_path(directory)
                if binding(directory) != created[directory]:
                    raise Refused("changed")
                directory.rmdir()
        except FAILURES:
            raise Refused("verify_target", **details) from None
        raise


def run(argv):
    args = parse(argv)
    if args.action == "draft":
        return prepare(args)
    dirs = locations(args)
    if args.approve is None:
        return plan(args, dirs).report
    with ExitStack() as locks:
        for directory in sorted(dirs, key=lambda d: str(draft._isolation_key(d))):
            locks.enter_context(directory_lock(directory))
        try:
            if dirs != locations(args):
                raise Refused("preview_changed")
            item = plan(args, dirs)
        except FAILURES:
            raise Refused("preview_changed") from None
        report = item.report
        if report["digest"] != args.approve:
            raise Refused("preview_changed")
        if args.action == "write" and bool(report["warnings"]) != args.accept_warnings:
            raise Refused("accept_warnings_required" if report["warnings"] else "remove_accept_warnings")
        if report["mode"] == "create":
            create_page(args, item, dirs)
        else:
            restore_or_update(args, item, dirs)
            if args.action == "write" and args.allowlist_out:
                try:
                    publish_new(args.allowlist_out, item.listing, dirs[args.allowlist_out.parent])
                except FAILURES:
                    raise Refused("verify_target", backup_snapshot=report["backup_snapshot"],
                                  target_path=args.target_path,
                                  allowlist_out=str(args.allowlist_out)) from None
        report.update(status="written" if args.action == "write" else "rolled_back",
                      next_steps=["wiki_versions.py save", "wiki_ctl.py inspect-wiki",
                                  "wiki_ctl.py build-snapshot", "wiki_github.py push"])
        return report


def main(argv):
    try:
        result = run(argv)
    except Refused as exc:
        result = dict(ok=False, **exc.report)
    except FAILURES:
        result = dict(ok=False, error="invalid_input")
    if not result["ok"]:
        result["action"] = argv[0] if argv and argv[0] in ("draft", "write", "rollback") else None
    emit(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
