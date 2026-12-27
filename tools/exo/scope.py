"""Sparse project bindings. Resolving one caller never enumerates other projects."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

from .files import directory_lock, staged_file
from .protocol import strict_json, valid_id
from .storage import child, directory_id, key, memory_directory


class MemoryProblem(ValueError):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def canonical(value, base=None) -> Path:
    raw = os.fspath(value)
    if os.name == "nt":
        raw = re.sub(r"^/([a-zA-Z])/", r"\1:/", raw)
    # Windows realpath uses the final directory handle, including junctions and actual case.
    resolved = (base / raw if base else Path(raw)).resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("项目根必须为可访问的目录")
    return resolved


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


def git_identity(root):
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_CONFIG_PARAMETERS")):
        raise ValueError("请移除重定向工作树的 Git 环境变量后重试")
    # Codex also trusts nested repositories. Keep only its explicit grant for this root.
    env = os.environ.copy()
    count = env.pop("GIT_CONFIG_COUNT", "0")
    if not re.fullmatch("[0-9]+", count):
        raise ValueError("Git 环境配置数量无效")
    for index in range(int(count)):
        value = env.pop(f"GIT_CONFIG_VALUE_{index}", "")
        if env.pop(f"GIT_CONFIG_KEY_{index}", None) != "safe.directory" or not Path(value).is_absolute():
            raise ValueError("Git 环境配置仅允许指定绝对路径的 safe.directory")
        if Path(value) == root:
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0=value)
    marker = child(root, ".git")
    if not marker.exists():
        raise ValueError("共享需要已绑定的 Git 工作树根")
    # On Windows an unqualified executable may resolve inside the calling project.
    name = "git.exe" if os.name == "nt" else "git"
    executable = next((p / name for p in map(Path, os.get_exec_path())
                       if p.is_absolute() and (p / name).is_file()), None)
    if not executable:
        raise ValueError("共享需要 Git")

    def git(*options):
        result = subprocess.run([executable, "-C", root, *options], capture_output=True, env=env,
                                check=True, timeout=15, stdin=subprocess.DEVNULL)
        return result.stdout.decode("utf-8")

    try:
        paths = git("rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir",
                    "--absolute-git-dir", "--show-superproject-working-tree").splitlines()
        top, common, private = map(canonical, paths)
        entries = git("worktree", "list", "--porcelain", "-z").split("\0\0")
        matches = [e for e in entries if e.startswith("worktree ")
                   and Path(e.partition("\0")[0][9:]) == root]
        if not root.samefile(top) or len(matches) != 1 or "\0prunable" in matches[0] or "\0bare" in matches[0]:
            raise ValueError("工作树未登记")
        if marker.is_file():
            backlink = child(private, "gitdir").read_text(encoding="utf-8").rstrip("\r\n")
            if not marker.samefile(private / backlink) or not private.parent.samefile(common / "worktrees"):
                raise ValueError("工作树登记不一致")
        elif not marker.samefile(private) or not private.samefile(common):
            raise ValueError("仓库目录不一致")
        return key(common), directory_id(common)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("无法核实当前 Git 工作树、登记或公共目录") from exc


@dataclass(frozen=True)
class Scope:
    store: "Store"
    root: Path | None = None
    project_id: str | None = None
    book: str | None = None

    @property
    def name(self):
        if self.book:
            return "shared"
        return "project" if self.root else "personal"

    def describe(self):
        return dict(scope=self.name, project_id=self.project_id, root=str(self.root) if self.root else None)

    def topics(self, create=False):
        memory = self.store.check(create=create)
        if self.book:
            return child(memory, "shared", self.book, "topics", create=create)
        if self.root:
            if self.store.lookup(self.root) != self.project_id:
                raise ValueError("项目绑定已更改，请重新核对")
            return child(memory, "projects", self.project_id, create=create)
        return child(memory, "personal", create=create)

    def directory(self, topic, create=False):
        name = hashlib.sha256(topic.encode("utf-8")).hexdigest()
        return child(self.topics(create), name, create=create)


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
            requested = canonical(raw, here)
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

    def current_project(self, cwd, *, root=None, workspace=None):
        project = self.project(cwd, workspace=workspace, required=True)
        if root is not None and key(canonical(root, cwd)) != key(project.root):
            raise ValueError("只能使用当前位置最近的已确认项目根")
        return project
