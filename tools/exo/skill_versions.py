"""One append-only Git branch. A package version is its original commit ID."""
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
import re
import subprocess

from . import local_git as git, skill_package as package
from .archive import Refused, encode
from .local_git import require
from .protocol import strict_json
from .storage import directory_id
from .wiki_paths import check_local

BRANCH = "skills"
REF = "refs/heads/" + BRANCH
FAILURES = (Refused, ValueError, OSError, subprocess.SubprocessError, KeyboardInterrupt)


@dataclass
class Entry:
    oid: str
    meta: dict
    files: str | None
    parent: str | None


def check_result(meta):
    fields = {"name", "version", "example", "environment", "evidence", "outcome"}
    require(set(meta) == fields)
    for text in meta.values():
        package.field(text)
    require(package.NAME.fullmatch(meta["name"]) and git.OID.fullmatch(meta["version"])
            and meta["outcome"] in ("passed", "failed"))


def head(repo):
    check_local(repo)
    return git.head(repo, BRANCH)


def check_manifest(meta):
    require(set(meta) == {"format", "name", "description", "details", "files", "risks"})
    require(type(meta["format"]) is int and meta["format"] == 1 and package.NAME.fullmatch(package.field(meta["name"])))
    package.field(meta["description"])
    require(isinstance(meta["details"], dict) and not meta["details"].keys() - package.DETAILS)
    for text in meta["details"].values():
        package.field(text)
    files = meta["files"]
    require(isinstance(files, list) and 0 < len(files) <= package.MAX_ITEMS)
    total = len(encode(meta["details"]))
    names, folders = [], {""}
    for row in files:
        require(isinstance(row, dict) and isinstance(row.get("path"), str))
        path = row["path"]
        require(path.rpartition("/")[0] in folders)
        names.append(path)
        if row.get("kind") == "dir":
            require(set(row) == {"kind", "path"})
            folders.add(path)
        else:
            require(set(row) == {"kind", "path", "bytes", "sha256", "executable"}
                    and row["kind"] == "file" and type(row["bytes"]) is int and row["bytes"] >= 0
                    and isinstance(row["sha256"], str) and re.fullmatch("[a-f0-9]{64}", row["sha256"])
                    and type(row["executable"]) is bool)
            total += row["bytes"]
    require(names == sorted(names) and "SKILL.md" in names and "SKILL.md" not in folders
            and total <= package.MAX_BYTES)
    package.validate_paths(names)
    require(isinstance(meta["risks"], list) and all(
        isinstance(r, str) and (r == "plaintext_history" or
        (r.partition(":")[0] in ("opaque", "script") and r.partition(":")[2] in names))
        for r in meta["risks"]))


def history(repo, base):
    oid = base
    while oid:
        raw = git.read_object(repo, oid, b"commit", 4096)
        match = re.fullmatch(rb"tree ([0-9a-f]{40})\n(?:parent ([0-9a-f]{40})\n)?"
                             rb"author [^\n]+\ncommitter [^\n]+\n\nLocal skill\n", raw)
        require(match)
        objects = git.tree(repo, match[1].decode(), 2)
        result = objects.keys() == {"result.json"}
        filename = "result.json" if result else "manifest.json"
        require(result or (objects.keys() == {"manifest.json", "files"} and objects["files"][0] == b"40000"))
        require(objects[filename][0] == b"100644")
        raw = git.read_object(repo, objects[filename][1], b"blob", 8 * git.MIB)
        meta = strict_json(raw.decode())
        require(encode(meta) == raw)
        parent = match[2].decode() if match[2] else None
        if result:
            require(isinstance(meta.get("time"), str) and datetime.fromisoformat(meta["time"]).tzinfo)
            check_result({k: v for k, v in meta.items() if k != "time"})
        else:
            check_manifest(meta)
        yield Entry(oid, meta, None if result else objects["files"][1], parent)
        oid = parent


def read(repo, entry):
    data, folders, executable = {}, set(), set()
    expected = {}
    for row in entry.meta["files"]:
        name = row["path"]
        if row["kind"] == "dir":
            folders.add(name)
            continue
        if row["executable"]:
            executable.add(name)
        expected[name] = row["bytes"]

    def walk(oid, names, prefix):
        objects = git.tree(repo, oid, len(names))
        require(objects.keys() == names.keys())
        for name, value in names.items():
            mode, child = objects[name]
            require((mode == b"40000") == isinstance(value, dict))
            if isinstance(value, dict):
                walk(child, value, prefix + name + "/")
            else:
                data[prefix + name] = git.read_object(repo, child, b"blob", value)

    walk(entry.files, git.nested(expected), "")
    item = package.bundle(data, folders, executable, entry.meta["details"])
    require(encode(item.manifest) == encode(entry.meta))
    return item


def selected(repo, base, name, version):
    if git.OID.fullmatch(version):
        for entry in history(repo, base):
            if entry.oid == version and entry.files and entry.meta["name"] == name:
                return entry
    raise Refused("unknown_version")


def append(repo, base, item, source, identity):
    check_local(repo)
    require(directory_id(repo) == identity)
    run = partial(git.git, repo, executable=git.find_git(repo, source, check_local),
                  author="Local Skills", email="skills@localhost")
    if base is None:
        run("init", "--quiet", "--bare", "--template=", "--initial-branch=" + BRANCH, ".")
        (repo / "config").write_bytes(git.CONFIG)
    require(git.head(repo, BRANCH, initial=base is None) == base)
    if isinstance(item, package.Bundle):
        root = {"manifest.json": encode(item.manifest), "files": git.nested(item.data)}
    else:
        item = dict(item, time=datetime.now(timezone.utc).isoformat())
        root = {"result.json": encode(item)}
    tree = git.write_tree(run, root)
    parents = ["-p", base] if base else []
    oid = run("commit-tree", tree, *parents, data=b"Local skill\n")

    def verified():
        entry = next(history(repo, oid))
        return entry.parent == base and (read(repo, entry) if entry.files else entry.meta) == item

    require(verified())
    check_local(repo)
    require(directory_id(repo) == identity and git.head(repo, BRANCH, initial=base is None) == base)
    try:
        run("update-ref", REF, oid, base or "0" * 40)
        require(head(repo) == oid and directory_id(repo) == identity and verified())
    except FAILURES:
        if base is None:
            raise Refused("initial_save_interrupted") from None
        state = "unknown"
        try:
            current = head(repo)
            if current == oid and verified():
                state = "present"
            elif current == base:
                state = "unchanged"
        except FAILURES:
            pass
        raise Refused("verify_repository", repo=str(repo), version=oid, state=state) from None
    return oid
