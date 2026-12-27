"""Maintainer-only local Wiki versions. Both actions preview by default."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

from exo.protocol import Arguments, emit
from exo.release import check_plain
from exo.storage import directory_id
from exo.files import directory_lock
from adapters import wiki_version_files as files, wiki_version_git as git
from adapters.wiki_version_files import Refused, binding, encode, sha


def parse(argv):
    parser = Arguments(allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    save = actions.add_parser("save", allow_abbrev=False)
    for arg in ("wiki-root", "allowlist", "images", "remove"):
        save.add_argument("--" + arg, type=Path, required=arg in ("wiki-root", "allowlist"))
    save.add_argument("--accept-warnings", action="store_true")
    restore = actions.add_parser("restore", allow_abbrev=False)
    restore.add_argument("--dest", type=Path, required=True)
    restore.add_argument("--commit", required=True)
    for action in (save, restore):
        action.add_argument("--source", required=True)
        action.add_argument("--repo", type=Path, required=True)
        action.add_argument("--approve")
    options = [arg.split("=", 1)[0] for arg in argv if arg.startswith("--")]
    if len(options) != len(set(options)):
        raise Refused("duplicate_option")
    args = parser.parse_args(argv)
    if (args.source == "default" or not files.wiki._SOURCE_RE.fullmatch(args.source)
            or files.wiki._CREDENTIAL_TOKEN_RE.search(args.source)):
        raise Refused("invalid_source")
    return args


def locations(args):
    repo = args.repo
    saving = args.action == "save"
    other = args.wiki_root if saving else args.dest
    files.isolated(other, repo)
    files.local(repo)
    files.local(other, source=saving)
    files.outside_checkout(repo)
    if files.path_too_long(repo / "objects" / "00" / ("0" * 38)):
        raise Refused("repository_path_too_long")
    if not saving:
        files.outside_checkout(other)
    target = binding(repo if repo.exists() else repo.parent)
    if not saving and any(other.iterdir()):
        raise Refused("destination_not_empty")
    return target, binding(other)


def plan(args):
    repo = args.repo
    target, other = locations(args)
    base = git.head(repo) if repo.exists() else None
    report = dict(ok=True, action=args.action, source=args.source, repo=str(repo),
                  base=base, status="preview")
    if args.action == "restore":
        if not base:
            raise Refused("missing_repository")
        version, data = git.read_version(repo, base, args.commit, args.source)
        owner = version["binding"]
        for parent in (args.dest, *args.dest.parents):
            here = binding(parent)
            if here["path"] == owner["path"] or here["identity"] == owner["identity"]:
                raise Refused("original_directory")
        destination = args.dest / args.commit
        issues = [dict(path=name, code="path_too_long", count=1) for name in data
                  if files.path_too_long(destination / name)]
        if issues:
            raise Refused("path_too_long", issues=issues)
        report.update(commit=args.commit, destination=str(destination))
    else:
        previous = {}
        if base:
            saved, _ = git.read_version(repo, base, base, args.source, metadata_only=True)
            if saved["binding"] != other:
                raise Refused("source_changed_use_new_repository")
            previous = {entry["path"]: entry for entry in saved["files"]}
        pages = files.selection(args.allowlist, repo)
        images = files.selection(args.images, repo)
        if any(not page.lower().endswith(".md") for page in pages) or any(
                image.lower().endswith(".md") for image in images):
            raise Refused("wrong_list")
        removed = sorted(previous.keys() - set(pages + images))
        if sorted(files.selection(args.remove, repo)) != removed:
            raise Refused("removal_mismatch", removed=removed)
        data = files.load(args.wiki_root, pages + images, files.SAVE_LIMITS, files.read_local)
        version = files.manifest(args.source, other, data, saving=True)
        changes = dict(added=[], changed=[], unchanged=[], removed=removed)
        for entry in version["files"]:
            path = entry["path"]
            if path not in previous:
                changes["added"].append(path)
            elif entry != previous[path]:
                changes["changed"].append(path)
            else:
                changes["unchanged"].append(path)
        report.update(changes=changes)
    report.update(files=version["files"], count=len(data), warnings=version["warnings"])
    report["digest"] = sha(encode([report, target, other, version]))
    return report, version, data, (target, other)


def publish(stage, destination):
    if os.name == "nt":
        os.rename(stage, destination)
    else:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if not hasattr(libc, "renameat2"):
            raise Refused("exclusive_rename_unavailable")
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(destination), 1):
            raise OSError(ctypes.get_errno(), "exclusive rename failed")


def remove_readonly(func, path, exc):
    if os.name != "nt" or func not in (os.remove, os.unlink):
        raise exc[1]
    os.chmod(path, stat.S_IWRITE)
    func(path)


@contextmanager
def staging(parent, destination):
    stage = Path(tempfile.mkdtemp(prefix=".wiki-", dir=parent))
    identity = None

    def check_stage():
        files.local(stage)
        if identity is None or directory_id(stage) != identity:
            raise Refused("stage_changed")

    try:
        identity = directory_id(stage)
        yield stage
        check_stage()
        publish(stage, destination)
    except BaseException:
        try:
            check_stage()
            shutil.rmtree(stage, onerror=remove_readonly)
        except (OSError, ValueError, Refused, KeyboardInterrupt):
            raise Refused("verify_stage", stage=str(stage)) from None
        raise


def check_output(directory, expected):
    check_plain(directory)
    if {entry.name for entry in directory.iterdir()} != expected.keys():
        raise Refused("unexpected_output")
    for name, child in expected.items():
        if isinstance(child, dict):
            check_output(directory / name, child)
        else:
            files.regular(directory / name)


def deliver(args, report, version, data, ids):
    with staging(args.dest.parent, Path(report["destination"])) as stage:
        for name, raw in data.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(raw)
        restored = files.load(stage, list(data), files.V1_LIMITS, files.read_local)
        if files.manifest(args.source, version["binding"], restored) != version:
            raise Refused("restore_verification")
        check_output(stage, git.nested(data))
        if locations(args) != ids:
            raise Refused("destination_changed")
    report["status"] = "restored"


def run(argv):
    args = parse(argv)
    if args.approve is None:
        if getattr(args, "accept_warnings", False):
            raise Refused("approval_required")
        return plan(args)[0]
    locations(args)
    with directory_lock(args.repo.parent if args.action == "save" else args.dest):
        report, version, data, ids = plan(args)
        if args.approve != report.pop("digest"):
            raise Refused("preview_changed")
        if args.action == "restore":
            deliver(args, report, version, data, ids)
            return report
        if args.accept_warnings != bool(report["warnings"]):
            raise Refused("accept_warnings_required" if report["warnings"] else "remove_accept_warnings")
        base = report["base"]
        if locations(args) != ids:
            raise Refused("preview_changed")
        if len(report["changes"]["unchanged"]) == len(data) and not report["changes"]["removed"]:
            saved, _ = git.read_version(args.repo, base, base, args.source)
            if saved != version or git.head(args.repo) != base:
                raise Refused("verify_repository")
            report.update(status="unchanged", commit=base)
            return report
        if base:
            commit = git.append(args.repo, base, version, data, args.wiki_root, ids[0])
        else:
            with staging(args.repo.parent, args.repo) as stage:
                commit = git.append(stage, None, version, data, args.wiki_root, binding(stage))
                if locations(args) != ids:
                    raise Refused("preview_changed")
        report.update(status="saved", commit=commit)
        return report


def main(argv):
    try:
        result = run(argv)
    except Refused as exc:
        result = dict(ok=False, **exc.report)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError, KeyboardInterrupt):
        result = dict(ok=False, error="invalid_input")
    if not result["ok"]:
        result["action"] = argv[0] if argv and argv[0] in ("save", "restore") else None
    emit(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
