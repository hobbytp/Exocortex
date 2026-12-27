"""Windows launcher. The guest emits only verified JSON."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .files import _publish_new, directory_lock, sha256
from .release import check_plain
from .wiki_paths import check_local, plain_directory

_SOURCE_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_SLUG_RE = re.compile(r"(?!-)[\w-]+(?:/(?!-)[\w-]+)*")
_CONTENT_HASH_RE = re.compile(r"[0-9a-fA-F]{64}")
_BODY_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_REAL_TITLE_FORBIDDEN = re.compile(r"(?i)(?:\\|(?<![a-z])[a-z]:/|/(?:Users|home|root)/|~/|\.\./|^/)")
_MAX_BUILD_PAGES = 100
_MAX_PAGE_BYTES = 512 * 1024


def _linux(path):
    path = Path(path)
    check_local(path)
    if (not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive)
            or ":" in str(path)[2:] or ".." in path.parts or path.resolve() != path):
        raise ValueError
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


def _run(request, archive=None, lab=None, *, timeout=None):
    guest = _linux(Path(__file__).with_name("wiki_guest.py"))
    # WSL startup and copying the pinned executable can outlast the CLI itself.
    if timeout is None:
        timeout = 300 if lab else 180
    elif type(timeout) is not int or timeout <= 0:
        raise ValueError("timeout must be a positive integer")
    if lab == "@build":
        if archive is None:
            raise ValueError("archive path is required for @build")
        lab_arg = "@build"
    else:
        lab_arg = _linux(lab) if lab else "-"
    cmd = [r"C:\Windows\System32\wsl.exe", "-d", "Ubuntu", "--cd", "/", "--exec",
           "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LC_ALL=C.UTF-8",
           "/usr/bin/timeout", "-k", "2", str(timeout),
           "/usr/bin/unshare", "-Urnmipf", "--kill-child", "--mount-proc", "--",
           "/usr/bin/python3", "-IB", guest, _linux(os.environ["EXO_GBRAIN_BIN"]),
           _linux(archive) if archive else "-", lab_arg]
    result = subprocess.run(cmd, input=json.dumps(request).encode(), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env={"SystemRoot": r"C:\Windows"},
                            timeout=timeout + 10, check=True)
    return json.loads(result.stdout)


def _validate_built_pages(pages, expected_slugs: list[str]) -> list[dict]:
    if not isinstance(pages, list) or len(pages) != len(expected_slugs):
        raise ValueError("unexpected page list returned by snapshot build")
    seen_ids = set()
    for page, expected_slug in zip(pages, expected_slugs):
        if (not isinstance(page, dict)
                or set(page) != {"id", "slug", "title", "content_hash", "body_sha256"}
                or type(page["id"]) is not int or page["id"] <= 0 or page["id"] in seen_ids
                or page["slug"] != expected_slug
                or not isinstance(page["title"], str)
                or not (1 <= len(page["title"]) <= 160)
                or not page["title"].strip() or not page["title"].isprintable()
                or any(ord(ch) < 0x20 for ch in page["title"])
                or _REAL_TITLE_FORBIDDEN.search(page["title"])
                or not isinstance(page["content_hash"], str)
                or not _CONTENT_HASH_RE.fullmatch(page["content_hash"])
                or not isinstance(page["body_sha256"], str)
                or not _BODY_SHA256_RE.fullmatch(page["body_sha256"])):
            raise ValueError("invalid page metadata returned by snapshot build")
        seen_ids.add(page["id"])
    return pages


def build_snapshot(source: str, staged_pages: list[dict], snapshots_dir: Path) -> dict:
    if not isinstance(source, str) or source == "default" or not _SOURCE_RE.fullmatch(source):
        raise ValueError("invalid wiki source id")
    if not isinstance(staged_pages, list) or not staged_pages or len(staged_pages) > _MAX_BUILD_PAGES:
        raise ValueError("staged_pages must be a non-empty list within page limit")
    seen_slugs = set()
    expected_slugs = []
    for item in staged_pages:
        if not isinstance(item, dict) or set(item) != {"slug", "content"}:
            raise ValueError("each staged page must have exact keys slug and content")
        slug, content = item["slug"], item["content"]
        if (not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug) or slug in seen_slugs
                or not isinstance(content, str) or not content.strip() or "\x00" in content):
            raise ValueError("invalid staged page entry")
        if len(content.encode("utf-8")) > _MAX_PAGE_BYTES:
            raise ValueError("staged page exceeds maximum byte limit")
        seen_slugs.add(slug)
        expected_slugs.append(slug)
    snapshots = plain_directory(snapshots_dir, "snapshots_dir")
    if not os.environ.get("EXO_GBRAIN_BIN"):
        raise ValueError("EXO_GBRAIN_BIN must be set")

    timeout = max(300, min(900, 120 + 10 * len(staged_pages)))
    with tempfile.TemporaryDirectory(prefix=".exo-snap-stage-", dir=snapshots.parent) as tmp:
        stage_dir = Path(tmp).resolve(strict=True)
        staged_archive = stage_dir / "snapshot.tar.gz"
        try:
            built_pages = _run({"source": source, "pages": staged_pages},
                               staged_archive, "@build", timeout=timeout)
        except Exception:
            raise ValueError("Wiki snapshot build failed") from None
        try:
            check_plain(staged_archive)
        except FileNotFoundError:
            raise ValueError("Wiki snapshot archive was not created") from None
        if not staged_archive.is_file() or staged_archive.stat().st_size <= 0:
            raise ValueError("Wiki snapshot archive is invalid")
        built_pages = _validate_built_pages(built_pages, expected_slugs)
        snapshot = sha256(staged_archive)
        dest = snapshots / snapshot
        with directory_lock(snapshots):
            try:
                check_plain(dest)
            except FileNotFoundError:
                _publish_new(staged_archive, dest)
                dest.chmod(0o400)
            else:
                if not dest.is_file() or sha256(dest) != snapshot:
                    raise ValueError("existing snapshot digest mismatch")
                dest.chmod(0o400)
    return {"source": source, "snapshot": snapshot, "pages": built_pages}


def invoke(snapshot, source, pages, action, value):
    try:
        if not re.fullmatch("[0-9a-f]{64}", snapshot) or action not in ("search", "read"):
            raise ValueError
        if action == "search" and (not isinstance(value, str) or not value.strip() or value.lstrip().startswith("-")):
            raise ValueError
        if action == "read" and type(value) is not int:
            raise ValueError
        archive = Path(os.environ["EXO_WIKI_SNAPSHOTS"]) / snapshot
        check_local(archive)
        if not archive.is_file():
            raise ValueError
        return _run([snapshot, source, pages, action, value], archive)
    except Exception:
        raise ValueError("Wiki lookup failed") from None
