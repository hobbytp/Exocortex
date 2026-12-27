"""One small, readable Markdown document per topic, with optimistic version checks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import uuid

from .files import directory_lock, staged_file
from .protocol import strict_json, valid_id
from .scope import MemoryProblem, Scope
from .storage import child

WIDTH = "epub-to-pdf.width_px"
ABSENT = "absent"
PAGE_SIZE = 10
FIELDS = {"id", "type", "scope", "project_id", "topic", "value", "source", "time", "status", "replaces"}


def brief(text, limit):
    if (not isinstance(text, str) or not text.strip() or text != text.strip() or len(text) > limit
            or not text.isprintable() or re.search(
                r"(?i)(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]|"
                r"-----BEGIN .*PRIVATE KEY-----|\b(?:sk-|ghp_)[A-Za-z0-9_-]{15,}", text)):
        raise ValueError("只接受简短、非空、无凭据的单行摘要")
    return text


def value_for(topic, value):
    if topic != WIDTH:
        return brief(value, 600)
    if type(value) is not int or value <= 0:
        raise ValueError("EPUB 宽度必须为正整数 px")
    return value


def validate(scope, project_id, topic, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("空的主题历史")
    previous, seen = {}, set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != FIELDS or row["topic"] != topic
                or row["scope"] != scope or row["project_id"] != project_id
                or valid_id(row["id"]) in seen or not isinstance(row["replaces"], list)
                or not isinstance(row["time"], str) or not datetime.fromisoformat(row["time"]).tzinfo):
            raise ValueError("记录字段、范围或时间不一致")
        brief(row["source"], 180)
        if row["type"] == "withdrawal":
            if row["value"] is not None or row["status"] != "withdrawal" or not row["replaces"]:
                raise ValueError("无效的撤回记录")
            relation = "withdrawn"
        else:
            if (row["type"] != ("preference" if topic == WIDTH else "note")
                    or row["status"] not in ("active", "superseded", "withdrawn")):
                raise ValueError("记录类型或状态不匹配")
            value_for(topic, row["value"])
            relation = "superseded"
        for old in row["replaces"]:
            if previous.pop(old, None) != relation:
                raise ValueError("历史关系不一致")
        previous[row["id"]] = row["status"]
        seen.add(row["id"])
    if any(v not in ("active", "withdrawal") for v in previous.values()):
        raise ValueError("历史关系缺失")


def encode(topic, rows):
    body = json.dumps({"records": rows}, ensure_ascii=False, indent=2, allow_nan=False)
    return f"# {topic}\n\n```json\n{body}\n```\n".encode("utf-8")


@dataclass(frozen=True)
class History:
    scope: Scope
    topic: str
    version: str
    rows: list

    @property
    def active(self):
        return [r for r in self.rows if r["status"] == "active"]

    def current(self):
        records = self.active
        if len({r["value"] for r in records}) > 1:
            raise MemoryProblem(f"{self.scope.name} 范围有冲突，需指定本次值或明确更正。",
                                scope=self.scope.name, conflicts=records, version=self.version)
        return records[-1] if records else None

    def describe(self, *, history=False):
        row = self.current()
        result = dict(**self.scope.describe(), topic=self.topic, version=self.version, record=row,
                      value=row["value"] if row else None, verified=False)
        if history:
            result["history"] = self.rows
        return result


def _decode(scope, topic, raw):
    text = raw.decode("utf-8").replace("\r\n", "\n")
    start, end = f"# {topic}\n\n```json\n", "\n```\n"
    if not text.startswith(start) or not text.endswith(end):
        raise ValueError("Markdown 格式有误")
    parsed = strict_json(text[len(start):-len(end)])
    if set(parsed) != {"records"}:
        raise ValueError("历史格式有误")
    validate(scope.name, scope.project_id, topic, parsed["records"])
    return History(scope, topic, hashlib.sha256(raw).hexdigest(), parsed["records"])


def read(scope: Scope, topic: str) -> History:
    try:
        path = child(scope.directory(topic), "history.md")
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return History(scope, topic, ABSENT, [])
        return _decode(scope, topic, raw)
    except (OSError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise MemoryProblem(f"{scope.name} 范围的记录损坏、值非法或不可读，请核对后再用。",
                            scope=scope.name) from exc


def read_folder(scope, base, name):
    raw = child(base, name, "history.md").read_bytes()
    topic = brief(raw.partition(b"\n")[0].decode("utf-8").rstrip("\r").removeprefix("# "), 100)
    if hashlib.sha256(topic.encode("utf-8")).hexdigest() != name:
        raise ValueError("主题目录与题名不符")
    return _decode(scope, topic, raw)


def find_notes(scope: Scope, search, page):
    needle = search.casefold() if search is not None else ""
    items = []
    try:
        base = scope.topics()
        for folder in base.iterdir() if base.exists() else ():
            history = read_folder(scope, base, folder.name)
            topic, row = history.topic, history.current()
            if row and row["type"] == "note" and (needle in topic.casefold() or needle in row["value"].casefold()):
                items.append({k: row[k] for k in ("topic", "source", "id", "time")})
        scope.topics()
    except (OSError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        # Conflicting values and partial hits must never escape a metadata-only query.
        raise MemoryProblem(f"{scope.name} 范围的记录损坏、冲突或不可读，请核对。", scope=scope.name) from exc
    items.sort(key=lambda item: (item["topic"].casefold(), item["topic"], item["id"]))
    start = (page - 1) * PAGE_SIZE
    return dict(**scope.describe(), verified=False, page=page, total=len(items), items=items[start:start + PAGE_SIZE])


def save(scope: Scope, topic, action, value, source, version):
    """The first read and the locked read are deliberately independent."""
    first = read(scope, topic)
    expected = version if version is not None else first.version
    directory = scope.directory(topic, create=True)
    with directory_lock(directory):
        current = read(scope, topic)
        active = current.active
        if current.version != expected:
            raise MemoryProblem("主题版本已变化。请核对两个值，未保存拟议修改，勿自动重试。",
                                scope=scope.name, committed=active, proposed=dict(value=value, source=source,
                                                                                 action=action))
        if action == "save" and active:
            current.current()
            raise MemoryProblem("已有记录。更正或撤回需先核实原值和版本。",
                                scope=scope.name, committed=active, version=current.version)
        if action != "save" and not active:
            raise ValueError("没有可更正或撤回的记录")
        withdrawing = action == "withdraw"
        for row in active:
            row["status"] = "withdrawn" if withdrawing else "superseded"
        record = dict(id=str(uuid.uuid4()), topic=topic, value=value, scope=scope.name,
                      project_id=scope.project_id, source=source, time=datetime.now(timezone.utc).isoformat(),
                      type="withdrawal" if withdrawing else ("preference" if topic == WIDTH else "note"),
                      status="withdrawal" if withdrawing else "active", replaces=[r["id"] for r in active])
        rows = [*current.rows, record]
        validate(scope.name, scope.project_id, topic, rows)
        data = encode(topic, rows)
        dest = child(directory, "history.md")
        with staged_file(dest) as tmp:
            tmp.write_bytes(data)
            if tmp.read_bytes() != data or scope.directory(topic) != directory:
                raise ValueError("记录暂存核对失败")
            child(directory, "history.md")
            os.replace(tmp, dest)
        try:
            checked = read(scope, topic)
            if checked.version != hashlib.sha256(data).hexdigest() or checked.rows != rows:
                raise ValueError("内容不一致")
        except (OSError, ValueError) as exc:
            raise MemoryProblem("写后回读失败，保存状态未确认。请先查回，勿自动重试。") from exc
        return dict(**checked.describe(), change=checked.rows[-1], reread=True)
