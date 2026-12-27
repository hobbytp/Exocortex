"""Offline read-only allowlist inspection and snapshot freezing for local Markdown Wikis."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
from urllib.parse import unquote

from .files import _publish_new, staged_file
from .release import check_plain
from .wiki_paths import check_local, plain_directory
from . import wiki_runtime

MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100
FORBIDDEN_DIRS = frozenset({"raw", "attachments", ".git", ".gbrain", ".obsidian", "node_modules"})

_SLUG_RE = re.compile(r"(?!-)[\w-]+(?:/(?!-)[\w-]+)*")
_SOURCE_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_CONTENT_HASH_RE = re.compile(r"[0-9a-fA-F]{64}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_REAL_TITLE_FORBIDDEN = re.compile(r"(?i)(?:\\|(?<![a-z])[a-z]:/|/(?:Users|home|root)/|~/|\.\./|^/)")

_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_CREDENTIAL_ASSIGN_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:api[_-]?key|access[_-]?token|secret(?:[_-]?key)?|password|passwd|"
    r"dashscope_api_key|openai_api_key|anthropic_auth_token)"
    r"""["']?\s*[:=]\s*["']?[^\s"']{8,}"""
)
_CREDENTIAL_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})"
)
_GENERIC_LOCAL_PATH_RE = re.compile(r"(?i)(?:(?<![a-z])[a-z]:[\\/]|/(?:Users|home|root)/|~[/\\])")
_EXTERNAL_URL_RE = re.compile(r'https?://[^\s)>"]+', re.IGNORECASE)
_MARKDOWN_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\(([^)]+)\)"
    r"|^ {0,3}\[[^\]\r\n]+\]:[ \t]*(?:\r?\n[ \t]*)?(<[^>\r\n]+>|\S+)",
    re.MULTILINE,
)
_SENSITIVE_ENV_VARS = ("EXOCORTEX_HOME", "EXO_GBRAIN_BIN", "EXO_WIKI_SNAPSHOTS")


def derive_slug(relative_path: str) -> str:
    """Derive a deterministic canonical slug from a normalized relative POSIX .md path."""
    if (not isinstance(relative_path, str) or not relative_path
            or relative_path != relative_path.strip()
            or not relative_path.isprintable()
            or "\x00" in relative_path or "\\" in relative_path or ":" in relative_path
            or relative_path.startswith("/") or relative_path.endswith("/")):
        raise ValueError("invalid relative markdown path")
    if not relative_path.lower().endswith(".md") or len(relative_path) <= 3:
        raise ValueError("allowlist path must end with .md")
    raw_parts = relative_path.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ValueError("invalid path segment in relative path")

    stem_path = relative_path[:-3]
    segments = []
    for raw_seg in stem_path.split("/"):
        if raw_seg in ("", ".", ".."):
            raise ValueError("invalid slug segment")
        cleaned = re.sub(r"[^\w-]+", "-", raw_seg)
        cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
        if not cleaned or cleaned in (".", ".."):
            raise ValueError("slug segment became empty after normalization")
        segments.append(cleaned)
    slug = "/".join(segments)
    if not _SLUG_RE.fullmatch(slug):
        raise ValueError("derived slug failed validation")
    return slug


def _normalize_allowlist_entry(entry: str) -> tuple[str, list[str]]:
    if (not isinstance(entry, str) or not entry or entry != entry.strip()
            or not entry.isprintable() or "\x00" in entry
            or "\\" in entry or ":" in entry
            or entry.startswith("/") or entry.endswith("/")
            or Path(entry).is_absolute() or bool(PureWindowsPath(entry).drive)):
        raise ValueError("invalid allowlist entry")
    parts = entry.split("/")
    for idx, part in enumerate(parts):
        if part in ("", ".", ".."):
            raise ValueError("invalid allowlist path segment")
        if idx < len(parts) - 1 and part.endswith((" ", ".")):
            raise ValueError("invalid directory name in allowlist entry")
        if part.casefold() in FORBIDDEN_DIRS:
            raise ValueError("forbidden directory in allowlist entry")
        if os.name == "nt" and PureWindowsPath(part).is_reserved():
            raise ValueError("reserved Windows filename in allowlist entry")
    if not parts[-1].lower().endswith(".md") or len(parts[-1]) <= 3:
        raise ValueError("allowlist entry must be a .md file")
    return "/".join(parts), parts


def _sensitive_path_matchers(sensitive_roots: list[Path] | None) -> list[tuple[str, re.Pattern[str]]]:
    candidates: list[tuple[str, str]] = [("home", str(Path.home()))]
    for env_key in _SENSITIVE_ENV_VARS:
        value = os.environ.get(env_key)
        if value and value.strip():
            candidates.append((env_key, value.strip()))
    if sensitive_roots is not None:
        if not isinstance(sensitive_roots, list):
            raise ValueError("sensitive_roots must be a list of paths")
        for root in sensitive_roots:
            if not isinstance(root, (str, Path)):
                raise ValueError("sensitive_roots entries must be paths")
            candidates.append(("sensitive_root", str(root)))

    expanded: list[tuple[str, str]] = []
    for label, raw_str in candidates:
        expanded.append((label, raw_str))
        p = Path(raw_str)
        if p.is_absolute():
            try:
                check_local(p)
                resolved = str(p.resolve())
            except (OSError, ValueError):
                resolved = ""
            if resolved and resolved != raw_str:
                expanded.append((label, resolved))

    matchers: list[tuple[str, re.Pattern[str]]] = []
    seen_patterns: set[str] = set()

    def _add(label: str, pattern_str: str, flags: int) -> None:
        key = f"{flags}:{pattern_str}"
        if key not in seen_patterns:
            seen_patterns.add(key)
            matchers.append((label, re.compile(pattern_str, flags)))

    for label, raw_str in expanded:
        win_match = re.match(r"^([A-Za-z]):[\\/](.+)$", raw_str)
        if win_match:
            drive = win_match.group(1).lower()
            segs = [s for s in re.split(r"[\\/]+", win_match.group(2)) if s]
            if not segs:
                continue
            win_pat = (
                r"(?<![A-Za-z0-9_])"
                + re.escape(drive)
                + r":(?:\\{1,2}|/)"
                + r"(?:\\{1,2}|/)".join(re.escape(seg) for seg in segs)
                + r"(?=$|[^A-Za-z0-9_])"
            )
            wsl_pat = (
                r"(?<![A-Za-z0-9_])/mnt/"
                + re.escape(drive)
                + "/"
                + "/".join(re.escape(seg) for seg in segs)
                + r"(?=$|[^A-Za-z0-9_])"
            )
            _add(label, win_pat, re.IGNORECASE)
            _add(label, wsl_pat, re.IGNORECASE)
            continue

        if raw_str.startswith("/"):
            segs = [s for s in raw_str.split("/") if s]
            if not segs:
                continue
            posix_pat = r"(?<![A-Za-z0-9_])/" + "/".join(re.escape(seg) for seg in segs) + r"(?=$|[^A-Za-z0-9_])"
            wsl_match = re.match(r"^/mnt/([A-Za-z])/(.+)$", raw_str)
            if wsl_match:
                _add(label, posix_pat, re.IGNORECASE)
                drive = wsl_match.group(1).lower()
                wsegs = [s for s in wsl_match.group(2).split("/") if s]
                if wsegs:
                    win_pat = (
                        r"(?<![A-Za-z0-9_])"
                        + re.escape(drive)
                        + r":(?:\\{1,2}|/)"
                        + r"(?:\\{1,2}|/)".join(re.escape(seg) for seg in wsegs)
                        + r"(?=$|[^A-Za-z0-9_])"
                    )
                    _add(label, win_pat, re.IGNORECASE)
            else:
                _add(label, posix_pat, 0)

    return matchers


def _extract_link_target(raw_inside: str) -> str:
    target = raw_inside.strip()
    if target.startswith("<") and ">" in target:
        return target[1:target.index(">")].strip()
    target = re.sub(r"""\s+["'][^"']*["']\s*$""", "", target).strip()
    return target


def _resolve_relative_link(base_rel: str, target_path: str) -> str | None:
    if target_path.startswith("/") or "\\" in target_path or ":" in target_path:
        return None
    parts = list(PurePosixPath(base_rel).parent.parts)
    if parts == ["."]:
        parts = []
    for seg in target_path.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts) if parts else None


def inspect_allowlist(
    wiki_root: Path,
    allowlist: list[str],
    *,
    sensitive_roots: list[Path] | None = None,
) -> dict:
    """Read-only validation and offline DLP/link inspection of an allowlisted Markdown batch."""
    root = plain_directory(wiki_root, "wiki_root", wsl_input=True)
    if not isinstance(allowlist, list) or not allowlist or len(allowlist) > MAX_PAGES:
        raise ValueError("allowlist must be a non-empty list within page limit")

    seen_paths: set[str] = set()
    seen_slugs: set[str] = set()
    seen_identities: set[tuple[int, int]] = set()
    total_bytes = 0
    loaded: list[tuple[str, str, bytes, str]] = []

    for raw_entry in allowlist:
        rel, parts = _normalize_allowlist_entry(raw_entry)
        if rel in seen_paths:
            raise ValueError(f"duplicate allowlist path: {rel}")
        slug = derive_slug(rel)
        if slug in seen_slugs:
            raise ValueError(f"duplicate derived slug: {slug}")

        cur = root
        for idx, part in enumerate(parts):
            cur = cur / part
            try:
                check_plain(cur)
            except FileNotFoundError:
                raise ValueError(f"allowlisted path does not exist: {rel}") from None
            info = cur.lstat()
            if idx < len(parts) - 1:
                if not stat.S_ISDIR(info.st_mode):
                    raise ValueError(f"expected directory component: {rel}")
            else:
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError(f"allowlisted path is not a regular file: {rel}")

        resolved = cur.resolve(strict=True)
        if resolved != cur or not resolved.is_relative_to(root):
            raise ValueError(f"allowlisted path escaped wiki root: {rel}")

        info = cur.lstat()
        if info.st_ino:
            identity = (info.st_dev, info.st_ino)
            if identity in seen_identities:
                raise ValueError(f"duplicate underlying file in allowlist: {rel}")
            seen_identities.add(identity)

        if info.st_size <= 0 or info.st_size > MAX_FILE_BYTES:
            raise ValueError(f"allowlisted file size out of bounds: {rel}")
        raw = cur.read_bytes()
        if len(raw) == 0 or len(raw) > MAX_FILE_BYTES:
            raise ValueError(f"allowlisted file size out of bounds: {rel}")
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError("total allowlist byte size exceeds limit")

        file_sha256 = hashlib.sha256(raw).hexdigest()
        seen_paths.add(rel)
        seen_slugs.add(slug)
        loaded.append((rel, slug, raw, file_sha256))

    allowlist_set = seen_paths
    sensitive_matchers = _sensitive_path_matchers(sensitive_roots)

    pages: list[dict] = []
    blockers: list[dict] = []
    warnings: list[dict] = []
    staged_candidates: list[dict] = []

    for rel, slug, raw, file_sha256 in loaded:
        pages.append({
            "relative_path": rel,
            "slug": slug,
            "bytes": len(raw),
            "sha256": file_sha256,
        })
        file_blockers: list[dict] = []

        if b"\x00" in raw:
            file_blockers.append({
                "relative_path": rel,
                "code": "binary_or_nul",
                "detail": "NUL byte detected in file",
            })
            blockers.extend(file_blockers)
            continue

        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            file_blockers.append({
                "relative_path": rel,
                "code": "invalid_utf8",
                "detail": "file is not valid UTF-8",
            })
            blockers.extend(file_blockers)
            continue

        if text.lstrip("\ufeff").strip() == "":
            file_blockers.append({
                "relative_path": rel,
                "code": "empty_content",
                "detail": "file contains no non-whitespace content",
            })

        if _PRIVATE_KEY_RE.search(text):
            file_blockers.append({
                "relative_path": rel,
                "code": "private_key",
                "detail": "private key block detected",
            })

        if _CREDENTIAL_ASSIGN_RE.search(text) or _CREDENTIAL_TOKEN_RE.search(text):
            file_blockers.append({
                "relative_path": rel,
                "code": "credential_pattern",
                "detail": "credential or token pattern detected (redacted)",
            })

        matched_labels: list[str] = []
        for label, pattern in sensitive_matchers:
            if pattern.search(text) and label not in matched_labels:
                matched_labels.append(label)
        if matched_labels:
            file_blockers.append({
                "relative_path": rel,
                "code": "host_sensitive_path",
                "detail": f"host sensitive path detected (redacted: {', '.join(matched_labels)})",
            })

        local_matches = _GENERIC_LOCAL_PATH_RE.findall(text)
        if local_matches:
            warnings.append({
                "relative_path": rel,
                "code": "generic_local_path",
                "detail": f"generic local filesystem path pattern detected ({len(local_matches)} match(es))",
            })

        url_matches = _EXTERNAL_URL_RE.findall(text)
        if url_matches:
            warnings.append({
                "relative_path": rel,
                "code": "external_url",
                "detail": f"{len(url_matches)} external URL(s) detected",
            })

        outside_targets: set[str] = set()
        for match in _MARKDOWN_LINK_RE.finditer(text):
            target = _extract_link_target(match.group(1) or match.group(2))
            if not target or re.match(r"(?i)^(?:https?://|mailto:|tel:)", target):
                continue
            path_part = target.split("#", 1)[0].split("?", 1)[0].strip()
            if not path_part:
                continue
            decoded_target = unquote(path_part)
            resolved_rel = _resolve_relative_link(rel, decoded_target)
            if resolved_rel is None or resolved_rel not in allowlist_set:
                outside_targets.add(decoded_target)
        if outside_targets:
            warnings.append({
                "relative_path": rel,
                "code": "outside_link",
                "detail": f"{len(outside_targets)} target(s) outside allowlist",
            })

        blockers.extend(file_blockers)
        if not file_blockers:
            staged_candidates.append({
                "slug": slug,
                "content": text,
                "relative_path": rel,
                "sha256": file_sha256,
            })

    ok = len(blockers) == 0
    return {
        "wiki_root": str(root),
        "ok": ok,
        "pages": pages,
        "blockers": blockers,
        "warnings": warnings,
        "staged": staged_candidates if ok else [],
    }


def _validate_real_page(page: dict) -> None:
    try:
        from . import wiki as _wiki
    except Exception:
        _wiki = None
    if _wiki is not None and hasattr(_wiki, "validate_page"):
        _wiki.validate_page(page, synthetic=False)

    if (not isinstance(page, dict)
            or set(page) != {"id", "slug", "title", "content_hash", "body_sha256"}
            or type(page["id"]) is not int or page["id"] <= 0
            or not isinstance(page["slug"], str) or not _SLUG_RE.fullmatch(page["slug"])
            or not isinstance(page["title"], str)
            or not (1 <= len(page["title"]) <= 160)
            or not page["title"].strip() or not page["title"].isprintable()
            or any(ord(ch) < 0x20 for ch in page["title"])
            or _REAL_TITLE_FORBIDDEN.search(page["title"])
            or not isinstance(page["content_hash"], str)
            or not _CONTENT_HASH_RE.fullmatch(page["content_hash"])
            or not isinstance(page["body_sha256"], str)
            or not _SHA256_RE.fullmatch(page["body_sha256"])):
        raise ValueError("invalid real-mode wiki page metadata")


def _validate_catalog_out(catalog_out: Path, snapshots: Path, wiki_root: Path) -> Path:
    if not isinstance(catalog_out, (str, Path)):
        raise ValueError("catalog_out must be a path")
    target = Path(catalog_out)
    if (not target.is_absolute() or ".." in target.parts
            or not target.name or target.name in (".", "..")):
        raise ValueError("catalog_out must be an absolute file path")
    if os.name == "nt" and (target.is_reserved() or ":" in target.name
                            or target.name.endswith((" ", ".")) or ":" in str(target)[2:]):
        raise ValueError("invalid Windows catalog_out path")
    parent = plain_directory(target.parent, "catalog_out parent")
    canonical = parent / target.name
    if canonical.is_relative_to(snapshots) or canonical.is_relative_to(wiki_root):
        raise ValueError("catalog_out must be outside snapshots_dir and wiki_root")
    try:
        check_plain(canonical)
    except FileNotFoundError:
        pass
    else:
        raise ValueError("catalog_out already exists")
    return canonical


def freeze_snapshot(
    wiki_root: Path,
    allowlist: list[str],
    source: str,
    snapshots_dir: Path,
    catalog_out: Path,
    *,
    accept_warnings: bool = False,
    sensitive_roots: list[Path] | None = None,
) -> dict:
    """Inspect allowlist, build a single-source frozen snapshot, and atomically write its catalog."""
    if not isinstance(source, str) or source == "default" or not _SOURCE_RE.fullmatch(source):
        raise ValueError("invalid wiki source id")
    if type(accept_warnings) is not bool:
        raise ValueError("accept_warnings must be a boolean")

    root = plain_directory(wiki_root, "wiki_root", wsl_input=True)
    snapshots = plain_directory(snapshots_dir, "snapshots_dir")
    if snapshots.is_relative_to(root) or root.is_relative_to(snapshots):
        raise ValueError("snapshots_dir must not overlap wiki_root")
    catalog_path = _validate_catalog_out(catalog_out, snapshots, root)

    report = inspect_allowlist(root, allowlist, sensitive_roots=sensitive_roots)
    if not report["ok"]:
        codes = ", ".join(sorted({item["code"] for item in report["blockers"]}))
        raise ValueError(f"snapshot blocked by inspection: {codes}")
    if report["warnings"] and not accept_warnings:
        codes = ", ".join(sorted({item["code"] for item in report["warnings"]}))
        raise ValueError(f"snapshot has unaccepted warnings: {codes}")

    staged_input = [{"slug": item["slug"], "content": item["content"]} for item in report["staged"]]
    built = wiki_runtime.build_snapshot(source, staged_input, snapshots)
    if (not isinstance(built, dict)
            or built.get("source") != source
            or not isinstance(built.get("snapshot"), str)
            or not _SHA256_RE.fullmatch(built["snapshot"])
            or not isinstance(built.get("pages"), list)
            or len(built["pages"]) != len(report["staged"])):
        raise ValueError("invalid build_snapshot result")

    seen_ids: set[int] = set()
    for page, staged_item in zip(built["pages"], report["staged"]):
        _validate_real_page(page)
        if page["slug"] != staged_item["slug"] or page["id"] in seen_ids:
            raise ValueError("built page identity mismatch")
        seen_ids.add(page["id"])

    catalog = {
        "source": source,
        "snapshot": built["snapshot"],
        "pages": built["pages"],
        "source_files": [
            {
                "slug": item["slug"],
                "relative_path": item["relative_path"],
                "sha256": item["sha256"],
            }
            for item in report["staged"]
        ],
        "warnings": report["warnings"],
    }

    payload = json.dumps(catalog, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with staged_file(catalog_path) as stage:
        stage.write_text(payload, encoding="utf-8")
        _publish_new(stage, catalog_path)
    return catalog
