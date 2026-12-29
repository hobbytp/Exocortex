"""Restricted local Git plumbing for Exocortex-owned, loose-object archives."""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import zlib

from .archive import Refused, outside_checkout, regular
from .release import check_plain

MIB = 1024 * 1024
CONFIG = b"[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
OID = re.compile("[0-9a-f]{40}")


def require(condition):
    if not condition:
        raise Refused("invalid_repository")


def bounded(path, limit):
    size = regular(path).st_size
    require(size <= limit)
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    require(len(raw) == size)
    return raw


def head(repo, branch, *, initial=False):
    ref = "refs/heads/" + branch
    layout = {"": {"HEAD", "config", "objects", "refs"},
              "refs": {"heads", "tags"}, "refs/heads": {branch}, "refs/tags": set(),
              "objects/info": set(), "objects/pack": set()}
    for parent, allowed in layout.items():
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
    require(bounded(repo / "config", 256) == CONFIG and bounded(repo / "HEAD", 64) == f"ref: {ref}\n".encode())
    if initial:
        require(not (repo / ref).exists())
        return None
    raw = bounded(repo / ref, 41)
    require(re.fullmatch(b"[a-f0-9]{40}\n", raw))
    return raw[:-1].decode()


def find_git(repo, source, local):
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
            outside_checkout(candidate)
        except (OSError, ValueError, Refused):
            continue
        if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
            return candidate
    raise Refused("git_unavailable")


def git(repo, *args, data=b"", executable, author, email):
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1",
               GIT_NO_LAZY_FETCH="1", GIT_AUTHOR_NAME=author, GIT_COMMITTER_NAME=author,
               GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email)
    result = subprocess.run([executable, "-c", "core.hooksPath=" + os.devnull,
                             "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args],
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


def nested(mapping):
    root = {}
    for path, value in mapping.items():
        node = root
        *parts, name = path.split("/")
        for part in parts:
            node = node.setdefault(part, {})
        node[name] = value
    return root


def write_tree(run, node):
    rows = []
    for name, value in node.items():
        if isinstance(value, dict):
            oid = write_tree(run, value)
            mode = "040000 tree"
        else:
            oid = run("hash-object", "--stdin", "--no-filters", "-w", data=value)
            mode = "100644 blob"
        rows.append(f"{mode} {oid}\t{name}\0")
    return run("mktree", "-z", data="".join(rows).encode())
