"""Local skill management. Only a matching approval can publish a preview."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from .archive import Refused, encode, outside_checkout, sha, staged_directory
from .files import directory_lock
from .protocol import Arguments
from . import skill_package as package, skill_versions as versions
from .storage import directory_id
from .wiki_paths import check_local

ROOT = Path(__file__).resolve().parents[2]
FAILURES = (Refused, ValueError, OSError, subprocess.SubprocessError, RecursionError)
WRITES = {"draft", "save", "record", "restore"}
PAGE_SIZE = 10
ARGS = {"draft": ("text", "dest"), "save": ("source",), "restore": ("name", "version", "dest"),
        "find": ("query",), "history": ("name",), "diff": ("name", "from-version", "version"),
        "record": ("name", "version", "outcome", "example", "environment", "evidence")}


def parse(argv):
    options = [v.partition("=")[0] for v in argv if v.startswith("--")]
    if len(options) != len(set(options)):
        raise Refused("duplicate_option")
    parser = Arguments(allow_abbrev=False, add_help=False)
    actions = parser.add_subparsers(dest="action", required=True)
    for name, required in ARGS.items():
        command = actions.add_parser(name, allow_abbrev=False, add_help=False)
        for key in ("repo", *required):
            command.add_argument("--" + key, required=True,
                                 type=Path if key in ("repo", "source", "dest") else str)
        if name in WRITES:
            command.add_argument("--approve")
        if name in ("find", "history"):
            command.add_argument("--page", type=int, default=1)
        if name == "save":
            for field in sorted(package.DETAILS):
                command.add_argument("--" + field)
    return parser.parse_args(argv)


def paths(args):
    protected = [ROOT, *(Path(os.environ[k]).absolute() for k in
                 ("EXOCORTEX_HOME", "EXOCORTEX_MEMORY_DIR", "EXOCORTEX_STATE_DIR",
                  "EXO_WIKI_SNAPSHOTS") if os.environ.get(k))]
    for key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "AGENTS_HOME", "DSH_HOME"):
        if os.environ.get(key):
            protected.append(Path(os.environ[key]).absolute() / "skills")
    if os.environ.get("EXOCORTEX_SKILL_SOURCE"):
        protected.append(Path(os.environ["EXOCORTEX_SKILL_SOURCE"]).absolute().parent)
    ids = {}
    for key in ("repo", "dest", "source"):
        path = getattr(args, key, None)
        if path is None:
            continue
        if not path.is_absolute() or not path.name or path.anchor.startswith("//"):
            raise Refused("absolute_local_path_required")
        package.validate_paths(["/".join(path.parts[1:])])
        check_local(path)
        exists = path.exists()
        if path.resolve().parts[1:] != path.parts[1:]:
            raise Refused("path_alias")
        if key != "source":
            outside_checkout(path)
            if (any(p.casefold() in (".codex", ".agents", ".claude", ".dsh", ".exo-local", ".ssh")
                    for p in path.parts)
                    or any(os.path.lexists(parent / "SKILL.md") for parent in path.parents)
                    or any(path.is_relative_to(other) or other.is_relative_to(path) for other in protected)):
                raise Refused("protected_path")
        if key == "source" and (path.is_relative_to(args.repo) or args.repo.is_relative_to(path)):
            raise Refused("overlap")
        if key == "dest" and exists:
            raise Refused("destination_exists")
        if key == "source" and not exists:
            raise Refused("missing_source")
        ids[key] = dict(parent=directory_id(path.parent), self=directory_id(path) if exists else None)
        protected.append(path)
    return ids


def library_binding(selected):
    if not selected:
        raise ValueError("missing selected skill library")
    repo = Path(selected)
    try:
        anchor = paths(SimpleNamespace(repo=repo))["repo"]["parent"]
        if repo.exists():
            versions.head(repo)
    except FAILURES:
        raise ValueError("invalid local skill library") from None
    return {"path": str(repo), "parent": anchor}


def changes(previous, current):
    before = {x["path"]: x for x in previous}
    after = {x["path"]: x for x in current}
    return dict(added=sorted(after.keys() - before.keys()), removed=sorted(before.keys() - after.keys()),
                changed=sorted(k for k in before.keys() & after.keys() if before[k] != after[k]))


def lookup(args, base):
    report = dict(repo=str(args.repo), action=args.action, base=base, status="ok")
    if args.action == "diff":
        older, newer = [versions.selected(args.repo, base, args.name, oid).meta
                        for oid in (args.from_version, args.version)]
        delta = {key: [older[key], newer[key]] for key in ("description", "details", "risks")
                 if older[key] != newer[key]}
        return dict(report, name=args.name, from_version=args.from_version, version=args.version,
                    metadata=delta, changes=changes(older["files"], newer["files"]))
    if args.page < 1:
        raise Refused("invalid_page")
    listing = args.action == "find"
    search = package.field(args.query).casefold() if listing else package.field(args.name)
    records, latest, items = {}, {}, []
    for entry in versions.history(args.repo, base):
        meta = entry.meta
        name = meta["name"]
        if entry.files is None:
            records.setdefault((name, meta["version"]), []).append(dict(meta, record=entry.oid))
            continue
        results = records.pop((name, entry.oid), [])
        status = results[0]["outcome"] if results else "unverified"
        summary = dict(name=name, version=entry.oid, description=meta["description"],
                       details=meta["details"], status=status)
        if listing:
            current = latest.setdefault(name, dict(summary, latest_passed=None))
            if status == "passed" and current["latest_passed"] is None:
                current["latest_passed"] = dict(version=entry.oid, environment=results[0]["environment"])
        elif name == search:
            items.append(dict(summary, results=results))
    if records:
        raise Refused("unknown_result_version")
    if listing:
        items = [row for row in latest.values() if any(search in text.casefold() for text in
                 (row["name"], row["description"], row["details"].get("when", "")))]
    start = (args.page - 1) * PAGE_SIZE
    return dict(report, page=args.page, total=len(items), items=items[start:start + PAGE_SIZE])


def details(args):
    return {k: v for k, v in vars(args).items() if k in package.DETAILS and v is not None}


def plan(args, ids):
    base = versions.head(args.repo) if ids["repo"]["self"] else None
    report = dict(action=args.action, repo=str(args.repo), identity=sha(encode(ids)),
                  base=base, limits=dict(bytes=package.MAX_BYTES, items=package.MAX_ITEMS))
    previous = None
    if args.action == "draft":
        item = package.bundle({"SKILL.md": args.text.encode()}, set(), set(), {})
        report["destination"] = str(args.dest)
    elif args.action == "restore":
        entry = versions.selected(args.repo, base, args.name, args.version)
        item = versions.read(args.repo, entry)
        report.update(destination=str(args.dest), version=entry.oid)
    elif args.action == "record":
        item = {key: getattr(args, key) for key in ARGS["record"]}
        versions.check_result(item)
        versions.selected(args.repo, base, args.name, args.version)
        report.update(item, risks=["plaintext_history"])
    else:
        item = package.scan(args.source, details(args))
        report["source"] = str(args.source)
        previous = next((entry for entry in versions.history(args.repo, base)
                         if entry.files and entry.meta["name"] == item.manifest["name"]), None)
        if previous:
            versions.read(args.repo, previous)
        report.update(current=previous.oid if previous else None,
                      unchanged=bool(previous and previous.meta == item.manifest))
    if isinstance(item, package.Bundle):
        report.update(item.manifest, changes=changes(previous.meta["files"] if previous else [],
                                                   item.manifest["files"]))
    if paths(args) != ids:
        raise Refused("input_changed")
    return dict(report, status="preview", digest=sha(encode(report))), item


def deliver(args, item, ids, base):
    with staged_directory(args.dest.parent, args.dest, ".exo-skill-", check_local) as stage:
        for row in item.manifest["files"]:
            path = stage / row["path"]
            if row["kind"] == "dir":
                path.mkdir(mode=0o700)
            else:
                with path.open("xb") as stream:
                    stream.write(item.data[row["path"]])
                if row["executable"] and os.name != "nt":
                    path.chmod(0o700)
        if package.scan(stage, item.manifest["details"]) != item or paths(args) != ids:
            raise Refused("verify_stage")
        if base and versions.head(args.repo) != base:
            raise Refused("preview_changed")


def execute(args):
    ids = paths(args)
    if args.action not in WRITES:
        return lookup(args, versions.head(args.repo) if ids["repo"]["self"] else None)
    if args.approve is None:
        return plan(args, ids)[0]
    with ExitStack() as locks:
        parents = {path.parent for path in (args.repo, getattr(args, "dest", args.repo))}
        for directory in sorted(parents):
            locks.enter_context(directory_lock(directory))
        if paths(args) != ids:
            raise Refused("preview_changed")
        report, item = plan(args, ids)
        if args.approve != report["digest"]:
            raise Refused("preview_changed")
        if args.action in ("draft", "restore"):
            deliver(args, item, ids, report["base"])
            return dict(report, status="created" if args.action == "draft" else "restored")
        if args.action == "record":
            oid = versions.append(args.repo, report["base"], item, None, ids["repo"]["self"])
            return dict(report, status="recorded", record=oid)
        if report["unchanged"]:
            return dict(report, status="unchanged", version=report["current"])
        if report["base"] is None:
            with staged_directory(args.repo.parent, args.repo, ".exo-library-", check_local) as stage:
                oid = versions.append(stage, None, item, args.source, directory_id(stage))
                if paths(args) != ids:
                    raise Refused("preview_changed")
        else:
            oid = versions.append(args.repo, report["base"], item, args.source, ids["repo"]["self"])
        return dict(report, status="saved", version=oid)


def run(argv):
    try:
        return dict(ok=True, **execute(parse(argv)))
    except Refused as exc:
        return dict(ok=False, **exc.report)
    except FAILURES:
        return dict(ok=False, error="invalid_request_or_path")
