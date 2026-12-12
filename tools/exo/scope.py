"""Sparse project bindings. Resolving one caller never enumerates other projects."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .files import directory_lock, staged_file
from .protocol import strict_json, valid_id
from .storage import child, directory_id, memory_directory


class MemoryProblem(ValueError):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def canonical(value) -> Path:
    raw = os.fspath(value)
    if os.name == "nt":
        raw = re.sub(r"^/([a-zA-Z])/", r"\1:/", raw)
    # Windows realpath uses the final directory handle, including junctions and actual case.
    resolved = Path(raw).resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("项目根必须为可访问的目录")
    return resolved


def key(path: Path) -> str:
    # Normalize local drive aliases by volume, preserving the spelling of real components.
    value = path.as_posix()
    if os.name == "nt" and len(path.drive) == 2:
        value = f"volume-{path.stat().st_dev}/" + "/".join(path.parts[1:])
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def permitted(path: Path):
    excluded = [Path.home()]
    excluded.extend(Path(os.environ[k]) for k in ("TEMP", "TMP", "TMPDIR") if os.environ.get(k))
    if os.name == "nt":
        if os.environ.get("LOCALAPPDATA"):
            excluded.append(Path(os.environ["LOCALAPPDATA"]) / "Temp")
        if os.environ.get("SystemRoot"):
            excluded.append(Path(os.environ["SystemRoot"]) / "Temp")
    else:
        excluded.extend((Path("/tmp"), Path("/var/tmp")))
    if os.path.ismount(path) or any(p.exists() and path.samefile(p) for p in excluded):
        raise ValueError("不能绑定卷根、主目录或系统临时目录根")


@dataclass(frozen=True)
class Scope:
    store: "Store"
    root: Path | None = None
    project_id: str | None = None

    @property
    def name(self):
        return "project" if self.root else "personal"

    def describe(self):
        return dict(scope=self.name, project_id=self.project_id, root=str(self.root) if self.root else None)

    def directory(self, topic, create=False):
        memory = self.store.check(create=create)
        if self.root:
            if self.store.lookup(self.root) != self.project_id:
                raise ValueError("项目绑定已更改，请重新核对")
            parts = ("projects", self.project_id)
        else:
            parts = ("personal",)
        name = hashlib.sha256(topic.encode("utf-8")).hexdigest()
        return child(memory, *parts, name, create=create)


class Store:
    def __init__(self, home):
        self.home = home
        self.path = memory_directory(home)
        self.identity = directory_id(self.path) if self.path.exists() else None

    def check(self, create=False):
        path = memory_directory(self.home, create=create)
        if str(path) != str(self.path) or (self.identity and directory_id(path) != self.identity):
            raise ValueError("memory directory changed during request")
        if create and self.identity is None:
            self.identity = directory_id(path)
        return path

    def lookup(self, path: Path, *, reconfirm=False):
        digest = key(path)
        binding = child(self.check(), "bindings", digest + ".json")
        try:
            data = strict_json(binding.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if data.get("key") != digest or set(data) != {"key", "identity", "project_id"}:
            raise ValueError("项目绑定损坏，请核对")
        if data["identity"] != directory_id(path):
            if reconfirm:
                return None
            raise MemoryProblem("项目目录身份已变化，请重新确认。旧记录仍隔离。", choices=[str(path)])
        return valid_id(data["project_id"])

    def bind(self, path: Path):
        permitted(path)
        identity = directory_id(path)
        digest = key(path)
        folder = child(self.check(create=True), "bindings", create=True)
        with directory_lock(folder):
            current = self.lookup(path, reconfirm=True)
            if current:
                return Scope(self, path, current)
            project = str(uuid.uuid4())
            dest = child(folder, digest + ".json")
            with staged_file(dest) as tmp:
                tmp.write_text(json.dumps(dict(key=digest, identity=identity, project_id=project)),
                               encoding="utf-8")
                self.check()
                if directory_id(path) != identity or key(canonical(path)) != digest:
                    raise ValueError("项目目录已变化")
                os.replace(tmp, dest)
            if self.lookup(path) != project:
                raise ValueError("项目绑定尚未确认")
            return Scope(self, path, project)

    def project(self, cwd: Path, *, root=None, workspace=None, required=False, bind=False):
        here = canonical(cwd)
        ancestors = (here, *here.parents)

        def candidate(raw):
            requested = canonical(raw)
            for parent in ancestors:
                if str(parent) == str(requested) and parent.samefile(requested):
                    return parent
            raise ValueError("项目根或工作区必须包含当前调用目录")

        if root is not None:
            chosen = candidate(root)
            permitted(chosen)
            if bind:
                return self.bind(chosen)
            project = self.lookup(chosen)
            if not project:
                raise MemoryProblem("项目根未确认", choices=[str(chosen)])
            return Scope(self, chosen, project)

        reported = candidate(workspace) if workspace else None
        choices = [here]
        for path in ancestors:
            project = self.lookup(path)
            if project:
                permitted(path)
                return Scope(self, path, project)
            if path == reported or (path / ".git").exists():
                # A new nested workspace stops inheritance from any higher root.
                if path != here:
                    choices.append(path)
                elif bind:
                    return self.bind(path)
                break
        if required:
            raise MemoryProblem("先确认要使用哪个项目根，尚未保存。", choices=list(map(str, choices)))
        return None
