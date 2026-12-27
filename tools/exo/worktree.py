"""One external notebook per Git common directory. Hold its lock through each operation."""
from contextlib import contextmanager
import json
import os
import uuid

from .files import directory_lock, staged_file
from .protocol import strict_json, valid_id
from .scope import MemoryProblem, Scope, canonical, git_identity
from .storage import child, directory_id


def _members(folder, identity, joining=False):
    try:
        data = strict_json(child(folder, "members.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        if joining and not any(folder.iterdir()):
            return dict(identity=identity, project_id=str(uuid.uuid4()), members=[])
        raise ValueError("共享成员文件缺失，请保留现场并核对") from None
    if (set(data) != {"identity", "project_id", "members"} or data["identity"] != identity
            or not isinstance(data["members"], list)
            or data["members"] != sorted({valid_id(item) for item in data["members"]})
            or valid_id(data["project_id"]) in data["members"]):
        raise ValueError("共享成员或 Git 公共目录身份不一致")
    return data


@contextmanager
def shared_scope(store, cwd, args, *, verify=False):
    action = getattr(args, "action", None)
    manage = action in ("join", "leave")
    joining = action == "join" and not verify
    project = store.current_project(cwd, root=args.root, workspace=args.workspace)
    if manage and not canonical(cwd).samefile(project.root):
        raise ValueError("请从已确认的工作树根加入或退出")
    digest, identity = git_identity(project.root)
    folder = child(store.check(), "shared", digest, create=joining)
    if not folder.is_dir():
        raise ValueError("当前工作树未加入共享笔记")
    original = directory_id(folder)
    with directory_lock(folder):
        if (store.current_project(cwd, root=args.root, workspace=args.workspace) != project
                or git_identity(project.root) != (digest, identity)
                or directory_id(child(store.check(), "shared", digest)) != original):
            raise ValueError("等待期间工作树或存储身份已变化")
        data = _members(folder, identity, joining)
        members = set(data["members"])
        if (project.project_id in members) != (action != "leave"):
            if not manage or verify:
                raise ValueError("当前工作树未加入共享笔记或成员状态已变化")
            if joining:
                members.add(project.project_id)
            else:
                members.remove(project.project_id)
            data["members"] = sorted(members)
            dest = child(folder, "members.json")
            with staged_file(dest) as tmp:
                tmp.write_text(json.dumps(data), encoding="utf-8")
                os.replace(tmp, dest)
            try:
                if _members(folder, identity) != data:
                    raise ValueError("共享成员不一致")
            except (OSError, ValueError, TypeError) as exc:
                raise MemoryProblem("共享成员写后回读失败，状态未确认，勿自动重试。") from exc
        yield Scope(store, project.root, data["project_id"], digest)
