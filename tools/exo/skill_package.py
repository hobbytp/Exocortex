"""Inspect one untrusted skill directory as data, without following links or running code."""
from dataclasses import dataclass
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import unicodedata
from urllib.parse import unquote

from . import wiki_snapshot as wiki
from .archive import Refused, encode, sha
from .release import check_plain
from .wiki_paths import check_local

MAX_BYTES = 10 * 1024 * 1024
MAX_ITEMS = 512
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DETAILS = {"origin", "when", "avoid", "requires", "example"}
SCRIPT = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".wsf", ".exe", ".com", ".dll",
          ".sh", ".bash", ".zsh", ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl"}
LINK = re.compile(
    r"\[[^\[\]]*\]\(([^)]*)(?:\)|\Z)"
    r"|^ {0,3}\[[^\]\r\n]+\]:[ \t]*(?:\r?\n[ \t]*)?(<[^>\r\n]+>|\S+)", re.M)
SECRET = re.compile(
    r"""(?i)(?:authorization["']?\s*[:=]\s*["']?(?:bearer|basic|token)\s+\S+"""
    r"""|(?:token|password|passwd|secret|private[_-]?key|api[_-]?key)["']?\s*[:=]\s*["']?[^\s"']+"""
    r"""|github_pat_[a-z0-9_]{20,}|gh[pousr]_[a-z0-9]{20,}|\b[a-z]+://[^/\s:@]+:[^/\s@]+@)"""
)


@dataclass
class Bundle:
    manifest: dict
    data: dict[str, bytes]


def clean(text, path=None):
    flat = text.replace("\r", "").replace("\n", "").replace("\t", "")
    if "AKIA" not in flat and not any(marker in text for marker in ":=-_"):
        return
    if any(pattern.search(text) or (flat != text and pattern.search(flat)) for pattern in
           (wiki._CREDENTIAL_TOKEN_RE, wiki._CREDENTIAL_ASSIGN_RE, wiki._PRIVATE_KEY_RE, SECRET)):
        raise Refused("credential", **({"path": path} if path else {}))


def field(text):
    if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text) > 1024:
        raise Refused("invalid_metadata")
    clean(text)
    return text


def validate_paths(paths):
    seen = set()
    for name in paths:
        clean(name)
        parts = name.split("/")
        key = unicodedata.normalize("NFC", name.casefold())
        if key in seen or len(parts) > 100 or len(name.encode()) > 4096:
            raise Refused("path_collision")
        seen.add(key)
        for part in parts:
            if (not part or not part.isprintable() or part.endswith((" ", "."))
                    or part.casefold() in {".git", ".hg", ".svn", ".bzr"} or PureWindowsPath(part).is_reserved()
                    or re.search(r'[<>:"\\|?*]|~[0-9]', part)
                    or len(part.encode("utf-16-le")) > 510):
                raise Refused("unsafe_path")
    for key in seen:
        parent, slash, leaf = key.rpartition("/")
        if leaf == "head" and parent + slash + "objects" in seen:
            raise Refused("inside_repository")


if os.name == "nt":
    import ctypes
    from ctypes import wintypes as w

    class Stream(ctypes.Structure):
        _fields_ = [("size", ctypes.c_longlong), ("name", w.WCHAR * (260 + 36))]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FindFirstStreamW.argtypes = [w.LPCWSTR, w.DWORD, w.LPVOID, w.DWORD]
    kernel.FindFirstStreamW.restype = w.HANDLE
    kernel.FindNextStreamW.argtypes = [w.HANDLE, w.LPVOID]
    kernel.FindClose.argtypes = [w.HANDLE]


def check_streams(path):
    if os.name != "nt":
        return
    info = Stream()
    handle = kernel.FindFirstStreamW(str(path), 0, ctypes.byref(info), 0)
    if handle == w.HANDLE(-1).value:
        if ctypes.get_last_error() in (38, 87):  # empty directory or no stream support
            return
        raise Refused("unreadable_stream")
    try:
        if (info.name != "::$DATA" or kernel.FindNextStreamW(handle, ctypes.byref(info))
                or ctypes.get_last_error() != 38):
            raise Refused("alternate_stream")
    finally:
        kernel.FindClose(handle)


def inventory(root):
    entries = {}

    def visit(folder):
        check_local(folder)
        check_streams(folder)
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if len(entries) >= MAX_ITEMS:
                raise Refused("too_many_entries", limit=MAX_ITEMS)
            validate_paths([name])
            try:
                check_plain(path)
            except ValueError:
                raise Refused("unsafe_file", path=name) from None
            info = path.lstat()
            entries[name] = stamp(info)
            if stat.S_ISDIR(info.st_mode):
                visit(path)
            else:
                check_streams(path)

    visit(root)
    validate_paths(entries)
    return entries


def stamp(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size, info.st_mode, info.st_nlink


def scan(root, details):
    before = inventory(root)
    data, executable = {}, set()
    left = MAX_BYTES - len(encode(details))
    for name, identity in before.items():
        if stat.S_ISDIR(identity[4]):
            continue
        path = root / name
        check_local(path)
        if identity[3] > left:
            raise Refused("package_too_large", limit=MAX_BYTES)
        with path.open("rb") as stream:
            if stamp(os.fstat(stream.fileno())) != identity:
                raise Refused("input_changed")
            raw = stream.read(identity[3] + 1)
        if len(raw) != identity[3] or stamp(path.lstat()) != identity:
            raise Refused("input_changed")
        if os.name != "nt" and identity[4] & 0o111:
            executable.add(name)
        left -= len(raw)
        data[name] = raw
    if before != inventory(root):
        raise Refused("input_changed")
    return bundle(data, before.keys() - data.keys(), executable, details)


def frontmatter(raw):
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeError:
        raise Refused("invalid_entry") from None
    head, sep, body = text[4:].partition("\n---\n")
    if not text.startswith("---\n") or not sep or not body.strip() or "\0" in text:
        raise Refused("invalid_entry")
    values = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if colon and key.rstrip() in ("name", "description"):
            key = key.rstrip()
            if key in values or not value.startswith((" ", "\t")):
                raise Refused("invalid_entry")
            value = value.strip()
            if value.startswith('"'):
                try:
                    value = json.loads(value)
                except ValueError:
                    raise Refused("invalid_entry") from None
            elif value.startswith("'"):
                if not re.fullmatch(r"'(?:[^']|'')*'", value):
                    raise Refused("invalid_entry")
                value = value[1:-1].replace("''", "'")
            else:
                value = re.split(r"\s#", value, 1)[0].rstrip()
                if (re.match(r"[][{}>#|&*!%@]|[-?:](?:\s|$)", value) or re.search(r":(?:\s|$)", value)
                        or re.fullmatch(r"(?i)null|~|true|false|[-+]?[0-9]+(?:\.[0-9]+)?", value)):
                    raise Refused("invalid_entry")
            if not value.strip():
                raise Refused("invalid_entry")
            values[key] = field(value)
    if not NAME.fullmatch(values.get("name", "")) or "description" not in values:
        raise Refused("invalid_entry")
    return values


def references(name, text, names):
    for match in LINK.finditer(text):
        if match[1] is not None and not match[0].endswith(")"):
            raise Refused("missing_reference", path=name)
        target = wiki._extract_link_target(match[1] or match[2] or "")
        if target.lower().startswith(("https://", "http://", "mailto:", "#")):
            continue
        local = unquote(target.split("#", 1)[0].split("?", 1)[0])
        if wiki._resolve_relative_link(name, local) not in names:
            raise Refused("missing_reference", path=name)


def bundle(data, directories, executable, details):
    if "SKILL.md" not in data or not isinstance(details, dict) or details.keys() - DETAILS:
        raise Refused("invalid_entry")
    for text in details.values():
        field(text)
    names = data.keys() | set(directories)
    if len(names) > MAX_ITEMS or sum(map(len, data.values())) + len(encode(details)) > MAX_BYTES:
        raise Refused("package_too_large")
    validate_paths(names)
    files, risks = [], ["plaintext_history"]
    for name in sorted(names):
        if name not in data:
            files.append(dict(path=name, kind="dir"))
            continue
        raw = data[name]
        if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
            raise Refused("lfs_pointer", path=name)
        text = raw.decode("utf-8", errors="replace")
        clean(text, name)
        if "\0" in text:
            # ASCII credential markers in UTF-16/32 have interleaved zero bytes.
            clean(text.replace("\0", ""), name)
        if "\ufffd" in text or "\0" in text or Path(name).suffix.lower() in (".zip", ".bin", ".pdf"):
            risks.append("opaque:" + name)
        if Path(name).suffix.lower() in SCRIPT or name in executable or raw.startswith(b"#!"):
            risks.append("script:" + name)
        if name.lower().endswith(".md"):
            references(name, text, names)
        files.append(dict(path=name, kind="file", bytes=len(raw), sha256=sha(raw),
                          executable=name in executable))
    return Bundle(dict(format=1, **frontmatter(data["SKILL.md"]), details=details,
                       files=files, risks=risks), data)
