"""Select the private store before resolving a project or touching any records."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import uuid

from .protocol import strict_json
from .release import check_plain, local_state, location_id


def child(base: Path, *parts: str, create=False) -> Path:
    """Validate every existing component, including the final file, without following links."""
    path = base
    for part in parts:
        if part in ("", ".", "..") or Path(part).name != part or ":" in part:
            raise ValueError("invalid local storage component")
        path /= part
        if create:
            path.mkdir(mode=0o777 if os.environ.get("EXOCORTEX_TEST_MODE") else 0o700,
                       exist_ok=True)
        try:
            check_plain(path)
        except FileNotFoundError:
            if create:
                raise
    return path


def directory_id(path: Path):
    if not path.is_dir():
        raise ValueError("expected an accessible directory")
    info = path.stat()
    identity = location_id(path)
    # Windows' creation time stays fixed when children are added. POSIX ctime does not.
    birth = getattr(info, "st_birthtime_ns", info.st_ctime_ns if os.name == "nt" else None)
    if birth is not None:
        identity.append(birth)
    return identity


def key(path: Path) -> str:
    # Normalize local drive aliases by volume, preserving the spelling of real components.
    value = path.as_posix()
    if os.name == "nt" and len(path.drive) == 2:
        value = f"volume-{path.stat().st_dev}/" + "/".join(path.parts[1:])
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def memory_binding(path: Path):
    return dict(key=key(path), identity=directory_id(path))


def separate_store(root: Path, selected: Path) -> Path:
    if not selected.is_absolute():
        raise ValueError("EXOCORTEX_MEMORY_DIR must be an absolute directory")
    resolved = selected.resolve(strict=True)
    directory_id(resolved)
    default = child(root, "knowledge", "local").resolve()
    if (resolved.is_relative_to(default) or default.is_relative_to(resolved)
            or any(parent.exists() and parent.samefile(resolved) for parent in default.parents)
            or (default.exists() and any(default.samefile(p) for p in (resolved, *resolved.parents)))):
        raise ValueError("isolated memory cannot overlap default memory")
    return resolved


def test_identity(root: Path, selected: Path):
    path = separate_store(root, selected)
    return {"mode": "isolated", "directory": str(path), "identity": directory_id(path)}


def memory_directory(root: Path, *, create=False) -> Path:
    """The external manifest requires BOTH variables, even when a host drops them all."""
    state = local_state(root)
    manifest = child(state, "memory-test.json")
    try:
        expected = strict_json(manifest.read_text(encoding="utf-8"))
    except FileNotFoundError:
        expected = None
    mode = os.environ.get("EXOCORTEX_TEST_MODE")
    configured = os.environ.get("EXOCORTEX_MEMORY_DIR")
    if expected is not None or mode is not None:
        if mode != "1" or not configured or not expected:
            raise ValueError("missing isolated memory configuration")
        actual = test_identity(root, Path(configured))
        if expected != actual:
            raise ValueError("unexpected memory directory or identity")
        path = Path(actual["directory"])
        # os.access can miss ACL restrictions. Probe only the verified test store.
        probe = path / (".exo-probe-" + uuid.uuid4().hex)
        with probe.open("xb"):
            pass
        probe.unlink()
        return path
    if configured is not None:
        return separate_store(root, Path(configured))
    return child(root, "knowledge", "local", create=create)
