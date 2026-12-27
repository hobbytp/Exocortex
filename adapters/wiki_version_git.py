from functools import partial
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import zlib

from exo.protocol import strict_json
from exo.release import check_plain
from adapters.wiki_version_files import (
    MIB, Refused, V1_LIMITS, binding, encode, kind, load, local, manifest, regular, validate_names,
)

REF = "refs/heads/wiki"
HEAD = b"ref: refs/heads/wiki\n"
CONFIG = b"[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
OID = re.compile("[0-9a-f]{40}")
LAYOUT = {"": {"HEAD", "config", "objects", "refs"},
          "refs": {"heads", "tags"}, "refs/heads": {"wiki"}, "refs/tags": set(),
          "objects/info": set(), "objects/pack": set()}


def require(condition):
    if not condition:
        raise Refused("invalid_repository")


def bounded(path, limit):
    require(regular(path).st_size <= limit)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit)
    return raw


def head(repo, *, initial=False):
    for parent, allowed in LAYOUT.items():
        directory = repo / parent
        check_plain(directory)
        for child in directory.iterdir():
            require(child.name in allowed)
            check_plain(child)
    for fanout in (repo / "objects").iterdir():
        check_plain(fanout)
        if fanout.name in ("info", "pack"):
            continue
        require(re.fullmatch("[a-f0-9]{2}", fanout.name))
        for blob in fanout.iterdir():
            require(re.fullmatch("[a-f0-9]{38}", blob.name))
            regular(blob)
    require(bounded(repo / "config", 256) == CONFIG and bounded(repo / "HEAD", 64) == HEAD)
    if initial:
        require(not (repo / REF).exists())
        return None
    raw = bounded(repo / REF, 41)
    require(re.fullmatch(b"[a-f0-9]{40}\n", raw))
    return raw[:-1].decode()


def find_git(repo, source=None):
    name = "git.exe" if os.name == "nt" else "git"
    for path in map(Path, os.get_exec_path()):
        if not path.is_absolute() or path == Path.cwd() or path.is_relative_to(repo):
            continue
        if source and path.is_relative_to(source):
            continue
        candidate = path / name
        try:
            local(path)
            info = candidate.lstat()
        except (OSError, ValueError, Refused):
            continue
        if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
            return candidate
    raise Refused("git_unavailable")


def git(repo, *args, data=b"", executable=None):
    executable = executable or find_git(repo)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1",
               GIT_NO_LAZY_FETCH="1", GIT_AUTHOR_NAME="Local Wiki", GIT_COMMITTER_NAME="Local Wiki",
               GIT_AUTHOR_EMAIL="wiki@localhost", GIT_COMMITTER_EMAIL="wiki@localhost")
    result = subprocess.run([executable, "-c", "core.hooksPath=" + os.devnull, *args],
                            input=data, cwd=repo, env=env, capture_output=True, timeout=60)
    if result.returncode:
        raise Refused("git_failed")
    if args[0] not in ("init", "update-ref"):
        oid = result.stdout.strip().decode("ascii")
        require(OID.fullmatch(oid))
        return oid


def read_object(repo, oid, kind, limit):
    require(OID.fullmatch(oid))
    packed = bounded(repo / "objects" / oid[:2] / oid[2:], limit + 65536)
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(packed, limit + 64)
    except zlib.error:
        raise Refused("corrupt_object") from None
    header, sep, content = raw.partition(b"\0")
    require(decoder.eof and not decoder.unused_data and sep and len(content) <= limit
            and header == kind + b" " + str(len(content)).encode()
            and hashlib.sha1(raw).hexdigest() == oid)
    return content


def tree(repo, oid, maximum):
    raw = read_object(repo, oid, b"tree", MIB)
    entries = {}
    i = 0
    last = b""
    while i < len(raw):
        end = raw.index(b"\0", i)
        mode, name = raw[i:end].split(b" ", 1)
        order = name + (b"/" if mode == b"40000" else b"")
        require(mode in (b"100644", b"40000") and name and b"/" not in name and order > last
                and len(entries) < maximum and i < end <= len(raw) - 21)
        last = order
        key = name.decode()
        require(key not in entries)
        entries[key] = mode, raw[end + 1:end + 21].hex()
        i = end + 21
    return entries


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


def nested(mapping):
    root = {}
    for path, value in mapping.items():
        node = root
        *parts, name = path.split("/")
        for part in parts:
            node = node.setdefault(part, {})
        node[name] = value
    return root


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

    def write_tree(node):
        rows = []
        for name, value in node.items():
            if isinstance(value, dict):
                oid = write_tree(value)
                mode = "040000 tree"
            else:
                oid = run("hash-object", "--stdin", "--no-filters", "-w", data=value)
                mode = "100644 blob"
            rows.append(f"{mode} {oid}\t{name}\0")
        return run("mktree", "-z", data="".join(rows).encode())

    if base is None:
        run("init", "--quiet", "--bare", "--template=", "--initial-branch=wiki", ".")
        (repo / "config").write_bytes(CONFIG)
    require(head(repo, initial=base is None) == base)
    root = write_tree({"manifest.json": encode(version), "files": nested(data)})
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
