"""Host-side control CLI for read-only local Wiki snapshots and per-call grants.

Stdlib-only. Never auto-publishes skills and never prints raw Markdown bodies.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from exo.files import _publish_new, directory_lock, staged_file
from exo.protocol import Arguments, emit, strict_json, valid_id
from exo.release import WIKI, active_entries, active_entry, check_plain, location_id
from exo.storage import child, directory_id
from exo.wiki_paths import check_local, wiki_state

CODEX_CONFIG_TEMPLATE = (
    "[features]\n"
    "memories = false\n"
    "\n"
    "[memories]\n"
    "generate_memories = false\n"
    "use_memories = false\n"
)

BOUNDARY_NOTICE = (
    "Review the active Codex model endpoint and login configuration, and confirm that only "
    "maintainer-approved low-sensitivity pages are included in the allowlist before preview, "
    "publish, or real Wiki queries. Selected page titles and bodies are sent to the configured "
    "model endpoint; do not expose sensitive pages to unapproved external endpoints."
)

_QUERY_RE = re.compile(r"(?!-)[^/\\:]{1,256}")
_BODY_KEYS = frozenset({"body", "content", "markdown", "raw", "text"})


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _overlaps(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _path_exists_lstat(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _validate_new_or_existing_dir(raw: Path | str, label: str) -> tuple[Path, bool]:
    """Validate an absolute canonical directory path without creating it."""
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError(f"{label} must be an absolute path")
    if path == path.parent:
        raise ValueError(f"{label} cannot be a filesystem root")
    check_local(path)
    tail = path.parts[1:] if path.anchor else path.parts
    if any(part in ("", ".", "..") or ":" in part for part in tail):
        raise ValueError(f"{label} must be a canonical path without traversal")
    probe = path
    missing: list[str] = []
    while True:
        try:
            probe.lstat()
            break
        except FileNotFoundError:
            missing.append(probe.name)
            parent = probe.parent
            if parent == probe:
                raise ValueError(f"{label} parent does not exist")
            probe = parent
    check_plain(probe)
    if not probe.is_dir():
        raise ValueError(f"{label} ancestor is not a directory")
    resolved_ancestor = probe.resolve(strict=True)
    if resolved_ancestor != probe:
        raise ValueError(f"{label} must not traverse links or non-canonical paths")
    canonical = resolved_ancestor
    for name in reversed(missing):
        canonical = canonical / name
    if canonical.resolve() != canonical:
        raise ValueError(f"{label} must be canonical")
    return canonical, len(missing) == 0


def _require_existing_dir(raw: Path | str, label: str) -> Path:
    canonical, exists = _validate_new_or_existing_dir(raw, label)
    if not exists:
        raise ValueError(f"{label} does not exist")
    directory_id(canonical)
    return canonical


def _create_plain_dir(canonical: Path) -> Path:
    missing: list[str] = []
    probe = canonical
    while not _path_exists_lstat(probe):
        missing.append(probe.name)
        probe = probe.parent
    check_plain(probe)
    if not probe.is_dir():
        raise ValueError(f"ancestor is not a directory: {probe.name}")
    current = probe
    for name in reversed(missing):
        current = current / name
        current.mkdir(mode=0o700, exist_ok=True)
        check_plain(current)
    check_plain(canonical)
    if not canonical.is_dir() or canonical.resolve(strict=True) != canonical:
        raise ValueError("directory failed canonical verification")
    directory_id(canonical)
    return canonical


def _require_existing_file(raw: Path | str, label: str, *, require_absolute: bool = False) -> Path:
    path = Path(raw)
    if require_absolute and not path.is_absolute():
        raise ValueError(f"{label} must be an absolute path")
    check_local(path)
    if not path.is_file():
        raise ValueError(f"{label} must be a regular file")
    resolved = path.resolve(strict=True)
    if require_absolute and resolved != path:
        raise ValueError(f"{label} must be canonical without links")
    return resolved


def _validate_output_file(raw: Path | str, label: str) -> Path:
    path = Path(raw)
    check_local(path)
    if not path.name or path.name in (".", ".."):
        raise ValueError(f"{label} must specify a filename")
    parent_raw = path.parent if path.is_absolute() else (Path.cwd() / path.parent)
    parent, _ = _validate_new_or_existing_dir(parent_raw, f"{label} parent")
    target = parent / path.name
    if _path_exists_lstat(target):
        raise ValueError(f"{label} already exists")
    return target


def _write_bytes_atomic(path: Path, data: bytes, *, replace=False) -> None:
    check_plain(path.parent)
    if not path.parent.is_dir():
        raise ValueError("destination parent is not a directory")
    if _path_exists_lstat(path):
        check_plain(path)
        if path.is_dir():
            raise ValueError(f"cannot overwrite directory: {path.name}")
    with staged_file(path) as stage:
        stage.write_bytes(data)
        if replace:
            os.replace(stage, path)
        else:
            _publish_new(stage, path)


def _validate_manifest_data(manifest: dict) -> dict:
    from exo.wiki import validate_manifest_data

    return validate_manifest_data(manifest)


def _parse_codex_memories_disabled(config_path: Path) -> bool:
    check_plain(config_path)
    if not config_path.is_file():
        raise ValueError("Codex config.toml must be a regular file")
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required to inspect Codex config.toml")
    text = config_path.read_bytes().decode("utf-8-sig")
    data = tomllib.loads(text)
    features = data.get("features")
    memories = data.get("memories")
    return (
        isinstance(features, dict)
        and features.get("memories") is False
        and isinstance(memories, dict)
        and memories.get("generate_memories") is False
        and memories.get("use_memories") is False
    )


def codex_memories_disabled(codex_home: Path) -> bool:
    """Return True iff <codex_home>/config.toml explicitly disables all Codex memories."""
    codex_dir = Path(codex_home)
    check_local(codex_dir)
    check_plain(codex_dir)
    if not codex_dir.is_dir() or codex_dir.resolve(strict=True) != codex_dir:
        return False
    config_path = child(codex_dir, "config.toml")
    if not _path_exists_lstat(config_path):
        return False
    return _parse_codex_memories_disabled(config_path)


def load_allowlist(path: Path) -> list[str]:
    """Load relative Markdown paths from a JSON list or line-based allowlist file."""
    file_path = Path(path)
    check_local(file_path, wsl_input=True)
    check_plain(file_path)
    if not file_path.is_file():
        raise ValueError("allowlist must be a regular file")
    text = file_path.read_bytes().decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("allowlist contains NUL byte")
    stripped = text.lstrip()
    if stripped.startswith("["):
        def _unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"duplicate JSON field: {key}")
                result[key] = value
            return result

        def _invalid(value):
            raise ValueError(f"non-finite number: {value}")

        data = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
        if (
            not isinstance(data, list)
            or not data
            or any(not isinstance(item, str) or not item.strip() for item in data)
        ):
            raise ValueError("JSON allowlist must be a non-empty list of non-empty strings")
        return list(data)

    items: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        items.append(line)
    if not items:
        raise ValueError("allowlist is empty")
    return items


def inspect_wiki(wiki_root: Path, allowlist: Path) -> dict:
    """Inspect allowlisted Markdown files offline without ever emitting page bodies."""
    entries = load_allowlist(allowlist)
    from exo.wiki_snapshot import inspect_allowlist

    report = inspect_allowlist(Path(wiki_root), entries)
    sanitized_pages = [
        {k: v for k, v in page.items() if k not in _BODY_KEYS}
        if isinstance(page, dict)
        else page
        for page in report.get("pages", [])
    ]
    return {
        "wiki_root": report["wiki_root"],
        "ok": bool(report["ok"]),
        "page_count": len(sanitized_pages),
        "pages": sanitized_pages,
        "blockers": list(report.get("blockers", [])),
        "warnings": list(report.get("warnings", [])),
    }


def build_snapshot(
    wiki_root: Path,
    allowlist: Path,
    source: str,
    snapshots_dir: Path,
    catalog_out: Path,
    *,
    accept_warnings: bool = False,
) -> dict:
    """Build a frozen single-source Wiki snapshot and return catalog metadata only."""
    entries = load_allowlist(allowlist)
    from exo.wiki_snapshot import freeze_snapshot

    catalog_path = Path(catalog_out)
    catalog = freeze_snapshot(
        Path(wiki_root),
        entries,
        source,
        Path(snapshots_dir),
        catalog_path,
        accept_warnings=accept_warnings,
    )
    pages = [
        {
            "id": page["id"],
            "slug": page["slug"],
            "title": page["title"],
            "content_hash": page["content_hash"],
            "body_sha256": page["body_sha256"],
        }
        for page in catalog["pages"]
    ]
    return {
        "source": catalog["source"],
        "snapshot": catalog["snapshot"],
        "page_count": len(pages),
        "catalog_path": str(catalog_path.resolve()),
        "pages": pages,
        "warnings": list(catalog.get("warnings", [])),
    }


def init_session(
    catalog: Path,
    session: Path,
    project: Path,
    alias: str,
    home: Path,
    config_out: Path,
    *,
    codex_home: Path | None = None,
    skills_dir: Path | None = None,
    snapshots_dir: Path | None = None,
    gbrain_bin: Path | None = None,
    root: Path = ROOT,
    state: Path | None = None,
) -> dict:
    """Initialize a real-mode Wiki session manifest, Codex config, and targets.json.

    Never publishes or installs skills automatically.
    """
    if (codex_home is None) == (skills_dir is None):
        raise ValueError("specify exactly one of --codex-home or --skills-dir")

    root_dir = Path(root).resolve(strict=True)
    state_dir = wiki_state(root_dir, state)

    catalog_file = _require_existing_file(catalog, "catalog")
    catalog_data = strict_json(catalog_file.read_bytes().decode("utf-8-sig"))
    for key in ("source", "snapshot", "pages"):
        if key not in catalog_data:
            raise ValueError(f"catalog missing required field: {key}")

    task = str(uuid.uuid4())
    manifest = _validate_manifest_data(
        {
            "synthetic": False,
            "task": task,
            "receiver": "codex",
            "alias": alias,
            "source": catalog_data["source"],
            "snapshot": catalog_data["snapshot"],
            "pages": catalog_data["pages"],
        }
    )

    project_dir = _require_existing_dir(project, "project")
    home_dir = _require_existing_dir(home, "home")
    if project_dir == home_dir:
        raise ValueError("project must not equal home")

    session_dir, session_exists = _validate_new_or_existing_dir(session, "session")
    if session_exists and _path_exists_lstat(session_dir / "wiki.inflight"):
        raise ValueError("session is blocked by wiki.inflight; revoke active release and reset first")
    if session_exists and any(_path_exists_lstat(session_dir / name) for name in ("manifest.json", "grant.json")):
        raise ValueError("use a new session directory")

    codex_dir: Path | None = None
    codex_config_path: Path | None = None
    codex_config_exists = False
    if codex_home is not None:
        codex_dir, codex_exists = _validate_new_or_existing_dir(codex_home, "codex_home")
        if home_dir.is_relative_to(codex_dir):
            raise ValueError("codex_home must not equal or contain home")
        for label, other in (
            ("session", session_dir),
            ("root", root_dir),
            ("state", state_dir),
            ("project", project_dir),
        ):
            if _overlaps(codex_dir, other):
                raise ValueError(f"codex_home must not overlap {label}")
        resolved_skills = codex_dir / "skills"
        if _path_exists_lstat(resolved_skills):
            check_plain(resolved_skills)
            if not resolved_skills.is_dir():
                raise ValueError("codex_home/skills is not a directory")
        codex_config_path = codex_dir / "config.toml"
        if codex_exists and _path_exists_lstat(codex_config_path):
            codex_config_exists = True
            if not _parse_codex_memories_disabled(codex_config_path):
                raise ValueError(
                    "existing Codex config.toml must explicitly set features.memories = false, "
                    "memories.generate_memories = false, and memories.use_memories = false"
                )
    else:
        assert skills_dir is not None
        resolved_skills, _ = _validate_new_or_existing_dir(skills_dir, "skills_dir")
        allowed_skills = {home_dir / ".codex" / "skills", project_dir / ".codex" / "skills"}
        if resolved_skills not in allowed_skills:
            raise ValueError(
                "skills_dir without --codex-home must be <home>/.codex/skills or <project>/.codex/skills"
            )

    if resolved_skills in (home_dir / ".agents" / "skills", project_dir / ".agents" / "skills"):
        raise ValueError("shared .agents/skills directory is not allowed for exo-wiki")

    for label, other in (
        ("project", project_dir),
        ("home", home_dir),
        ("root", root_dir),
        ("state", state_dir),
        ("skills_dir", resolved_skills),
    ):
        if _overlaps(session_dir, other):
            raise ValueError(f"session must not overlap {label}")

    snapshots_path: Path | None = None
    if snapshots_dir is not None:
        snapshots_path = _require_existing_dir(snapshots_dir, "snapshots_dir")
        if _overlaps(session_dir, snapshots_path):
            raise ValueError("session must not overlap snapshots_dir")
        if codex_dir is not None and _overlaps(codex_dir, snapshots_path):
            raise ValueError("codex_home must not overlap snapshots_dir")

    gbrain_path: Path | None = None
    if gbrain_bin is not None:
        gbrain_path = _require_existing_file(gbrain_bin, "gbrain_bin", require_absolute=True)

    memory_env = os.environ.get("EXOCORTEX_MEMORY_DIR")
    if memory_env:
        check_local(Path(memory_env))
        memory_path = Path(memory_env).resolve()
        if _overlaps(session_dir, memory_path):
            raise ValueError("session must not overlap EXOCORTEX_MEMORY_DIR")
        if snapshots_path is not None and _overlaps(snapshots_path, memory_path):
            raise ValueError("snapshots_dir must not overlap EXOCORTEX_MEMORY_DIR")

    config_path = _validate_output_file(config_out, "config_out")
    reserved_targets = {
        session_dir / "manifest.json",
        session_dir / "grant.json",
        session_dir / "wiki.inflight",
    }
    if codex_config_path is not None:
        reserved_targets.add(codex_config_path)
    if config_path in reserved_targets:
        raise ValueError("config_out collides with a managed session or Codex file")

    # All validation passed; now perform directory creation and atomic writes.
    _create_plain_dir(session_dir)
    if codex_dir is not None:
        _create_plain_dir(codex_dir)
        assert codex_config_path is not None
        if not codex_config_exists:
            _write_bytes_atomic(codex_config_path, CODEX_CONFIG_TEMPLATE.encode("utf-8"))
        if not _parse_codex_memories_disabled(codex_config_path):
            raise ValueError("Codex config.toml failed memory-disabled verification")

    manifest_path = child(session_dir, "manifest.json")
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    ).encode("utf-8")
    _write_bytes_atomic(manifest_path, manifest_bytes)

    targets: dict[str, object] = {
        "home": str(home_dir),
        "project": str(project_dir),
        "wiki_session": str(session_dir),
    }
    if codex_dir is not None:
        targets["codex_home"] = str(codex_dir)
    targets["locations"] = [
        {"host": "codex", "directory": str(resolved_skills), "skills": [WIKI]}
    ]

    _create_plain_dir(config_path.parent)
    config_bytes = (
        json.dumps(targets, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    ).encode("utf-8")
    _write_bytes_atomic(config_path, config_bytes)

    env: dict[str, str] = {
        "EXOCORTEX_HOME": str(root_dir),
        "EXOCORTEX_STATE_DIR": str(state_dir),
        "EXOCORTEX_WIKI_SESSION": str(session_dir),
        "EXOCORTEX_WIKI_TASK": manifest["task"],
        "EXOCORTEX_WIKI_RECEIVER": "codex",
    }
    if codex_dir is not None:
        env["CODEX_HOME"] = str(codex_dir)
    if snapshots_path is not None:
        env["EXO_WIKI_SNAPSHOTS"] = str(snapshots_path)
    if gbrain_path is not None:
        env["EXO_GBRAIN_BIN"] = str(gbrain_path)

    publish_script = str(root_dir / "adapters" / "publish.py")
    next_steps = {
        "preview": [
            sys.executable,
            "-IB",
            "-X",
            "utf8",
            publish_script,
            "preview",
            "--config",
            str(config_path),
        ],
        "publish": [
            sys.executable,
            "-IB",
            "-X",
            "utf8",
            publish_script,
            "publish",
            "--config",
            str(config_path),
            "--approve",
            "<approval>",
        ],
    }

    return {
        "manifest_path": str(manifest_path),
        "config_path": str(config_path),
        "codex_config_path": str(codex_config_path) if codex_config_path is not None else None,
        "codex_memories_disabled": True if codex_dir is not None else None,
        "task": manifest["task"],
        "alias": manifest["alias"],
        "source": manifest["source"],
        "snapshot": manifest["snapshot"],
        "page_count": len(manifest["pages"]),
        "env": env,
        "next_steps": next_steps,
        "boundary_notice": BOUNDARY_NOTICE,
    }


def _verified_active_session(
    session: Path,
    skills_dir: Path,
    *,
    root: Path = ROOT,
    state: Path | None = None,
) -> tuple[Path, Path, str, dict]:
    root_dir = Path(root).resolve(strict=True)
    state_dir = wiki_state(root_dir, state)
    session_dir = _require_existing_dir(session, "session")
    skills_path = _require_existing_dir(skills_dir, "skills_dir")

    if _path_exists_lstat(session_dir / "wiki.inflight"):
        raise ValueError(
            "session is blocked by wiki.inflight; revoke active release and reset session first"
        )

    folder = child(skills_path, WIKI)
    if not folder.is_dir():
        raise ValueError("exo-wiki is not installed in skills_dir")
    entry = active_entry(state_dir, folder)
    if (
        not entry
        or entry.get("name") != WIKI
        or entry.get("path") != str(folder)
        or entry.get("hosts") != ["codex"]
        or not isinstance(entry.get("wiki"), dict)
    ):
        raise ValueError("no active exo-wiki release for skills_dir")
    if "identity" in entry and location_id(folder) != entry["identity"]:
        raise ValueError("installed exo-wiki directory identity changed")
    if "directory_id" in entry and location_id(skills_path) != entry["directory_id"]:
        raise ValueError("skills_dir identity changed")

    rid = valid_id(entry["release_id"])
    pin = entry["wiki"]
    if pin.get("session") != str(session_dir):
        raise ValueError("session does not match active exo-wiki release")
    if "session_id" in pin and pin["session_id"] != directory_id(session_dir):
        raise ValueError("session directory identity changed")

    manifest_path = child(session_dir, "manifest.json")
    manifest_bytes = manifest_path.read_bytes()
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = _validate_manifest_data(strict_json(manifest_bytes.decode("utf-8")))
    if manifest_digest != pin.get("manifest"):
        raise ValueError("manifest.json digest does not match active release")
    if "synthetic" in pin and manifest["synthetic"] is not pin["synthetic"]:
        raise ValueError("manifest mode does not match active release")

    return session_dir, state_dir, rid, manifest


def _write_grant(session_dir: Path, grant: dict) -> str:
    grant_bytes = json.dumps(
        grant, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    grant_digest = hashlib.sha256(grant_bytes).hexdigest()
    _write_bytes_atomic(child(session_dir, "grant.json"), grant_bytes, replace=True)
    return grant_digest


def grant_search(
    session: Path,
    skills_dir: Path,
    query: str,
    *,
    root: Path = ROOT,
    state: Path | None = None,
) -> dict:
    """Issue a single-use host search grant for an active exo-wiki session."""
    if (
        not isinstance(query, str)
        or query.strip() != query
        or not query.isprintable()
        or not _QUERY_RE.fullmatch(query)
    ):
        raise ValueError("invalid search query")
    session_dir, _, rid, manifest = _verified_active_session(
        session, skills_dir, root=root, state=state
    )
    uid = str(uuid.uuid4())
    alias = manifest["alias"]
    grant = {
        "release_id": rid,
        "task": manifest["task"],
        "receiver": "codex",
        "run_id": uid,
        "alias": alias,
        "query": query,
    }
    grant_digest = _write_grant(session_dir, grant)
    return {
        "action": "search",
        "run_id": uid,
        "release_id": rid,
        "alias": alias,
        "grant_digest": grant_digest,
        "argv": ["--run-id", uid, "--alias", alias, "--query", query],
        "env": {
            "EXOCORTEX_WIKI_GRANT": grant_digest,
            "EXOCORTEX_WIKI_SESSION": str(session_dir),
            "EXOCORTEX_WIKI_TASK": manifest["task"],
            "EXOCORTEX_WIKI_RECEIVER": "codex",
        },
    }


def grant_read(
    session: Path,
    skills_dir: Path,
    search_run_id: str,
    select: int,
    *,
    root: Path = ROOT,
    state: Path | None = None,
) -> dict:
    """Issue a single-use host read grant bound to a delivered search run."""
    search_id = valid_id(search_run_id)
    if type(select) is not int or select not in (1, 2, 3, 4, 5):
        raise ValueError("select must be an integer between 1 and 5")
    session_dir, state_dir, rid, manifest = _verified_active_session(
        session, skills_dir, root=root, state=state
    )
    records = child(state_dir, "releases", rid)
    record_path = child(records, search_id)
    record_bytes = record_path.read_bytes()
    record_digest = hashlib.sha256(record_bytes).hexdigest()
    record = strict_json(record_bytes.decode("utf-8"))
    ok_path = child(records, search_id + ".ok")
    if ok_path.read_text(encoding="ascii") != record_digest:
        raise ValueError("search delivery marker digest mismatch")
    choices = record.get("choices")
    if not isinstance(choices, list) or select > len(choices):
        raise ValueError("selection out of range for search choices")
    expected_choices = {
        _digest([rid, search_id, select, page["id"]]) for page in manifest["pages"]
    }
    if choices[select - 1] not in expected_choices:
        raise ValueError("selection does not match an approved page in manifest")

    uid = str(uuid.uuid4())
    alias = manifest["alias"]
    grant = {
        "release_id": rid,
        "task": manifest["task"],
        "receiver": "codex",
        "run_id": uid,
        "alias": alias,
        "select": select,
        "search_run_id": search_id,
    }
    grant_digest = _write_grant(session_dir, grant)
    return {
        "action": "read",
        "run_id": uid,
        "release_id": rid,
        "alias": alias,
        "search_run_id": search_id,
        "select": select,
        "grant_digest": grant_digest,
        "argv": ["--run-id", uid, "--alias", alias, "--select", str(select)],
        "env": {
            "EXOCORTEX_WIKI_GRANT": grant_digest,
            "EXOCORTEX_WIKI_SESSION": str(session_dir),
            "EXOCORTEX_WIKI_TASK": manifest["task"],
            "EXOCORTEX_WIKI_RECEIVER": "codex",
        },
    }


def status(
    session: Path,
    skills_dir: Path,
    *,
    codex_home: Path | None = None,
    root: Path = ROOT,
    state: Path | None = None,
) -> dict:
    """Return read-only session status without exposing bodies or raw queries."""
    root_dir = Path(root).resolve(strict=True)
    state_dir = wiki_state(root_dir, state)
    session_path = Path(session)
    skills_path = Path(skills_dir)
    if not session_path.is_absolute() or not skills_path.is_absolute():
        raise ValueError("session and skills_dir must be absolute paths")
    check_local(session_path)
    check_local(skills_path)

    session_resolved: Path | None = None
    if _path_exists_lstat(session_path):
        check_plain(session_path)
        if not session_path.is_dir():
            raise ValueError("session is not a directory")
        resolved = session_path.resolve(strict=True)
        if resolved != session_path:
            raise ValueError("session must not traverse links or non-canonical paths")
        session_resolved = resolved

    active_release_id: str | None = None
    entry = None
    try:
        candidate = active_entry(state_dir, skills_path / WIKI)
        if isinstance(candidate, dict) and candidate.get("name") == WIKI:
            entry = candidate
            active_release_id = valid_id(candidate["release_id"])
    except (OSError, ValueError, KeyError, TypeError):
        entry = None
        active_release_id = None

    blocked_inflight = (
        _path_exists_lstat(session_resolved / "wiki.inflight")
        if session_resolved is not None
        else False
    )

    has_grant = False
    if session_resolved is not None:
        grant_path = session_resolved / "grant.json"
        if _path_exists_lstat(grant_path):
            try:
                check_plain(grant_path)
                has_grant = grant_path.is_file()
            except ValueError:
                has_grant = False

    manifest_valid = False
    manifest_matches_active = False
    if session_resolved is not None:
        try:
            manifest_path = child(session_resolved, "manifest.json")
            raw = manifest_path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            manifest = _validate_manifest_data(strict_json(raw.decode("utf-8")))
            manifest_valid = True
            pin = entry.get("wiki") if isinstance(entry, dict) else None
            if (
                isinstance(pin, dict)
                and pin.get("manifest") == digest
                and pin.get("session") == str(session_resolved)
                and ("session_id" not in pin or pin["session_id"] == directory_id(session_resolved))
                and ("synthetic" not in pin or manifest["synthetic"] is pin["synthetic"])
            ):
                manifest_matches_active = True
        except (OSError, ValueError, KeyError, TypeError, UnicodeError):
            manifest_valid = False
            manifest_matches_active = False

    pending_search_ids: list[str] = []
    used_read_ids: list[str] = []
    if active_release_id is not None:
        try:
            records = child(state_dir, "releases", active_release_id)
            if records.is_dir():
                for item in records.iterdir():
                    try:
                        check_plain(item)
                    except ValueError:
                        continue
                    if not item.is_file():
                        continue
                    if item.name.endswith(".ok"):
                        stem = item.name[:-3]
                        try:
                            pending_search_ids.append(valid_id(stem))
                        except ValueError:
                            continue
                    elif item.name.endswith(".used"):
                        stem = item.name[:-5]
                        try:
                            used_read_ids.append(valid_id(stem))
                        except ValueError:
                            continue
        except (OSError, ValueError):
            pass

    memories_disabled: bool | None = None
    if codex_home is not None:
        codex_path = Path(codex_home)
        if not codex_path.is_absolute():
            raise ValueError("codex_home must be an absolute path")
        check_local(codex_path)
        try:
            if _path_exists_lstat(codex_path):
                memories_disabled = codex_memories_disabled(codex_path)
            else:
                memories_disabled = False
        except (OSError, ValueError, UnicodeError):
            memories_disabled = False

    return {
        "active_release_id": active_release_id,
        "blocked_inflight": blocked_inflight,
        "manifest_valid": manifest_valid,
        "manifest_matches_active": manifest_matches_active,
        "has_grant": has_grant,
        "pending_search_ids": sorted(pending_search_ids),
        "used_read_ids": sorted(used_read_ids),
        "codex_memories_disabled": memories_disabled,
    }


def reset_session(
    session: Path,
    skills_dir: Path,
    *,
    confirm_clean: bool = False,
    root: Path = ROOT,
    state: Path | None = None,
) -> dict:
    """Clear wiki.inflight and grant.json only after the release is revoked."""
    if not confirm_clean:
        raise ValueError("--confirm-clean is required to reset session")
    root_dir = Path(root).resolve(strict=True)
    state_dir = wiki_state(root_dir, state)
    session_dir = _require_existing_dir(session, "session")
    skills_path, _ = _validate_new_or_existing_dir(skills_dir, "skills_dir")
    if not state_dir.is_dir():
        raise ValueError("original publication state is required")
    with directory_lock(state_dir):
        if not child(state_dir, "active.json").is_file():
            raise ValueError("missing active release registry")
        session_identity = directory_id(session_dir)
        for path, entry in active_entries(state_dir).items():
            if not isinstance(entry, dict):
                raise ValueError("invalid active release registry")
            pin = entry.get("wiki", {})
            if not isinstance(pin, dict):
                raise ValueError("invalid Wiki release binding")
            if (Path(path) == skills_path / WIKI or pin.get("session") == str(session_dir)
                    or pin.get("session_id") == session_identity):
                raise ValueError("active release must be revoked before resetting session")

        files = [child(session_dir, name) for name in ("wiki.inflight", "grant.json")]
        pending = [path for path in files if _path_exists_lstat(path)]
        if not pending:
            raise ValueError("no session marker or grant to reset")
        for path in pending:
            data = strict_json(path.read_text(encoding="utf-8"))
            if path.name == "wiki.inflight" and data.get("state_id") != directory_id(state_dir):
                raise ValueError("wrong publication state")
            rid = valid_id(data.get("release_id"))
            record = child(state_dir, "releases", rid, "manifest.json")
            if not record.is_file():
                raise ValueError("missing original release record")
            release = strict_json(record.read_text(encoding="utf-8"))
            target, = release["targets"]
            pin = target["wiki"]
            if (release["release_id"] != rid or target["release_id"] != rid
                    or Path(target["path"]) != skills_path / WIKI
                    or pin["session"] != str(session_dir) or pin["session_id"] != session_identity):
                raise ValueError("mismatched original release")
            if (skills_path / WIKI).exists() and location_id(skills_path / WIKI) == target["identity"]:
                raise ValueError("original release must be revoked before resetting session")
        for path in reversed(pending):
            path.unlink()

    return {
        "session": str(session_dir),
        "reset": True,
        "removed": [path.name for path in pending],
    }


def build_parser() -> Arguments:
    parser = Arguments(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Arguments)

    p_inspect = sub.add_parser("inspect-wiki", allow_abbrev=False)
    p_inspect.add_argument("--wiki-root", type=Path, required=True)
    p_inspect.add_argument("--allowlist", type=Path, required=True)

    p_build = sub.add_parser("build-snapshot", allow_abbrev=False)
    p_build.add_argument("--wiki-root", type=Path, required=True)
    p_build.add_argument("--allowlist", type=Path, required=True)
    p_build.add_argument("--source", required=True)
    p_build.add_argument("--snapshots-dir", type=Path, required=True)
    p_build.add_argument("--catalog-out", type=Path, required=True)
    p_build.add_argument("--accept-warnings", action="store_true")

    p_init = sub.add_parser("init-session", allow_abbrev=False)
    p_init.add_argument("--catalog", type=Path, required=True)
    p_init.add_argument("--session", type=Path, required=True)
    p_init.add_argument("--project", type=Path, required=True)
    p_init.add_argument("--alias", required=True)
    p_init.add_argument("--home", type=Path, required=True)
    target_group = p_init.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--codex-home", type=Path)
    target_group.add_argument("--skills-dir", type=Path)
    p_init.add_argument("--config-out", type=Path, required=True)
    p_init.add_argument("--snapshots-dir", type=Path)
    p_init.add_argument("--gbrain-bin", type=Path)

    p_search = sub.add_parser("grant-search", allow_abbrev=False)
    p_search.add_argument("--session", type=Path, required=True)
    p_search.add_argument("--skills-dir", type=Path, required=True)
    p_search.add_argument("--query", required=True)

    p_read = sub.add_parser("grant-read", allow_abbrev=False)
    p_read.add_argument("--session", type=Path, required=True)
    p_read.add_argument("--skills-dir", type=Path, required=True)
    p_read.add_argument("--search-run-id", required=True)
    p_read.add_argument("--select", type=int, required=True)

    p_status = sub.add_parser("status", allow_abbrev=False)
    p_status.add_argument("--session", type=Path, required=True)
    p_status.add_argument("--skills-dir", type=Path, required=True)
    p_status.add_argument("--codex-home", type=Path)

    p_reset = sub.add_parser("reset-session", allow_abbrev=False)
    p_reset.add_argument("--session", type=Path, required=True)
    p_reset.add_argument("--skills-dir", type=Path, required=True)
    p_reset.add_argument("--confirm-clean", action="store_true")

    return parser


def dispatch(args, *, root: Path = ROOT, state: Path | None = None) -> tuple[dict, int]:
    cmd = args.command
    if cmd == "inspect-wiki":
        result = inspect_wiki(args.wiki_root, args.allowlist)
        return result, 0 if result["ok"] else 1
    if cmd == "build-snapshot":
        result = build_snapshot(
            args.wiki_root,
            args.allowlist,
            args.source,
            args.snapshots_dir,
            args.catalog_out,
            accept_warnings=args.accept_warnings,
        )
        return result, 0
    if cmd == "init-session":
        result = init_session(
            args.catalog,
            args.session,
            args.project,
            args.alias,
            args.home,
            args.config_out,
            codex_home=args.codex_home,
            skills_dir=args.skills_dir,
            snapshots_dir=args.snapshots_dir,
            gbrain_bin=args.gbrain_bin,
            root=root,
            state=state,
        )
        return result, 0
    if cmd == "grant-search":
        result = grant_search(
            args.session,
            args.skills_dir,
            args.query,
            root=root,
            state=state,
        )
        return result, 0
    if cmd == "grant-read":
        result = grant_read(
            args.session,
            args.skills_dir,
            args.search_run_id,
            args.select,
            root=root,
            state=state,
        )
        return result, 0
    if cmd == "status":
        result = status(
            args.session,
            args.skills_dir,
            codex_home=args.codex_home,
            root=root,
            state=state,
        )
        return result, 0
    if cmd == "reset-session":
        result = reset_session(
            args.session,
            args.skills_dir,
            confirm_clean=args.confirm_clean,
            root=root,
            state=state,
        )
        return result, 0
    raise ValueError(f"unknown command: {cmd}")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        result, code = dispatch(args)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, UnicodeError) as exc:
        emit({"error": str(exc)}, 1)
    emit(result, code)


if __name__ == "__main__":
    main()
