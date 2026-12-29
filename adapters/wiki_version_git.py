from functools import partial
import re
import subprocess

from exo import local_git
from exo.local_git import CONFIG, OID, nested, read_object, require, tree
from exo.protocol import strict_json
from adapters.wiki_version_files import (
    MIB, Refused, V1_LIMITS, binding, encode, kind, load, local, manifest, validate_names,
)

REF = "refs/heads/wiki"
HEAD = b"ref: refs/heads/wiki\n"


def head(repo, *, initial=False):
    return local_git.head(repo, "wiki", initial=initial)


def find_git(repo, source=None):
    return local_git.find_git(repo, source, local)


def git(repo, *args, data=b"", executable=None):
    return local_git.git(repo, *args, data=data, executable=executable or find_git(repo),
                         author="Local Wiki", email="wiki@localhost")


def history(repo, base, target):
    if not OID.fullmatch(target):
        raise Refused("full_commit_required")
    oid = base
    while oid:
        commit = read_object(repo, oid, b"commit", 4096)
        header = re.fullmatch(rb"tree ([0-9a-f]{40})\n(?:parent ([0-9a-f]{40})\n)?"
                              rb"author [^\n]+\ncommitter [^\n]+\n\n.*", commit, re.S)
        require(header)
        if oid == target:
            return header[1].decode()
        oid = header[2].decode() if header[2] else None
    raise Refused("unreachable_commit")


def read_version(repo, base, target, source, *, metadata_only=False):
    entries = tree(repo, history(repo, base, target), 2)
    require(set(entries) == {"files", "manifest.json"} and entries["files"][0] == b"40000"
            and entries["manifest.json"][0] == b"100644")
    raw = read_object(repo, entries["manifest.json"][1], b"blob", 4 * MIB)
    version = strict_json(raw.decode())
    if any(type(version.get(k)) is not int or version[k] != 1 for k in ("format", "limits", "rules")):
        raise Refused("unsupported_version")
    if version.get("source") != source:
        raise Refused("source_mismatch")
    owner = version.get("binding")
    require(isinstance(owner, dict) and set(owner) == {"path", "identity"} and
            all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in owner.values()))
    records = version.get("files")
    require(isinstance(records, list) and 0 < len(records) <= 200)
    require(all(isinstance(row, dict) and isinstance(row.get("path"), str) for row in records))
    names = [row["path"] for row in records]
    validate_names(names)
    blobs = {}

    def walk(oid, expected, prefix):
        children = tree(repo, oid, len(expected))
        require(children.keys() == expected.keys())
        for name, (mode, child) in children.items():
            branch = expected[name]
            require((mode == b"40000") == isinstance(branch, dict))
            if branch is None:
                blobs[prefix + name] = child
            else:
                walk(child, branch, prefix + name + "/")

    walk(entries["files"][1], nested(dict.fromkeys(names)), "")
    if metadata_only:
        require(set(version) == {"format", "rules", "limits", "binding", "files", "source", "warnings"})
        require(names == sorted(names) and isinstance(version["warnings"], list) and encode(version) == raw)
        for report in version["warnings"]:
            require(isinstance(report, dict) and set(report) == {"path", "code", "count"}
                    and report["path"] in names and report["code"] == "external_url"
                    and type(report["count"]) is int and report["count"] > 0)
        for row in records:
            require(set(row) == {"path", "type", "bytes", "sha256"}
                    and row["type"] == kind(row["path"]) and type(row["bytes"]) is int
                    and row["bytes"] > 0 and isinstance(row["sha256"], str)
                    and re.fullmatch("[0-9a-f]{64}", row["sha256"]))
        return version, None
    data = load(repo, names, V1_LIMITS,
                lambda root, name, limit: read_object(root, blobs[name], b"blob", limit))
    require(encode(manifest(source, owner, data)) == raw)
    return version, data


def append(repo, base, version, data, source, target):
    local(repo)
    require(binding(repo) == target)
    run = partial(git, repo, executable=find_git(repo, source))

    if base is None:
        run("init", "--quiet", "--bare", "--template=", "--initial-branch=wiki", ".")
        (repo / "config").write_bytes(CONFIG)
    require(head(repo, initial=base is None) == base)
    root = local_git.write_tree(run, {"manifest.json": encode(version), "files": nested(data)})
    parents = ["-p", base] if base else []
    oid = run("commit-tree", root, *parents, data=b"Local Wiki version\n")
    local(repo)
    require(binding(repo) == target and head(repo, initial=base is None) == base)
    checked, _ = read_version(repo, oid, oid, version["source"])
    require(checked == version)
    try:
        run("update-ref", REF, oid, base or "0" * 40)
        require(head(repo) == oid)
    except (OSError, ValueError, subprocess.SubprocessError, Refused, KeyboardInterrupt):
        if base is None:
            raise Refused("initial_save_interrupted") from None
        state = "unknown"
        try:
            current = head(repo)
            if current == oid and read_version(repo, oid, oid, version["source"])[0] == version:
                state = "present"
            elif current == base:
                state = "unchanged"
        except (OSError, ValueError, Refused):
            pass
        raise Refused("verify_repository", commit=oid, state=state) from None
    return oid
