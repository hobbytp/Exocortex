"""Shared scope and preference resolution for skills and the EPUB worker."""
from __future__ import annotations

import os
from pathlib import Path
import re

from .history import WIDTH, brief, read, save, value_for
from .protocol import failure, request_id
from .release import verify_installed
from .scope import MemoryProblem, Scope, Store


def visible(store, topic, *, scope="visible", root=None, workspace=None, history=False):
    if scope != "personal":
        project = store.project(Path.cwd(), root=root, workspace=workspace, required=scope == "project")
        if project:
            found = read(project, topic).describe(history=history)
            if found["record"] or scope == "project":
                return found
    found = read(Scope(store), topic).describe(history=history)
    if found["record"] or scope == "personal":
        return found
    return dict(scope="default" if topic == WIDTH else "none", project_id=None, root=None,
                topic=topic, value=1000 if topic == WIDTH else None, record=None, verified=False)


def select_scope(store, args):
    if args.scope == "personal":
        return Scope(store)
    return store.project(Path.cwd(), root=args.root, workspace=args.workspace, required=True,
                         bind=args.action in ("save", "bind"))


def epub_width(home, explicit):
    store = Store(home)
    if explicit is not None:
        # Validate the selected store but do not even resolve a project or its topics.
        return explicit, "explicit", []
    choice = visible(store, WIDTH)
    row = choice["record"]
    refs = [{k: row[k] for k in ("id", "scope", "source", "topic", "value")}] if row else []
    return str(choice["value"]) + "px", choice["scope"], refs


def learn(store, args):
    if args.action == "bind":
        if (args.scope != "project" or not args.root
                or any(v is not None for v in (args.topic, args.value, args.source, args.version))):
            raise ValueError("绑定只接受明确选定的 --scope project --root 目录")
        return dict(**select_scope(store, args).describe(), reread=True)
    topic = brief(args.topic, 100)
    source = brief(args.source, 180)
    if args.action in ("correct", "withdraw") and not re.fullmatch("[0-9a-f]{64}", args.version or ""):
        raise ValueError("更正或撤回前请查回同一范围和主题，传入原 --version")
    if args.action == "save" and args.version is not None:
        raise ValueError("新增记录不使用更正版本")
    value = args.value
    if args.action == "withdraw":
        if value is not None:
            raise ValueError("撤回不能同时设置新值")
    else:
        if topic == WIDTH and re.fullmatch("[0-9]+", value or ""):
            value = int(value)
        value_for(topic, value)
    return save(select_scope(store, args), topic, args.action, value, source, args.version)


def review(store, name, args):
    report = visible(store, brief(args.topic, 100), scope=args.scope, root=args.root,
                     workspace=args.workspace, history=True)
    row = report["record"]
    report.update(read_only=True, current_checks=["范围、主题、历史关系和当前有效状态"],
                  unverified=["用户提供的原始出处未重新核实"])
    if row and row["type"] == "note" and "缺章" in (row["topic"] + row["value"]):
        report["current_checks"].extend(["按首个 OPF 的原始阅读位置逐项核对资源、加载和页段",
                                         "有缺失时阻止提交，保留已有文件"])
        report["unverified"].append("未重新运行案例，未检查公式与版式保真度")
        if name == "exo-improve":
            report["candidate"] = dict(
                change="候选改动是在失败摘要中并列标出首个缺失的阅读位置、资源名和未尝试的项数。",
                reproduce="用合成 EPUB 声明 C、A、B，缺少第二项 A 的 XHTML，再用完整版本对照。",
                pass_if="缺章时失败并返回 1，指出第 2 项且不替换已有 PDF。完整对照返回 0，回读顺序为 C、A、B。",
                published=False)
    elif name == "exo-improve":
        raise ValueError("没有可复现的已选案例。请指定已保存且脱敏的缺章案例。")
    return report


def arguments(parser, name, argv):
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--workspace")
    parser.add_argument("--root")
    writing = name == "exo-learn"
    parser.add_argument("--topic", required=not writing)
    if writing:
        parser.add_argument("--scope", required=True, choices=["project", "personal"])
        parser.add_argument("--action", choices=["bind", "save", "correct", "withdraw"], default="save")
        parser.add_argument("--value")
        parser.add_argument("--source")
        parser.add_argument("--version")
    elif name in ("exo-review", "exo-improve"):
        parser.add_argument("--scope", choices=["project", "personal"], default="project")
    else:
        parser.add_argument("--scope", choices=["visible", "project", "personal"], default="visible")
        parser.add_argument("--history", action="store_true")
    # A repeated scope, action, version, etc. must never silently change the intended operation.
    flags = [a.split("=", 1)[0] for a in argv if a.startswith("--")]
    if len(flags) != len(set(flags)):
        raise ValueError("重复参数，请确认调用范围")
    args = parser.parse_args(argv)
    if args.scope == "personal" and (args.root is not None or args.workspace is not None):
        raise ValueError("个人层不能指定项目目录")
    return args


def execute(home, argv, parser):
    name = argv[0]
    msg = failure("memory call not initialized", stage="memory")
    try:
        msg["run_id"] = request_id(argv)
        args = arguments(parser, name, argv[1:])
        if args.run_id != msg["run_id"]:
            raise ValueError("mismatched run_id")
        installed = os.environ.get("EXOCORTEX_SKILL_SOURCE")
        if installed:
            msg.update(verify_installed(home, name, Path(installed)))
        store = Store(home)
        if name == "exo-learn":
            result = learn(store, args)
        elif name == "exo-recall":
            result = visible(store, brief(args.topic, 100), scope=args.scope, root=args.root,
                             workspace=args.workspace, history=args.history)
        elif name in ("exo-review", "exo-improve"):
            result = review(store, name, args)
        else:
            raise ValueError("unsupported memory command")
        msg.update(status="ok", exit_code=0, reason=None, result=result,
                   checks={"reread": result.get("reread", False)},
                   effective_args=dict(tool=name, topic=args.topic, scope=args.scope,
                                       action=getattr(args, "action", "read")))
    except MemoryProblem as exc:
        msg.update(reason=str(exc), checks=dict(stage="memory", **exc.details))
    except (KeyError, ValueError, TypeError, OSError, RuntimeError) as exc:
        msg.update(reason=f"memory: {exc}")
    return msg
