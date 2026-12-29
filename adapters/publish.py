"""Preview, publish, and roll back named Exocortex skills. No automatic installs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from exo.files import directory_lock, staged_file
from exo.protocol import emit, strict_json, valid_id
from exo.release import (HOSTS, LIBRARY, MEMORY_SKILLS, PACKAGES, WIKI, active_entries, build, check_plain, digest_files,
                         local_state, location_id, tool_files, tree)
from exo.storage import child, memory_binding, separate_store


def _absolute(raw):
    if not isinstance(raw, (str, Path)) or not str(raw):
        raise ValueError("discovery paths must be absolute")
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("discovery paths must be absolute")
    return path


def _seal(plan):
    payload = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    plan["approval"] = hashlib.sha256(payload).hexdigest()
    return plan


def _write_json(path, content):
    with staged_file(path) as stage:
        stage.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(stage, path)


def _locations(config):
    """Include observers even when they haven't been selected for a write."""
    home = _absolute(config["home"])
    project = _absolute(config.get("project", ROOT))
    bindings = {}
    for top in (home, project):
        for sub, host in ((".claude", "claude"), (".agents", "codex"), (".agents", "dsh"),
                          (".codex", "codex"), (".dsh", "dsh")):
            bindings[(host, top / sub / "skills")] = set()
    if "codex_home" in config:
        codex_home = _absolute(config["codex_home"])
        bindings[("codex", codex_home / "skills")] = set()
    for loc in config["locations"]:
        host, path, names = loc["host"], _absolute(loc["directory"]), loc["skills"]
        if host not in HOSTS or not isinstance(names, list) or set(names) - PACKAGES:
            raise ValueError("invalid host or application skill")
        bindings.setdefault((host, path), set()).update(names)
    if any(WIKI in names or LIBRARY in names for names in bindings.values()):
        from exo.wiki_paths import check_local
        for _, path in bindings:
            check_local(path)
    return bindings


def _snapshot(folder):
    try:
        folder.lstat()
    except FileNotFoundError:
        return None
    check_plain(folder)
    if not folder.is_dir():
        raise ValueError("target is not a directory")
    return {"identity": location_id(folder), "digest": digest_files(tree(folder))}


def _check_git(root, path):
    if path.is_relative_to(root) and (root / ".git").exists():
        proc = subprocess.run(["git", "-C", str(root), "-c", "core.excludesFile=",
                               "check-ignore", "-q", "--", str(path.relative_to(root))],
                              capture_output=True)
        if proc.returncode != 0:
            raise ValueError(f"local target or state must be Git-ignored: {path}")


def preview(root, config, state):
    locations = _locations(config)
    requested = [name for loc in config["locations"] for name in loc["skills"]]
    if WIKI in requested:
        if len(requested) != 1:
            raise ValueError("exo-wiki must be the only selected target")
        if "memory_dir" in config:
            raise ValueError("exo-wiki rejects memory_dir in publication config")
        from exo.wiki_paths import check_local
        check_local(state)
    if (LIBRARY in requested) != ("skill_library" in config):
        raise ValueError("select exo-skill and its local skill_library together")
    root, state = root.resolve(), state.resolve()
    groups = {}
    _check_git(root, state / "active.json")
    child(state, "releases")
    for (host, location), names in locations.items():
        physical = location.resolve()
        if (state.is_relative_to(physical) or physical.is_relative_to(state)
                or physical.is_relative_to(root / "skills") or physical.is_relative_to(root / "tools")):
            raise ValueError("overlapping discovery, authoring or state directory")
        if physical.exists() and not physical.is_dir():
            raise ValueError(f"discovery path is not a directory: {physical}")
        groups.setdefault(physical, []).append((host, location, names))

    memory = None
    if "memory_dir" in config:
        memory = separate_store(root, Path(config["memory_dir"]))
        for other in (root, state, Path(config.get("project", root)).resolve(), *groups):
            if memory.is_relative_to(other) or other.is_relative_to(memory):
                raise ValueError("memory_dir overlaps the project, tools, state or a discovery directory")
        binding = memory_binding(memory)

    if LIBRARY in requested:
        from exo.skill_library import library_binding
        library = library_binding(config["skill_library"])
        repo = Path(library["path"])
        for other in (root, state, memory, Path(config.get("project", root)).resolve(), *groups):
            if other and (repo.is_relative_to(other) or other.is_relative_to(repo)):
                raise ValueError("skill_library overlaps a protected location")

    entries, blocked, shadows = [], [], []
    active = active_entries(state)
    for physical, bindings in groups.items():
        for name in sorted(set().union(*(b[2] for b in bindings))):
            folder = physical / name
            _check_git(root, folder / "SKILL.md")
            previous = active.get(str(folder))
            access = {host for host, _, _ in bindings}
            if previous:
                access.update(previous["hosts"])
            selected = sorted({host for host, _, names in bindings if name in names})
            aliases = sorted({str(loc) for _, loc, _ in bindings})
            if access != set(selected):
                blocked.append(f"{folder}: missing approval for {sorted(set(access)-set(selected))}")
            packages = [build(root, name, host) for host in selected]
            pkg = packages[0]
            if any(candidate.files != pkg.files for candidate in packages[1:]):
                blocked.append(f"{folder}: different host renderings {selected}")
            before = _snapshot(folder)
            if before and not (folder / "SKILL.md").is_file():
                blocked.append(f"{folder}: unrelated directory without SKILL.md")
            if previous and (not before or before["digest"] != previous["rendered_digest"]
                             or before["identity"] != previous["identity"]):
                blocked.append(f"{folder}: installed copy changed, resolve local edits first")
            pin = memory is not None and name in MEMORY_SKILLS
            for other, observers in groups.items():
                if other == physical:
                    continue
                for host, _, names in observers:
                    if host not in selected or name in names:
                        continue
                    old = _snapshot(other / name)
                    if old and (pin or old["digest"] != pkg.rendered_digest):
                        shadows.append(dict(host=host, path=str(other / name), existing=old))
            entries.append(dict(path=str(folder), name=name, hosts=selected, aliases=aliases,
                                directory_id=location_id(physical) if physical.exists() else None,
                                before=before, previous=previous, files=sorted(pkg.files),
                                tools=sorted(tool_files(root, name)), **pkg.versions()))
            if pin:
                entries[-1]["memory"] = binding
            if name == WIKI:
                from exo.wiki import wiki_binding
                entries[-1]["wiki"] = wiki_binding(root, config, state, physical)
            if name == LIBRARY:
                entries[-1]["skill_library"] = library
    if not entries:
        raise ValueError("no targets selected")
    if any(loc.is_relative_to(e["path"]) for e in entries for loc in groups):
        raise ValueError("a discovery directory overlaps an application skill")
    plan = dict(root=str(root), state=str(state), targets=entries, blocked=blocked, shadows=shadows)
    if memory is not None:
        plan["memory_dir"] = str(memory)
    return _seal(plan)


def _validate_folder(entry):
    path = Path(entry["path"])
    if (path.parent.resolve() != path.parent or any(Path(alias).resolve() != path.parent
                                                   for alias in entry["aliases"])):
        raise ValueError("discovery directory was redirected")
    if entry["directory_id"] and location_id(path.parent) != entry["directory_id"]:
        raise ValueError("discovery directory was replaced")
    return path


_WIN_TRANSIENT_RENAME_ERRORS = (5, 32)
_RENAME_MAX_ATTEMPTS = 10


def _rename_path(src: Path, dst: Path):
    for attempt in range(1, _RENAME_MAX_ATTEMPTS + 1):
        try:
            src.rename(dst)
            return
        except PermissionError as exc:
            if (os.name != "nt"
                    or getattr(exc, "winerror", None) not in _WIN_TRANSIENT_RENAME_ERRORS
                    or attempt == _RENAME_MAX_ATTEMPTS):
                raise
            time.sleep(min(0.05 * attempt, 0.2))


def _swap(path, files, expected):
    """Park the previous copy outside discovery until the replacement succeeds."""
    with tempfile.TemporaryDirectory(prefix=".exo-publish-", dir=path.parent.parent) as tmp:
        staged, old = Path(tmp) / "new", Path(tmp) / "old"
        if files is not None:
            if isinstance(files, Path):
                shutil.copytree(files, staged)
            else:
                staged.mkdir()
                for name, data in files.items():
                    (staged / name).write_bytes(data)
        if _snapshot(path) != expected:
            raise ValueError(f"{path}: changed before commit")
        if expected:
            _rename_path(path, old)
        try:
            if files is not None:
                _rename_path(staged, path)
        except Exception:
            if expected:
                _rename_path(old, path)
            raise


def install_one(root, entry, backup):
    path = _validate_folder(entry)
    pkg = build(root, entry["name"], entry["hosts"][0])
    if any(entry[k] != v for k, v in pkg.versions().items()):
        raise ValueError("source or tool changed since preview")
    path.parent.mkdir(parents=True, exist_ok=True)
    with directory_lock(path.parent):
        if _snapshot(path) != entry["before"]:
            raise ValueError("target changed since preview")
        if entry["before"]:
            shutil.copytree(path, backup)
            if digest_files(tree(backup)) != entry["before"]["digest"]:
                raise ValueError("backup verification failed")
        _swap(path, pkg.files, entry["before"])
        return location_id(path)

def _restore(entry, active, backup):
    path = _validate_folder(entry)
    with directory_lock(path.parent):
        expected = {"identity": entry["identity"], "digest": entry["rendered_digest"]}
        if _snapshot(path) != expected:
            raise ValueError("the installed package has been modified or removed")
        if entry["before"] and digest_files(tree(backup)) != entry["before"]["digest"]:
            raise ValueError("original backup missing or modified")
        _swap(path, backup if entry["before"] else None, expected)
        if entry["previous"]:
            active[str(path)] = dict(entry["previous"], identity=location_id(path))
        else:
            active.pop(str(path), None)


def _approve(plan, token):
    if not token or token != plan["approval"]:
        raise ValueError("missing or stale approval, preview again")


def publish(root, config, state, approval, *, accept_shadows=False):
    plan = preview(root, config, state)
    _approve(plan, approval)
    if plan["blocked"] or (plan["shadows"] and not accept_shadows):
        raise ValueError("resolve blocked targets and explicitly acknowledge shadowing before publishing")
    state.mkdir(parents=True, exist_ok=True)
    with directory_lock(state):
        _approve(preview(root, config, state), approval)
        rid = str(uuid.uuid4())
        directory = child(state, "releases", rid)
        directory.mkdir(parents=True)
        active = active_entries(state)
        completed = []
        try:
            for i, entry in enumerate(plan["targets"]):
                entry = dict(entry, release_id=rid, backup=str(i))
                entry["identity"] = install_one(root, entry, directory / str(i))
                completed.append(entry)
                entry["directory_id"] = location_id(Path(entry["path"]).parent)
                if _snapshot(Path(entry["path"]))["digest"] != entry["rendered_digest"]:
                    raise ValueError("installed content does not match rendered package")
                active[entry["path"]] = {k: v for k, v in entry.items()
                                          if k not in ("previous", "before")}
            _write_json(directory / "manifest.json", {"release_id": rid, "targets": completed})
            _write_json(state / "active.json", active)
        except Exception as exc:
            errors = []
            for entry in reversed(completed):
                try:
                    _restore(entry, active, directory / entry["backup"])
                except Exception as problem:
                    errors.append(f"{entry['path']}: {problem}")
            if completed:
                _write_json(state / "active.json", active)
            raise RuntimeError(f"{exc}. Recovery conflicts: {errors}. Backup: {directory}") from exc
        return {"release_id": rid, "installed": [entry["path"] for entry in completed]}


def _release(state, rid):
    folder = child(state, "releases", valid_id(rid))
    manifest = folder / "manifest.json"
    check_plain(manifest)
    data = strict_json(manifest.read_text(encoding="utf-8"))
    if data["release_id"] != rid:
        raise ValueError("mismatched release")
    return data["targets"]


def preview_revoke(state, rid, config):
    active = active_entries(state)
    locations = _locations(config)
    ready, conflicts = [], []
    entries = _release(state, rid)
    for n, entry in enumerate(entries):
        try:
            path = _validate_folder(entry)
            if (entry["name"] not in PACKAGES or path.name != entry["name"]
                    or entry["backup"] != str(n) or entry["release_id"] != rid):
                raise ValueError("invalid release metadata")
            affected = set(entry["hosts"])
            authorized = set()
            for (host, location), names in locations.items():
                if location.resolve() == path.parent:
                    affected.add(host)
                    if entry["name"] in names:
                        authorized.add(host)
            if affected != authorized:
                raise ValueError(f"missing authorization for {sorted(affected - authorized)}")
            current = active.get(str(path))
            if not current or current["release_id"] != rid:
                raise ValueError("not owned by this release")
            actual = _snapshot(path)
            if not actual or actual["digest"] != entry["rendered_digest"] or actual["identity"] != current["identity"]:
                raise ValueError("installation missing, replaced or edited")
            ready.append(dict(entry, identity=current["identity"]))
        except (ValueError, OSError) as exc:
            conflicts.append({"path": entry["path"], "error": str(exc)})
    return _seal(dict(release_id=rid, state=str(state), targets=ready, conflicts=conflicts))


def revoke(state, rid, config, approval):
    with directory_lock(state):
        plan = preview_revoke(state, rid, config)
        _approve(plan, approval)
        active = active_entries(state)
        restored = []
        conflicts = plan["conflicts"]
        for entry in reversed(plan["targets"]):
            try:
                _restore(entry, active, state / "releases" / rid / entry["backup"])
                restored.append(entry["path"])
            except (OSError, ValueError) as exc:
                conflicts.append({"path": entry["path"], "error": str(exc)})
        if restored:
            _write_json(state / "active.json", active)
        return {"release_id": rid, "restored": restored, "conflicts": conflicts}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("preview", "publish", "preview-revoke", "revoke"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--approve")
    parser.add_argument("--release")
    parser.add_argument("--accept-shadows", action="store_true")
    args = parser.parse_args()
    try:
        config = strict_json(args.config.read_text(encoding="utf-8-sig"))
        if "wiki_session" in config:
            from exo.wiki_paths import wiki_state
            state = wiki_state(ROOT)
        else:
            state = local_state(ROOT)
        if args.action == "preview":
            result = preview(ROOT, config, state)
        elif args.action == "publish":
            result = publish(ROOT, config, state, args.approve, accept_shadows=args.accept_shadows)
        elif args.action == "preview-revoke":
            result = preview_revoke(state, args.release, config)
        else:
            result = revoke(state, args.release, config, args.approve)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, SyntaxError) as exc:
        emit({"error": str(exc)}, 1)
    emit(result, 1 if args.action == "revoke" and result["conflicts"] else 0)


if __name__ == "__main__":
    main()
