"""Shared scope and preference resolution for skills and the EPUB worker."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys

from . import feedback
from .history import (MAX_NOTE_BYTES, WIDTH, brief, check_note_metadata, find_notes, note_receipt, read,
                      save, short_note, value_for)
from .protocol import failure, request_id, valid_id
from .release import verify_installed
from .scope import MemoryProblem, Scope, Store
from .worktree import shared_scope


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


def current_project(store, args, cwd):
    project = store.current_project(cwd, root=args.root, workspace=args.workspace)
    if args.project_id is not None and project.project_id != args.project_id:
        raise ValueError("项目已改变，请重新选择。")
    return project


def selected_note(scope, args):
    try:
        result = read(scope, brief(args.topic, 100)).describe()
    except MemoryProblem:
        # An ordinary conflict response includes the other active values.
        raise ValueError("所选记录不可用，请重新选择。") from None
    if not result["record"] or result["record"]["id"] != args.record_id:
        raise ValueError("所选记录已变化，请重新选择。")
    return result


def select_scope(store, args):
    if args.scope == "personal":
        return Scope(store)
    if args.project_id is not None:
        return current_project(store, args, Path.cwd())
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


def read_note_input(topic, expected):
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None or stream.isatty():
        raise ValueError("请用独立二进制管道传递正文")
    # Every normalized LF may have occupied two bytes on the wire.
    data = stream.read(2 * MAX_NOTE_BYTES + 1)
    if len(data) > 2 * MAX_NOTE_BYTES:
        raise ValueError(f"输入过大，换行规范化后正文上限 {MAX_NOTE_BYTES} 字节")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError("正文必须是严格 UTF-8") from None
    text = value_for(topic, text)
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
        raise ValueError("正文摘要不符，请核对原稿")
    return text


def learn(store, args, shared=None):
    if args.action in ("feedback", "withdraw-feedback"):
        return feedback.submit(current_project(store, args, Path.cwd()), args)
    if args.action in ("join", "leave"):
        return dict(**shared.describe(), member=args.action == "join", reread=True)
    if args.action == "bind":
        if (args.scope != "project" or not args.root
                or any(v is not None for v in (args.topic, args.value, args.source, args.version))):
            raise ValueError("绑定只接受明确选定的 --scope project --root 目录")
        return dict(**select_scope(store, args).describe(), reread=True)
    topic, source = args.topic, args.source
    if args.action in ("correct", "withdraw") and not re.fullmatch("[0-9a-f]{64}", args.version or ""):
        raise ValueError("更正或撤回前请查回同一范围和主题，传入原 --version")
    if args.action == "save" and args.version is not None:
        raise ValueError("新增记录不使用更正版本")
    value = args.value
    if args.action == "withdraw":
        if value is not None:
            raise ValueError("撤回不能同时设置新值")
    elif not args.value_stdin:
        if topic == WIDTH and re.fullmatch("[0-9]+", value or ""):
            value = int(value)
        elif topic != WIDTH:
            brief(value, 600)
        value_for(topic, value)
    try:
        result = save(shared or select_scope(store, args), topic, args.action, value, source, args.version)
        return note_receipt(result) if args.value_stdin else result
    except MemoryProblem as exc:
        rows = exc.details.get("committed", exc.details.get("conflicts", []))
        if (args.project_id is not None or args.value_stdin
                or any(r["type"] == "note" and not short_note(r["value"]) for r in rows)):
            raise ValueError(str(exc)) from None
        raise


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


def page_number(raw):
    if raw is not None and not re.fullmatch("[1-9][0-9]*", raw):
        raise ValueError("页码必须是正整数")
    return int(raw or 1)


def arguments(parser, name, argv):
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--workspace")
    parser.add_argument("--root")
    writing = name == "exo-learn"
    parser.add_argument("--project-id")
    if name == "exo-recall":
        parser.add_argument("--record-id")
        selector = parser.add_mutually_exclusive_group(required=True)
        selector.add_argument("--topic")
        selector.add_argument("--list-topics", action="store_true")
        selector.add_argument("--search")
        parser.add_argument("--page")
    elif name == "exo-review":
        selector = parser.add_mutually_exclusive_group(required=True)
        selector.add_argument("--topic")
        selector.add_argument("--feedback", action="store_true")
        parser.add_argument("--event-id")
        parser.add_argument("--page")
    elif name == "exo-improve":
        selector = parser.add_mutually_exclusive_group(required=True)
        selector.add_argument("--topic")
        selector.add_argument("--event-id")
    if writing:
        parser.add_argument("--topic")
        parser.add_argument("--scope", required=True, choices=["project", "personal", "shared"])
        parser.add_argument("--action", default="save", choices=[
            "bind", "save", "correct", "withdraw", "join", "leave", "feedback", "withdraw-feedback"])
        parser.add_argument("--event-id")
        parser.add_argument("--record-id")
        parser.add_argument("--kind", choices=feedback.KINDS)
        parser.add_argument("--outcome", choices=feedback.OUTCOMES)
        parser.add_argument("--value")
        parser.add_argument("--value-stdin", action="store_true")
        parser.add_argument("--value-sha256")
        parser.add_argument("--source")
        parser.add_argument("--version")
    elif name in ("exo-review", "exo-improve"):
        parser.add_argument("--scope", choices=["project", "personal"], default="project")
    else:
        parser.add_argument("--scope", choices=["visible", "project", "personal", "shared"], default="visible")
        parser.add_argument("--history", action="store_true")
    # A repeated scope, action, version, etc. must never silently change the intended operation.
    flags = [a.split("=", 1)[0] for a in argv if a.startswith("--")]
    if len(flags) != len(set(flags)):
        raise ValueError("重复参数，请确认调用范围")
    try:
        args = parser.parse_args(argv)
    except ValueError:
        if "--value-stdin" in flags or "--value-sha256" in flags:
            raise ValueError("标准输入参数无效") from None
        raise
    if writing and (args.value_stdin or args.value_sha256 is not None):
        if (not args.value_stdin or not re.fullmatch("[0-9a-f]{64}", args.value_sha256 or "")
                or args.value is not None or args.action not in ("save", "correct") or args.topic == WIDTH):
            raise ValueError("普通笔记新增、更正只可选用 --value 或独立标准输入及正文摘要")
        if ((args.action == "correct" and not re.fullmatch("[0-9a-f]{64}", args.version or ""))
                or (args.action == "save" and args.version is not None)):
            raise ValueError("仅更正时需要原版本")
    if name == "exo-improve" and args.event_id is not None:
        if args.scope != "project" or "--scope" not in flags:
            raise ValueError("反馈复盘须明确指定本项目")
        valid_id(args.project_id)
        valid_id(args.event_id)
        args.action = "improve-feedback"
        return args
    if name == "exo-review":
        if args.feedback:
            if args.scope != "project" or "--scope" not in flags:
                raise ValueError("反馈汇总须明确指定本项目")
            if args.event_id is not None or args.page is not None or args.project_id is not None:
                valid_id(args.project_id)
            if args.event_id is not None:
                valid_id(args.event_id)
                if args.page is not None:
                    raise ValueError("反馈详情不接受页码")
            else:
                args.page = page_number(args.page)
            args.action = "review-feedback"
            return args
        if args.event_id is not None or args.page is not None:
            raise ValueError("按题名复核不接受反馈参数")
    if writing:
        if args.action in ("feedback", "withdraw-feedback"):
            valid_id(args.project_id)
            valid_id(args.event_id)
            if (args.scope != "project" or args.run_id == args.event_id or args.value is not None
                    or args.source is not None):
                raise ValueError("反馈必须明确指定当前项目和独立事件，不接受正文或出处")
            if args.action == "withdraw-feedback" and any(v is not None for v in (
                    args.topic, args.version, args.record_id, args.kind, args.outcome)):
                raise ValueError("撤回反馈只接受项目和事件标识")
            if args.action == "feedback" and (not args.kind or not args.outcome):
                raise ValueError("请指定工作或学习及反馈结果")
            return args
        if any(v is not None for v in (args.event_id, args.record_id, args.kind, args.outcome)):
            raise ValueError("普通笔记不接受反馈参数")
        if args.action in ("save", "correct", "withdraw"):
            check_note_metadata(args.topic, args.source)
    if args.project_id is not None:
        valid_id(args.project_id)
        if args.scope != "project" or args.topic == WIDTH or (name != "exo-recall" and
                (not writing or args.action not in ("save", "correct"))):
            raise ValueError("项目标识仅用于本项目笔记")
    if args.scope == "personal" and (args.root is not None or args.workspace is not None):
        raise ValueError("个人层不能指定项目目录")
    if args.scope == "shared" and args.topic == WIDTH:
        raise ValueError("共享范围只接受笔记，不能读写工具偏好")
    if writing and args.action in ("join", "leave"):
        if (args.scope != "shared" or not args.root or any(v is not None for v in (
                args.workspace, args.topic, args.value, args.source, args.version))):
            raise ValueError("加入或退出只接受 --scope shared 和明确选定的 --root")
    if name == "exo-recall":
        if args.project_id is not None or args.record_id is not None:
            if (args.history or args.topic == WIDTH or args.scope == "visible"
                    or (args.scope == "project" and args.project_id is None)):
                raise ValueError("选读只接受明确范围的有效笔记，项目还需原项目标识")
            if args.topic is not None:
                valid_id(args.record_id)
            elif args.record_id is not None:
                raise ValueError("查找不能指定记录标识")
        if args.topic is not None:
            if args.page is not None:
                raise ValueError("按主题查询不能翻页")
        else:
            if args.scope == "visible" or args.history:
                raise ValueError("查找需显式指定单一范围，不能查询历史")
            if args.search is not None and not args.search.strip():
                raise ValueError("搜索词不能为空")
            args.page = page_number(args.page)
            args.action = "list" if args.list_topics else "search"
    return args


def effective_args(name, args):
    effective = dict(tool=name, topic=args.topic, scope=args.scope, action=getattr(args, "action", "read"))
    if name == "exo-learn" and args.value_stdin:
        effective.update(value_sha256=args.value_sha256, version=args.version)
    if effective["action"] == "review-feedback":
        return dict(effective, project_id=args.project_id, event_id=args.event_id, page=args.page)
    if effective["action"] in ("feedback", "withdraw-feedback", "improve-feedback"):
        return dict(effective, topic=None, project_id=args.project_id, event_id=args.event_id)
    if args.project_id is not None:
        effective.update(project_id=args.project_id)
        if name != "exo-recall" and args.version is not None:
            effective.update(version=args.version)
    if name == "exo-recall" and (args.project_id is not None or args.record_id is not None):
        effective.update(record_id=args.record_id)
    if effective["action"] in ("list", "search"):
        effective.update(search=args.search, page=args.page)
    return effective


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
        if name == "exo-learn" and args.value_stdin:
            args.value = read_note_input(args.topic, args.value_sha256)
        store = Store(home)
        if args.scope == "shared":
            with shared_scope(store, Path.cwd(), args) as scope:
                if name == "exo-learn":
                    result = learn(store, args, scope)
                elif args.topic is None:
                    result = find_notes(scope, args.search, args.page)
                elif args.record_id:
                    result = selected_note(scope, args)
                else:
                    result = read(scope, brief(args.topic, 100)).describe(history=args.history)
        elif name == "exo-learn":
            result = learn(store, args)
        elif name == "exo-recall" and args.topic is None:
            scope = Scope(store) if args.scope == "personal" else current_project(store, args, Path.cwd())
            result = find_notes(scope, args.search, args.page)
        elif name == "exo-recall" and args.record_id:
            result = selected_note(select_scope(store, args), args)
        elif name == "exo-recall":
            result = visible(store, brief(args.topic, 100), scope=args.scope, root=args.root,
                             workspace=args.workspace, history=args.history)
        elif getattr(args, "action", None) in ("review-feedback", "improve-feedback"):
            result = feedback.review(current_project(store, args, Path.cwd()), args)
        elif name in ("exo-review", "exo-improve"):
            result = review(store, name, args)
        else:
            raise ValueError("unsupported memory command")
        msg.update(status="ok", exit_code=0, reason=None, result=result,
                   checks={"reread": result.get("reread", False)},
                   effective_args=effective_args(name, args))
    except MemoryProblem as exc:
        msg.update(reason=str(exc), checks=dict(stage="memory", **exc.details))
    except (KeyError, ValueError, TypeError, OSError, RuntimeError) as exc:
        msg.update(reason=f"memory: {exc}")
    return msg
