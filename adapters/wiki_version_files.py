from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import unicodedata
from urllib.parse import unquote

from exo import wiki_snapshot as wiki
from exo.release import check_plain
from exo.storage import directory_id
from exo.wiki_paths import check_local
from adapters.wiki_ctl import load_allowlist

MIB = 1024 * 1024
V1_LIMITS = {"markdown": (100, 512 * 1024, 10 * MIB), "image": (100, 10 * MIB, 50 * MIB)}
SAVE_LIMITS = V1_LIMITS.copy()
TYPES = {".md": "markdown", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}
SIGNATURES = {"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff"}
PROTECTED = wiki.FORBIDDEN_DIRS | {".exo-local", ".ssh", ".gnupg", ".codex", ".claude"}
ROOT = Path(__file__).resolve().parents[1]


class Refused(Exception):
    def __init__(self, code, **details):
        self.report = dict(error=code, **details)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def binding(path):
    name = path.as_posix()
    if os.name == "nt":
        if path.drive.startswith("\\\\"):
            name = "//wsl.localhost/Ubuntu/" + "/".join(path.parts[1:])
        else:
            name = path.resolve(strict=True).as_posix()
    return dict(path=sha(name.encode()), identity=sha(encode(directory_id(path))))


def component(name):
    if (not name or not name.isprintable() or name.endswith((" ", "."))
            or len(name.encode("utf-16-le")) > 2 * 255
            or re.search(r'[<>:"/\\|?*]|~[0-9]', name) or PureWindowsPath(name).is_reserved()
            or name.casefold() in PROTECTED - {"attachments"} or wiki._CREDENTIAL_TOKEN_RE.search(name)
            or wiki._CREDENTIAL_ASSIGN_RE.search(name)):
        raise Refused("unsafe_path")


def path_too_long(path):
    if os.name != "nt" or len(str(path).encode("utf-16-le")) < 2 * 260:
        return False
    import ctypes
    enabled = getattr(ctypes.windll.ntdll, "RtlAreLongPathsEnabled", None)
    return not (enabled and enabled())


def local(path, *, source=False):
    if not path.is_absolute() or not path.name or path.anchor.startswith("//"):
        raise Refused("absolute_local_path_required")
    for part in path.parts[1:]:
        component(part)
    check_local(path, wsl_input=source)
    if path.resolve() != path:
        raise Refused("noncanonical_path")


def isolated(*paths):
    protected = [ROOT, Path.home() / ".gbrain"]
    for key in ("EXOCORTEX_STATE_DIR", "EXOCORTEX_MEMORY_DIR", "EXO_WIKI_SNAPSHOTS",
                "GBRAIN_HOME", "GBRAIN_DIR", "EXOCORTEX_HOME"):
        if os.environ.get(key):
            protected.append(Path(os.environ[key]).absolute())
    for path in paths:
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in protected):
            raise Refused("overlap")
        protected.append(path)


def outside_checkout(path):
    for parent in path.parents:
        if os.path.lexists(parent / ".git") or (os.path.lexists(parent / "HEAD")
                                                and os.path.lexists(parent / "objects")):
            raise Refused("inside_repository")


def regular(path):
    check_plain(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not info.st_ino or info.st_nlink != 1:
        raise Refused("unsafe_file")
    return info


def selection(path, repo):
    if path is None:
        return []
    isolated(repo, path)
    local(path, source=True)
    if regular(path).st_size > MIB:
        raise Refused("list_too_large")
    return load_allowlist(path)


def validate_names(names):
    seen = {}
    for name in names:
        if not isinstance(name, str) or name != name.strip() or len(name.encode()) > 4096:
            raise Refused("unsafe_path")
        parts = name.split("/")
        suffix = Path(parts[-1]).suffix.lower()
        if suffix not in TYPES or len(parts) > 100:
            raise Refused("unsupported_file")
        prefix = ()
        for i, part in enumerate(parts):
            component(part)
            if suffix == ".md" and part.casefold() == "attachments":
                raise Refused("unsafe_path")
            prefix += (unicodedata.normalize("NFC", part.casefold()),)
            if prefix in seen and (seen[prefix] != part or i == len(parts) - 1):
                raise Refused("path_collision")
            seen[prefix] = part if i < len(parts) - 1 else None


def kind(name):
    return TYPES[Path(name).suffix.lower()]


def group(name):
    return "markdown" if kind(name) == "markdown" else "image"


def load(root, names, limits, read):
    if len(names) > sum(limit[0] for limit in limits.values()):
        raise Refused("file_count")
    validate_names(names)
    totals = Counter()
    counts = Counter(map(group, names))
    if not counts["markdown"] or any(counts[key] > limits[key][0] for key in counts):
        raise Refused("file_count")
    data = {}
    issues = Counter()
    for name in sorted(names):
        key = group(name)
        _, per_file, total = limits[key]
        limit = min(per_file, total - totals[key])
        try:
            raw = read(root, name, limit)
        except FileNotFoundError:
            issues[name, "missing"] += 1
            continue
        if not 0 < len(raw) <= limit:
            issues[name, key + "_size"] += 1
            continue
        totals[key] += len(raw)
        data[name] = raw
    if issues:
        raise Refused("invalid_files", issues=diagnostics(issues))
    return data


def read_local(root, name, limit):
    path = root / name
    check_local(path, wsl_input=True)
    before = regular(path)
    if path.resolve(strict=True).parts[len(root.parts):] != tuple(name.split("/")):
        raise Refused("path_alias")
    if before.st_size > limit:
        return b""
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    after = regular(path)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or len(data) != before.st_size):
        raise Refused("input_changed")
    return data


def diagnostics(counts):
    return [dict(path=p, code=c, count=n) for (p, c), n in sorted(counts.items()) if n]


def reference(name, target, data):
    if re.search(r"[{}\x00]|<%|\$\(", target):
        return "dynamic_target"
    if re.match(r"(?i)^(?:https?:)?//[^/?#\s]+", target):
        return
    path = re.split("[?#]", target, 1)[0]
    if not path and target:
        return
    if not path or re.search(r"%(?![a-fA-F0-9]{2})|%2[fF]|%5[cC]", path):
        return "invalid_link"
    try:
        decoded = unquote(path, errors="strict")
    except UnicodeError:
        return "invalid_link"
    if not decoded.isprintable() or re.search(r"%[a-fA-F0-9]{2}|[{}]", decoded):
        return "invalid_link"
    resolved = wiki._resolve_relative_link(name, decoded)
    if not resolved:
        return "unsafe_link"
    if resolved not in data:
        return "unapproved"


LINK = re.compile(r"\]\(([^\r\n)]*)\)|^ {0,3}\[[^\]\r\n]+\]:[ \t]*(?:\r?\n[ \t]*)?(<[^>\r\n]+>|\S+)", re.M)
DEFINITION = re.compile(r"^ {0,3}\[([^\]\r\n]+)\]:(?=[ \t]*(?:\r?\n[ \t]*)?\S)", re.M)
SHORT_IMAGE = re.compile(r"!\[([^\[\]\r\n]*)\](?![\[(])")
REFERENCE = re.compile(r"\[([^\[\]\r\n]*)\]\[([^\[\]\r\n]*)\]")
URL_USERINFO = re.compile(r"//[^/?#\s<>]*@")
UNSUPPORTED = re.compile(
    r"(?i)<(?:img|iframe|audio|video|embed|object|script|link|source|svg|picture|a)(?:\s|/?>)"
    r"|!\[\[|\{\{|\]\([^)\r\n]*\r?$", re.M,
)


def manifest(source, owner, data, *, saving=False):
    issues = Counter()
    warnings = Counter()
    files = []
    sensitive = wiki._sensitive_path_matchers(None) if saving else []
    for name, raw in data.items():
        file_type = kind(name)
        files.append(dict(path=name, type=file_type, bytes=len(raw), sha256=sha(raw)))
        if file_type != "markdown":
            if not raw.startswith(SIGNATURES[file_type]):
                issues[name, "image_signature"] += 1
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            issues[name, "invalid_utf8"] += 1
            continue
        if "\x00" in text or not text.strip():
            issues[name, "invalid_text"] += 1
        for code, pattern in (("private_key", wiki._PRIVATE_KEY_RE),
                              ("credential", wiki._CREDENTIAL_ASSIGN_RE),
                              ("credential", wiki._CREDENTIAL_TOKEN_RE),
                              ("credential", URL_USERINFO),
                              ("unsupported", UNSUPPORTED)):
            issues[name, code] += len(pattern.findall(text))
        if any(pattern.search(text) for _, pattern in sensitive):
            issues[name, "host_sensitive_path"] += 1
        warnings[name, "external_url"] += len(wiki._EXTERNAL_URL_RE.findall(text))
        labels = {label.casefold() for label in DEFINITION.findall(text)}
        for label in SHORT_IMAGE.findall(text):
            if label.casefold() not in labels:
                issues[name, "undefined_reference"] += 1
        for title, label in REFERENCE.findall(text):
            if (label or title).casefold() not in labels:
                issues[name, "undefined_reference"] += 1
        for match in LINK.finditer(text):
            target = wiki._extract_link_target(match[1] or match[2] or "")
            if target.startswith("//"):
                warnings[name, "external_url"] += 1
            problem = reference(name, target, data)
            if problem:
                issues[name, problem] += 1
    if any(issues.values()):
        raise Refused("blocked", issues=diagnostics(issues))
    return dict(format=1, rules=1, limits=1, source=source, binding=owner,
                files=files, warnings=diagnostics(warnings))
