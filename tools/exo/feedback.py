"""Local, project-only feedback. Never index feedback as a note."""
from datetime import date, datetime, timedelta, timezone
import json
import os
import re

from .files import directory_lock, staged_file
from .history import PAGE_SIZE, WIDTH, brief, read, read_folder
from .protocol import strict_json, valid_id
from .storage import child


KINDS = ("work", "study")
OUTCOMES = ("helped", "neutral", "misled", "miss")


def today():
    return datetime.now(timezone.utc).date()


def _directory(project, create=False):
    if project.name != "project" or project.store.lookup(project.root) != project.project_id:
        raise ValueError("项目绑定已变化，请重新核对")
    return child(project.store.check(), "feedback", project.project_id, create=create)


def _validate(row, project_id, event_id):
    if row["project_id"] != project_id or row["event_id"] != valid_id(event_id):
        raise ValueError("反馈标识或项目不符")
    if row.get("withdrawn") is True and set(row) == {"project_id", "event_id", "withdrawn"}:
        return
    fields = {"project_id", "event_id", "kind", "outcome", "date"}
    day = date.fromisoformat(row["date"])
    if (row["kind"] not in KINDS or row["outcome"] not in OUTCOMES
            or day.isoformat() != row["date"] or day > today()):
        raise ValueError("反馈日期或类别无效")
    if row["outcome"] != "miss":
        fields.update(("topic_key", "record_id", "version"))
        valid_id(row["record_id"])
        if not all(re.fullmatch("[0-9a-f]{64}", row[key]) for key in ("version", "topic_key")):
            raise ValueError("反馈引用无效")
    if set(row) != fields:
        raise ValueError("反馈字段不符")


def _load(directory, project_id, event_id):
    path = child(directory, valid_id(event_id) + ".json")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        row = strict_json(raw.decode("utf-8"))
        _validate(row, project_id, event_id)
        return row
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        raise ValueError("反馈记录损坏，请核对") from exc


def _commit(project, directory, row):
    event_id = row["event_id"]
    target = child(directory, event_id + ".json")
    content = json.dumps(row, sort_keys=True).encode("utf-8")
    with staged_file(target) as tmp:
        tmp.write_bytes(content)
        if tmp.read_bytes() != content or child(_directory(project), target.name) != target:
            raise ValueError("反馈暂存核对失败")
        os.replace(tmp, target)
    try:
        if _load(_directory(project), project.project_id, event_id) != row:
            raise ValueError("反馈回读不一致")
    except (OSError, ValueError) as exc:
        raise ValueError("反馈提交状态未确认，请按原事件标识查证，勿重试") from exc
    return row


def _event(project, event_id, kind, outcome, topic, record_id, version):
    if project.name != "project" or event_id in (project.project_id, record_id):
        raise ValueError("反馈须使用独立标识和项目范围")
    event = dict(project_id=project.project_id, event_id=valid_id(event_id), kind=kind, outcome=outcome,
                 date=today().isoformat())
    if outcome == "miss":
        if any(v is not None for v in (topic, record_id, version)):
            raise ValueError("未找到不能关联笔记")
    else:
        if brief(topic, 100) == WIDTH or not record_id or not version:
            raise ValueError("请提供已选笔记及版本")
        event.update(topic_key=project.directory(topic).name, record_id=record_id, version=version)
    _validate(event, project.project_id, event_id)
    return event


def write(project, event_id, *, kind, outcome, topic=None, record_id=None, version=None):
    event = _event(project, event_id, kind, outcome, topic, record_id, version)
    directory = _directory(project, create=True)
    with directory_lock(directory):
        existing = _load(_directory(project), project.project_id, event_id)
        if existing is not None:
            if existing.get("withdrawn"):
                raise ValueError("反馈已撤回，不能重新提交")
            if existing != dict(event, date=existing["date"]):
                raise ValueError("同一标识已有不同反馈")
            return existing
        if topic is not None:
            history = read(project, topic)
            if (history.version != version or len(history.active) != 1
                    or history.active[0]["id"] != record_id):
                raise ValueError("所评笔记已变化，请重新选择")
        return _commit(project, directory, event)


def withdraw(project, event_id):
    directory = _directory(project)
    if not directory.exists():
        raise ValueError("未找到该反馈")
    with directory_lock(directory):
        row = _load(_directory(project), project.project_id, event_id)
        if row is None:
            raise ValueError("未找到该反馈")
        if row.get("withdrawn"):
            return row
        return _commit(project, directory, dict(project_id=project.project_id, event_id=event_id, withdrawn=True))


def _public(project, event_id, row, *, writing=False):
    result = dict(**project.describe(), event_id=event_id, read_only=not writing)
    if writing:
        result.update(reread=True)
    if row is None:
        return dict(result, state="missing")
    if row.get("withdrawn"):
        return dict(result, state="withdrawn")
    fields = ("kind", "outcome", "date", "record_id", "version")
    return dict(result, state="active", **{key: row[key] for key in fields if key in row})


def detail(project, event_id):
    row = _load(_directory(project), project.project_id, event_id)
    return _public(project, event_id, row)


def summary(project, page):
    directory = _directory(project)
    end = today()
    start = (end - timedelta(days=13)).isoformat()
    counts = {kind: dict.fromkeys(OUTCOMES, 0) for kind in KINDS}
    items = []
    if directory.exists():
        with directory_lock(directory):
            for path in _directory(project).iterdir():
                if path.suffix != ".json":
                    raise ValueError("反馈目录有异常条目")
                row = _load(directory, project.project_id, path.stem)
                if row is None:
                    raise ValueError("反馈目录已变化")
                if row.get("withdrawn") or row["date"] < start:
                    continue
                counts[row["kind"]][row["outcome"]] += 1
                items.append({k: row[k] for k in ("event_id", "kind", "outcome", "date")})
            _directory(project)
    items.sort(key=lambda r: (-date.fromisoformat(r["date"]).toordinal(), r["event_id"]))
    offset = (page - 1) * PAGE_SIZE
    return {**project.describe(), "read_only": True, "reported_only": True, "timezone": "UTC",
            "from": start, "through": end.isoformat(), "counts": counts, "total": len(items),
            "items": items[offset:offset + PAGE_SIZE], "page": page}


def match_event(project, event_id):
    try:
        row = _load(_directory(project), project.project_id, event_id)
        if not row or row.get("withdrawn"):
            raise ValueError("无有效反馈")
        linked = row["outcome"] != "miss"
        if linked:
            history = read_folder(project, project.topics(), row["topic_key"])
            if (history.version != row["version"] or len(history.active) != 1
                    or history.active[0]["type"] != "note" or history.active[0]["id"] != row["record_id"]):
                raise ValueError("版本不符")
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        # Do not expose the locator, path, raw history or conflicting values.
        raise ValueError("反馈不可用或所评笔记已变化，请重新核对，不生成改进建议") from exc
    return dict(**project.describe(), event_id=event_id, read_only=True, published=False,
                match="current" if linked else "unlinked", needs_example=True)


def review(project, args):
    if args.action == "improve-feedback":
        return match_event(project, args.event_id)
    return detail(project, args.event_id) if args.event_id else summary(project, args.page)


def submit(project, args):
    if args.action == "withdraw-feedback":
        row = withdraw(project, args.event_id)
    else:
        row = write(project, args.event_id, kind=args.kind, outcome=args.outcome, topic=args.topic,
                    record_id=args.record_id, version=args.version)
    return _public(project, args.event_id, row, writing=True)


def confirm(project, args):
    """Only read the selected event. Never resubmit to verify an ambiguous result."""
    row = _load(_directory(project), project.project_id, args.event_id)
    if args.action == "withdraw-feedback":
        if not row or not row.get("withdrawn"):
            raise ValueError("反馈撤回未确认")
    else:
        expected = _event(project, args.event_id, args.kind, args.outcome, args.topic, args.record_id, args.version)
        if not row or row.get("withdrawn") or row != dict(expected, date=row["date"]):
            raise ValueError("反馈记录与请求不符")
    return _public(project, args.event_id, row, writing=True)
