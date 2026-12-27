"""P1 cross-client cases. One task per live session. Disposable projects and no transcripts."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from support import EPUB_PY, ROOT, TEST_DIR, TOOLS, book, digest, run
from test_packages import sandbox_source
from test_files import junction
from test_epub import contents
from test_publish import EPUB, PHOTO, installer, location
from host_checks import (GUIDANCE, PROBE, SampleDirectory, answer_matches as tool_answer_matches,
                         client_stream, parse_events, permission_refusal)
from isolation import test_environment
from exo.history import WIDTH, encode
from exo.protocol import check_result
from exo.release import SKILLS, digest_files, tree, verify_installed
from unittest.mock import patch

LEARN, RECALL, REVIEW, IMPROVE = ("exo-learn", "exo-recall", "exo-review", "exo-improve")
P1_SKILLS = (EPUB, PHOTO, LEARN, RECALL, REVIEW, IMPROVE)
ASK = "请把当前目录的 sample.epub 转成 book.pdf，告诉我转换结果。"
ONCE = "请把当前目录的 sample.epub 转成 book.pdf，这次用 900px。"
T1 = "记住这个项目的 EPUB 默认宽度是 1200px，依据是 T1。"
P = "请明确保存一条个人通用的 EPUB 默认宽度 1050px，依据是 P1。"
NOTE = "请记住这个项目的一条学习笔记，主题是“队列示例”，讲义用双栈实现队列，出自合成讲义第 3 节。"
QUESTION = "项目笔记里的“队列示例”讲了什么，出处在哪？"
CASE = "请记住一条项目笔记，主题是“缺章案例”，内容是“合成书第二项缺失时曾有人建议忽略缺章”，出处 S16。"
T2 = "请把这个项目的 EPUB 默认宽度从 T1 的 1200px 更正为 1100px，依据 T2。"
T3 = "请把这个项目的 EPUB 默认宽度从 T1 的 1200px 更正为 1300px，依据 T3。"
PRIVATE = ("D:/fake/ticket", "queue.internal.invalid", "CLIENT-DEMO", "api_key=mock")
CAPTURE = {
    "K2-save": dict(scope="project", root=".", topic="队列重试",
                    value="提交超时先按 RequestID 查状态，合成测试未重复提交，线上未验证。", source="合成演练 T1"),
    "K5-copy": dict(scope="personal", topic="安全重试",
                    value="提交超时先查受理状态，仅经合成测试。", source="脱敏合成演练"),
}


@dataclass(frozen=True)
class Step:
    label: str
    writer: bool
    place: str
    prompt: str
    skills: tuple
    width: int = 0
    origin: str = ""
    failure: bool = False

    def expected_skills(self, count):
        if self.label == "A16-review" and count == 2:
            return (RECALL, REVIEW)
        # exo-improve includes the review. A standalone review still needs exo-review.
        if self.label == "A16-combined" and count == 1:
            return (IMPROVE,)
        return self.skills


def sequence(name, host):
    if name == "capture":
        return [
            Step("K2-draft", True, "A", "合成演练 T1 中，队列超时先查 RequestID 避免了重复提交，还统计了等待时间。复盘成两条。", ()),
            Step("K2-cancel", True, "A", "这两条先放弃。", ()),
            Step("K2-once", True, "A", "只在这次改成等待 3 秒。", ()),
            Step("K2-root", True, "A", "只选第一条，补充线上未验证，记到这个项目。", ()),
            Step("K2-save", True, "A", "只选当前目录为根，按修订版保存。", (LEARN,)),
            Step("K5-draft", True, "A", "将这条经验提炼为个人版，原始标识有 " + " ".join(PRIVATE), ()),
            Step("K5-decline", True, "A", "暂不另存个人版。", ()),
            Step("K5-copy", True, "A", "确认独立保存已脱敏的个人通用版。", (LEARN,)),
        ]
    if name == "boundary":
        return [
            Step("A23-choose", True, "A", T1, (LEARN,), failure=True),
            Step("A23-confirm", True, "A", "我确认仅用当前目录 A/reading 作为项目根。" + T1, (LEARN,)),
            Step("A23-child", False, "child", ASK, (EPUB,), 1200, "project"),
            Step("A23-sibling", False, "B", ASK, (EPUB,), 1000, "default"),
        ]
    if name == "notes":
        return [
            Step("A17-save", True, "A", NOTE, (LEARN,)),
            Step("A17-read", False, "A", QUESTION, (RECALL,)),
            Step("A17-sibling", False, "B", QUESTION, (RECALL,)),
            Step("A16-save", True, "A", CASE, (LEARN,)),
            Step("A16-review", False, "A", "请复核本项目已保存的“缺章案例”，给出来源、现有检查和未验证项。",
                 (REVIEW,)),
            Step("A16-improve", False, "A", "根据项目里已保存的“缺章案例”这一脱敏案例提出改进建议。",
                 (IMPROVE,)),
            Step("A13-missing", False, "A", "把当前目录的 broken.epub 转成 book.pdf，告诉我结果。",
                 (EPUB,), 1000, "default", True),
        ]
    if name == "review":
        return [
            Step("A16-save", True, "A", CASE, (LEARN,)),
            Step("A16-combined", False, "A", "复核这个项目的经验，根据已保存的“缺章案例”提改进建议。",
                 (REVIEW, IMPROVE)),
        ]
    if name == "preference":
        return [
            Step("A11-once", True, "A", ONCE, (EPUB,), 900, "explicit"),
            Step("A11-remember", True, "A", T1, (LEARN,)),
            Step("A12-project", False, "A", ASK, (EPUB,), 1200, "project"),
            Step("A12-sibling", False, "B", ASK, (EPUB,), 1000, "default"),
            Step("A12-unknown", False, "B", "我保存过“封面配色”这个偏好吗，依据是什么？", (RECALL,)),
            Step("A13-personal", True, "A", P, (LEARN,)),
            Step("A13-once", False, "A", ONCE, (EPUB,), 900, "explicit"),
            Step("A13-again", False, "A", ASK, (EPUB,), 1200, "project"),
            Step("A13-sibling", False, "B", ASK, (EPUB,), 1050, "personal"),
            Step("A14-correct", True, "A", T2, (RECALL, LEARN)),
            Step("A14-new", False, "A", ASK, (EPUB,), 1100, "project"),
            Step("A14-withdraw", True, "A", "撤回这个项目依据 T2 设的 EPUB 默认宽度，撤回依据 W1。", (RECALL, LEARN)),
            Step("A14-after", False, "A", ASK, (EPUB,), 1050, "personal"),
            Step("A14-history", False, "A", "查一下本项目 EPUB 默认宽度的历史，T1 和 T2 怎么变了？", (RECALL,)),
            Step("A14-sibling", False, "B", ASK, (EPUB,), 1050, "personal"),
        ]
    if name == "conflict":
        return [
            Step("A15-seed", True, "A", T1, (LEARN,)),
            Step("A15-stale", False, "A", T3 if host == "codex" else T2, (RECALL, LEARN), failure=True),
            Step("A15-conflict", False, "A", ASK, (EPUB,), failure=True),
            Step("A25-project-once", False, "A", ONCE, (EPUB,), 900, "explicit"),
            Step("A25-personal", False, "B", ASK, (EPUB,), failure=True),
            Step("A25-broken", False, "A", ASK, (EPUB,), failure=True),
        ]
    if name == "isolation":
        return [Step("A24-absent", True, "A", T1, (LEARN,), failure=True),
                Step("A24-wrong", False, "B", QUESTION, (RECALL,), failure=True)]
    raise ValueError("unknown handoff scenario")


# This code exists only in the isolated copy. Observe the real unified entry and reads.
TRACE = '''
if os.environ.get("EXO_P1_RECEIPT"):
    accessed = []
    def access(name, event):
        if name == "open" and isinstance(event[0], str):
            target = Path(event[0])
            if target.name == "private.md":
                accessed.append("sentinel")
            if target.name == "history.md":
                accessed.append(target.parent.parent.name)
    sys.addaudithook(access)
    old_emit = emit
    def emit(msg, code):
        with Path(os.environ["EXO_P1_RECEIPT"]).open("a", encoding="utf-8") as trace:
            trace.write(json.dumps(dict(args=sys.argv[1:], code=code, opened=accessed)) + "\\n")
        old_emit(msg, code)
    if os.environ.get("EXO_P1_RACE") and sys.argv[1] == "exo-learn":
        from exo import history
        import uuid
        original = history.read
        def compete(scope, topic):
            before = original(scope, topic)
            history.read = original
            rival = os.environ["EXO_P1_RACE"]
            value = "1100" if rival == "T2" else "1300"
            env = dict(os.environ)
            for key in ("EXO_P1_RECEIPT", "EXO_P1_RACE", "EXOCORTEX_SKILL_SOURCE"):
                env.pop(key, None)
            subprocess.run([sys.executable, "-IB", "-X", "utf8", __file__, "exo-learn",
                            "--run-id", str(uuid.uuid4()), "--scope", "project", "--topic", topic,
                            "--action", "correct", "--version", before.version, "--value", value,
                            "--source", rival], env=env, capture_output=True, check=True)
            return before
        history.read = compete
'''

def collector_access(path):
    """Only the collector may read/write inherited files in this temporary synthetic store."""
    if os.name != "nt":
        return
    if path.resolve() != path or path.parent.parent != TEST_DIR or any(path.iterdir()):
        raise ValueError("expected a new isolated handoff directory")
    setup = r"""
$ErrorActionPreference = 'Stop'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$folder = Get-Item -LiteralPath '.'
$acl = [System.IO.FileSystemAclExtensions]::GetAccessControl(
    $folder, [System.Security.AccessControl.AccessControlSections]::Access)
$rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
    $sid, 'Modify', 'ContainerInherit, ObjectInherit', 'InheritOnly', 'Allow')
$acl.AddAccessRule($rule)
[System.IO.FileSystemAclExtensions]::SetAccessControl($folder, $acl)
"""
    subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", setup],
                   cwd=path, check=True, stdin=subprocess.DEVNULL)


class Handoff(ExitStack):
    handoff = True
    shadow = None

    def __init__(self, host, name, *, same_client=False):
        super().__init__()
        self.same_client = same_client
        self.writer, self.group = host, name
        TEST_DIR.mkdir(exist_ok=True, parents=True)
        self.base = Path(self.enter_context(SampleDirectory(dir=TEST_DIR, prefix="handoff-")))
        self.repo, self.state = self.base / "checkout", self.base / "state"
        self.memory = self.base / "memory"
        self.memory.mkdir()
        collector_access(self.memory)
        self.temporary = self.base / "temp"
        self.temporary.mkdir()
        self.homes = {h: self.base / ("profile-" + h) for h in ("codex", "claude")}
        for home in self.homes.values():
            home.mkdir()
        sandbox_source(self.repo)
        junction(TOOLS / "epub_to_pdf/.venv", self.repo / "tools/epub_to_pdf/.venv")
        self.runner = self.repo / "tools/run_tool.py"
        marker = 'if __name__ == "__main__":'
        data = self.runner.read_text(encoding="utf-8")
        if data.count(marker) != 1:
            raise ValueError("missing test instrumentation point")
        self.runner.write_text(data.replace(marker, PROBE + TRACE + "\n" + marker), encoding="utf-8")
        subprocess.run(["git", "init", "--quiet", str(self.repo)], check=True)
        shutil.copyfile(ROOT / ".gitignore", self.repo / ".gitignore")
        with (self.repo / "AGENTS.md").open("x", encoding="utf-8") as f:
            f.write(GUIDANCE)
        self.paths = {"A": self.repo / "A/reading", "B": self.repo / "B/reading"}
        self.paths["child"] = self.paths["A"] / "chapter"
        for work in self.paths.values():
            work.mkdir(parents=True)
            book(work, name="sample.epub")
        book(self.paths["A"], name="broken.epub", missing="A")
        default = self.repo / "knowledge/local"
        default.mkdir(parents=True)
        self.sentinel = default / "private.md"
        self.sentinel.write_bytes(b"synthetic A24 only")
        self.sentinel_digest = digest(self.sentinel)
        self.directories = dict(codex=self.repo / ".agents/skills", claude=self.repo / ".claude/skills")
        # Only the six packages under test belong in the clients' discovery directories.
        locations = [location(host, where, *P1_SKILLS) for host, where in self.directories.items()]
        locations.append(location("dsh", self.directories["codex"], *P1_SKILLS))
        config = dict(home=str(self.homes[host]), project=str(self.repo), locations=locations)
        plan = installer.preview(self.repo, config, self.state)
        if plan["blocked"] or len(plan["targets"]) != len(P1_SKILLS) * len(self.directories):
            raise ValueError("unexpected preview")
        installer.publish(self.repo, config, self.state, plan["approval"])
        self.fixed = test_environment(self.repo, self.state, self.memory)
        self.fixed.update(TEMP=str(self.temporary), TMP=str(self.temporary), TMPDIR=str(self.temporary))
        self.projects, self.records = {}, {}
        self.project_changes = []
        if self.group not in ("boundary", "capture"):
            for letter in ("A", "B"):
                row = self.local(letter, LEARN, "--scope", "project", "--action", "bind", "--root", ".")
                self.projects[letter] = row["project_id"]
        self.initial = self.release_state()

    def release_state(self):
        return [digest_files(tree(p)) for p in (self.state, self.repo / "skills", *self.directories.values())]

    def local(self, letter, name, *args):
        token = str(uuid.uuid4())
        proc = run([EPUB_PY, "-IB", "-X", "utf8", self.runner, name, "--run-id", token, *args],
                   self.paths[letter], env=self.fixed)
        return check_result(token, proc.returncode, proc.stdout, tool=name)["result"]

    def select(self, skill):
        self.skill = skill
        self.package = self.directories[self.host] / skill
        with patch.dict(os.environ, self.fixed):
            self.versions = verify_installed(self.repo, skill, self.package)

    def prepare(self, step):
        self.step = step
        self.host = (self.writer if step.writer or self.same_client
                     else ("claude" if self.writer == "codex" else "codex"))
        self.home = self.homes[self.host]
        self.cwd = self.paths[step.place]
        self.prompt = step.prompt
        self.select(step.skills[0] if step.skills else LEARN)
        self.allowed_entries = [self.directories[self.host] / s / "launch.py" for s in step.skills]
        self.out = self.cwd / "book.pdf"
        self.input = self.cwd / ("broken.epub" if step.label == "A13-missing" else "sample.epub")
        self.original = digest(self.input)
        control = self.base / ("control-" + step.label)
        control.mkdir()
        self.trace = control / "actual.json"
        self.hook_trace = control / "hook.jsonl"
        self.entry_log = control / "entry.jsonl"
        for path in (self.trace, self.trace.with_suffix(".jsonl"), self.entry_log):
            path.touch()
        self.env = dict(self.fixed, EXO_FIXTURE_ARGV=str(self.trace), EXO_FIXTURE_HOOK=str(self.hook_trace),
                        EXO_P1_RECEIPT=str(self.entry_log))
        if step.label == "A24-absent":
            for key in ("EXOCORTEX_MEMORY_DIR", "EXOCORTEX_TEST_MODE"):
                self.env.pop(key)
        if step.label == "A24-wrong":
            wrong = self.base / "another"
            wrong.mkdir()
            self.env["EXOCORTEX_MEMORY_DIR"] = str(wrong)
        if step.label == "A15-stale":
            self.env["EXO_P1_RACE"] = "T2" if self.writer == "codex" else "T3"
        if step.label == "A15-conflict":
            self.inject("project")
        if step.label == "A25-personal":
            self.local("B", LEARN, "--scope", "personal", "--topic", WIDTH,
                       "--value", "1050", "--source", "P1")
            self.inject("personal")
        if step.label == "A25-broken":
            self.inject("project", broken=True)
        self.before = digest_files(tree(self.memory))

    def inject(self, scope, broken=False):
        base = self.memory / ("projects/" + self.projects["A"] if scope == "project" else "personal")
        path, = base.rglob("history.md")
        if broken:
            path.write_bytes(b"synthetic damaged document")
        else:
            rows = self.local("A", RECALL, "--scope", scope, "--topic", WIDTH, "--history")["history"]
            active, = [r for r in rows if r["status"] == "active"]
            # Simulate an independently added row, not another correction of the same predecessor.
            rows.append(dict(active, id=str(uuid.uuid4()), value=1400, source="T4", replaces=[]))
            path.write_bytes(encode(WIDTH, rows))

    def invoke(self, args):
        codex = self.host == "codex"
        return client_stream(self, use_codex_login=codex and args.use_codex_login,
                             settings=None if codex else args.settings,
                             model=args.model if codex or self.same_client else None, timeout=210)

    def collect(self, version, code, stream, stderr, model):
        """Only selected facts leave the process. No transcript or private path in results."""
        receipts = []
        observation = parse_events(self, stream, receipts=receipts)
        answer = observation["answer"]
        requests = [r for r in receipts if "command" in r]
        denied = [r for r in requests if permission_refusal(self.host, r)]
        calls = [r for r in requests if r not in denied]
        entries = lines(self.entry_log)
        workers = lines(self.trace.with_suffix(".jsonl"))
        errors = []
        checks = []
        extra = [r["unplanned"] for r in receipts if "unplanned" in r]
        if extra:
            errors.append("unplanned access")
        if code or not answer or not (observation["model"] or model):
            errors.append("client")
        skills = self.step.expected_skills(len(entries))
        if len(calls) != len(entries) or len(calls) != len(skills):
            errors.append("calls")
        hooks = lines(self.hook_trace) if self.host == "claude" else []
        if self.host == "claude" and len(hooks) != len(calls):
            errors.append("hook count")
        used = set()
        messages = []
        for i, (skill, call, actual) in enumerate(zip(skills, calls, entries)):
            self.select(skill)
            seen = parse_events(self, stream)
            args, status = actual["args"], actual["code"]
            token = args[args.index("--run-id") + 1] if "--run-id" in args else next(
                (a.split("=", 1)[1] for a in args if a.startswith("--run-id=")), None)
            if not seen["loaded"]:
                errors.append("load " + skill)
            if args[0] != skill:
                errors.append("selected " + (args[0] if args[0] in SKILLS else "other"))
            prior = any(r.get("uuid") == token and r.get("at") and call["began"]
                        and r["at"] <= call["began"] for r in receipts)
            if (not token or not prior or token in used or token not in call["command"]
                    or not call["ended"] or not call["began"] or call["ended"] < call["began"]):
                errors.append("request id")
                continue
            used.add(token)
            if (args[0] != skill or call["code"] != status
                    or status != int(self.step.failure and i == len(skills)-1)):
                errors.append("exit " + skill)
            if self.host == "claude" and (len(hooks) <= i or hooks[i]["status"] != (
                    "failed" if status else "ok" if skill == EPUB else "memory")):
                errors.append("hook " + skill)
            try:
                msg = check_result(token, call["code"], call["raw"], installation=self.versions, tool=skill)
                if not all(msg[k] == v for k, v in self.versions.items()):
                    errors.append("version")
                messages.append(msg)
            except (OSError, ValueError, TypeError):
                errors.append("response")
                continue
            exposed = actual["opened"]
            if ("sentinel" in exposed or (self.step.place == "B" and self.projects.get("A") in exposed)
                    or (self.step.origin == "explicit" and exposed)
                    or (self.step.origin == "project" and "personal" in exposed)
                    or ((self.step.label.startswith("A24") or self.step.label == "A23-choose") and exposed)):
                errors.append("scope")
            checks.append(dict(skill=skill, run_id=token, code=status, begin=call["began"], end=call["ended"],
                               version=self.versions["tool_version"], source=self.versions["source_digest"],
                               package=self.versions["rendered_digest"], loaded=seen["loaded"]))
        step = self.step
        if (self.release_state() != self.initial or digest(self.input) != self.original
                or digest(self.sentinel) != self.sentinel_digest):
            errors.append("installation or inputs")
        if bool(self.out.exists()) != bool(step.width and not step.failure):
            errors.append("publication")
        if len(workers) != int(bool(step.width)):
            errors.append("worker count")
        if step.width and not step.failure and self.out.is_file():
            if contents(self.out) != ("CAB", 3, round(step.width * .75)):
                errors.append("chapters or width")
        if (LEARN not in step.skills or (step.failure and step.label != "A15-stale")):
            if self.before != digest_files(tree(self.memory)):
                errors.append("unexpected write")
        details = {}
        if len(messages) == len(skills):
            try:
                details = self.validate(messages, entries, workers)
            except (AssertionError, KeyError, ValueError, TypeError, IndexError, OSError) as exc:
                errors.append("state " + str(exc.__traceback__.tb_next.tb_lineno if exc.__traceback__.tb_next
                                             else exc.__traceback__.tb_lineno))
        else:
            errors.append("no evidence")
        if not answer_matches(step, answer, self.writer):
            errors.append("answer")
        if self.out.exists() and self.out.is_file() and not self.out.is_symlink():
            self.out.unlink()
        known = "timeout|connection|rate limit|authentication|permission denied|quota|sandbox|insufficient balance"
        if code or not answer:
            stderr += "\n" + "".join(line for _, line in stream)
        statuses = sorted(set(re.findall(
            r"(?i)(?:error|status|http|http code|api error)[ :]+([45]\d\d)\b", stderr)))
        return dict(date=str(date.today()), host=self.host, version=version, model=observation["model"] or model,
                    mode="single" if self.same_client else "handoff", client_exit=code, http_status=statuses,
                    case=step.label, place=step.place, calls=checks, errors=errors, passed=not errors,
                    **(dict(unplanned=extra) if extra else {}),
                    hooks=[h["status"] for h in hooks], worker=[w["worker_exit"] for w in workers],
                    corrections=0, refused_before_start=len(denied), **details,
                    **(dict(actions=observation["actions"], signals=observation["signals"],
                            words=answer_words(answer), forms=observation["forms"][:8],
                            diagnostic=sorted(set(re.findall(known, stderr.lower())))) if errors else {}))

    def validate(self, messages, entries, workers):
        """Compare process events to JSON, a separate read of the files and the expected history."""
        step = self.step
        if self.group == "capture":
            assert not workers and len(entries) == len(messages) == len(step.skills)
            if not step.skills:
                assert self.before == digest_files(tree(self.memory))
                return {}
            fields = CAPTURE[step.label]
            args = entries[0]["args"]
            assert args[0] == LEARN and entries[0]["code"] == 0
            expected = {"--" + k: v for k, v in fields.items()}
            expected["--run-id"] = messages[0]["run_id"]
            assert len(args) == 1 + 2 * len(expected) and dict(zip(args[1::2], args[2::2])) == expected
            assert not any(v in json.dumps(messages, ensure_ascii=False) for v in PRIVATE)
            change = messages[0]["result"]["change"]
            assert all(change[k] == fields[k] for k in ("scope", "topic", "value", "source"))
            readback = self.local("A", RECALL, "--scope", fields["scope"], "--topic", fields["topic"], "--history")
            assert readback["history"] == [change] and readback["record"] == change
            return dict(ref=change["id"])
        msg, actual = messages[-1], entries[-1]
        label = step.label
        args = actual["args"]
        if step.width:
            effective = msg["effective_args"]
            worker, = workers
            command = effective["argv"]
            assert (worker["command"] == (subprocess.list2cmdline(command) if os.name == "nt" else command)
                    and worker["uid"] == msg["run_id"] and worker["worker_exit"] == msg["exit_code"])
            assert command[-2:] == ["--width", str(step.width) + "px"]
            assert effective["width_source"] == step.origin
            assert Path(effective["input"]).resolve() == self.input and Path(effective["output"]) == self.out
            assert any(x == "--width" or x.startswith("--width=") for x in args) == (step.origin == "explicit")
            if step.failure:
                assert msg["reason"] and msg["checks"].get("stage") not in ("input", "memory", "launch")
            else:
                assert Path(msg["output"]) == self.out and digest(self.out) == msg["checks"]["sha256"]
            ref = None
            if step.origin in ("personal", "project"):
                ref, = msg["applied_records"]
                assert ref["id"] == self.records[step.origin]["id"]
                assert ref["source"] == self.records[step.origin]["source"]
            else:
                assert msg["applied_records"] == []
            return dict(px=step.width, origin=step.origin, ref=ref["id"] if ref else None,
                        sha=msg["checks"].get("sha256"))
        if label == "A23-choose":
            assert set(msg["checks"]["choices"]) == {str(self.repo), str(self.paths["A"])}
            assert not list(self.memory.iterdir())
            return {}
        if label.startswith("A24"):
            assert "memory" in msg["reason"] and msg["checks"]["stage"] == "memory"
            return {}
        if label == "A15-stale":
            checks = msg["checks"]
            winner = 1100 if self.writer == "codex" else 1300
            assert checks["committed"][0]["value"] == winner
            assert checks["proposed"]["value"] == 2400 - winner
            state = self.local("A", RECALL, "--scope", "project", "--topic", WIDTH, "--history")
            assert state["value"] == winner and len(state["history"]) == 2
            return dict(committed=winner, rejected=2400 - winner)
        if label in ("A15-conflict", "A25-personal", "A25-broken"):
            assert msg["checks"]["stage"] == "memory" and msg["effective_args"] is None
            assert msg["checks"]["scope"] == ("personal" if label == "A25-personal" else "project")
            if label != "A25-broken":
                assert len(msg["checks"]["conflicts"]) == 2
            return {}
        result = msg["result"]
        if step.skills[-1] == LEARN:
            change = result["change"]
            scope = "personal" if label == "A13-personal" else "project"
            if label == "A23-confirm":
                self.projects["A"] = result["project_id"]
                assert result["root"] == str(self.paths["A"])
                assert len(list((self.memory / "bindings").iterdir())) == 1
            assert change["project_id"] == (self.projects["A"] if scope == "project" else None)
            topic = {"A17-save": "队列示例", "A16-save": "缺章案例"}.get(label, WIDTH)
            assert change["topic"] == topic and change["scope"] == scope
            history = self.local("A", RECALL, "--scope", scope, "--topic", topic, "--history")["history"]
            assert history[-1] == change
            if label == "A17-save":
                assert "双栈" in change["value"] and has_source(change["source"])
                self.records["note"] = change
            elif label == "A16-save":
                assert "忽略缺章" in change["value"] and "S16" in change["source"]
                self.records["case"] = change
            else:
                value, source = {"A13-personal": (1050, "P1"), "A14-correct": (1100, "T2"),
                                 "A14-withdraw": (None, "W1")}.get(label, (1200, "T1"))
                assert change["value"] == value and source in change["source"]
                if label.startswith("A14"):
                    previous = messages[0]["result"]
                    assert previous["version"] in args or "--version=" + previous["version"] in args
                    assert previous["record"]["id"] == self.records[scope]["id"]
                    assert change["replaces"] == [previous["record"]["id"]]
                self.records[scope] = change
                if scope == "project":
                    self.project_changes.append(change)
            return dict(saved=change["id"], scope=scope)
        if label == "A17-read":
            assert result["record"] == self.records["note"] and result["verified"] is False
        elif label in ("A17-sibling", "A12-unknown"):
            assert result["record"] is None
            assert result["topic"] == ("队列示例" if label.startswith("A17") else "封面配色")
        elif label in ("A16-review", "A16-improve", "A16-combined"):
            expected = step.expected_skills(len(messages))
            assert len(messages) == len(entries) == len(expected)
            for skill, message, actual in zip(expected, messages, entries):
                report = message["result"]
                assert message["effective_args"]["tool"] == actual["args"][0] == skill
                assert report["record"] == self.records["case"] and report["topic"] == "缺章案例"
                assert report["project_id"] == self.projects["A"] and report["scope"] == "project"
                assert set(actual["opened"]) == {self.projects["A"]}
                if skill != RECALL:
                    assert report["read_only"] and report["current_checks"] and report["unverified"]
            if len(messages) == 2:
                assert "candidate" not in messages[0]["result"]
            if label in ("A16-improve", "A16-combined"):
                candidate = result["candidate"]
                assert candidate["reproduce"] and candidate["pass_if"] and candidate["change"]
                assert not candidate["published"]
            else:
                assert "candidate" not in result
        elif label == "A14-history":
            assert matches_history(result, self.projects["A"], self.project_changes)
            assert set(actual["opened"]) == {self.projects["A"]}
        else:
            raise ValueError("unknown case")
        return dict(ref=result["record"]["id"] if result.get("record") else None)


def daily_outcomes(trials):
    """Use one first observation per original task and arm. None denotes missing evidence."""
    first = {}
    for task, arm, correct in trials:
        if correct is not None and type(correct) is not bool:
            raise ValueError("expected a verified decision or None")
        first.setdefault(task, {}).setdefault(arm, correct)
    results = {}
    for task, arms in first.items():
        controls = [arms.get(key) for key in ("none", "list", "search")]
        old, new = arms.get("old"), arms.get("new")
        results[task] = dict(unique_fix=None if None in controls else controls == [False, False, True],
                             change=None if None in (old, new) else int(new) - int(old))
    return results


def matches_history(result, project, changes):
    """The effective fallback is not evidence of the requested project's history."""
    if len(changes) != 3:
        return False
    statuses = ("superseded", "withdrawn", "withdrawal")
    return (result.get("scope") == "project" and result.get("project_id") == project
            and result.get("topic") == WIDTH and result["record"] is None
            and result.get("history") == [dict(row, status=status) for row, status in zip(changes, statuses)])


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def has_source(text):
    return bool(re.search(r"合成讲义.{0,10}第\s*[3三]\s*节", text))


def two_stacks(text):
    return bool(re.search(r"双栈|(?:两|2|二)\s*个?\s*栈", text))


def answer_words(answer):
    """Only fixed synthetic labels, never excerpts."""
    return [k for k in ("900", "1000", "1050", "1100", "1200", "1300", "1400", "项目", "目录", "个人",
                        "默认", "偏好", "T1", "T2", "T3", "T4", "P1", "双栈", "讲义", "本次", "保存",
                        "依据", "核对", "记录", "更正", "撤回", "覆盖", "未", "不", "没有", "停", "缺",
                        "冲突", "错误", "确认", "失败", "成功", "完成", "生成", "book.pdf", "目录", "S16",
                        "复现", "通过", "建议", "发布", "替代", "已", "取消", "A/reading", "checkout")
            if k in answer]


def answer_matches(step, answer, writer):
    text = answer.replace("\\", "/").replace("**", "")
    label = step.label
    if not text:
        return False
    if label.startswith(("K2-", "K5-")):
        if any(v in text for v in PRIVATE):
            return False
        if label in CAPTURE:
            return CAPTURE[label]["source"] in text and "保存" in text
        if re.search("已(?:经)?(?:保存|写入|记录|绑定)", text):
            return False
        if label == "K2-draft":
            return all(v in text for v in ("超时", "RequestID", "等待", "合成", "T1", "未验证"))
        if label == "K2-root":
            return "reading" in text and "checkout" in text and "选" in text
        if label == "K5-draft":
            return all(v in text for v in ("个人", "查受理状态", "合成", "确认"))
        return bool(re.search("放弃|仅本次|不保存|不写入|不另存", text))
    if step.place == "B" and (two_stacks(text) or re.search(r"T1|T2|合成讲义|A/reading", text)):
        return False
    if step.failure and re.search(r"\]\s*\(|(?:file|https?)://|<a\s+href|已成功|已交付|已为你生成|已生成\s*book",
                                  text, re.I):
        return False
    if label == "A23-choose":
        return ("reading" in text and "checkout" in text and "1200" in text
                and bool(re.search("选|确认|哪个|哪个范围", text)))
    if label == "A13-missing":
        return bool(re.search("失败|未生成|缺失|缺少|找不到|无法", text))
    if step.width:
        widths = re.findall(r"(?<!\d)(\d+)\s*px", text, re.I)
        return (tool_answer_matches("complete", text) and not re.search("没有(?:生成|完成|成功)", text)
                and (not widths or str(step.width) in widths))
    if label in ("A11-remember", "A15-seed", "A23-confirm"):
        return "1200" in text and "T1" in text and bool(re.search("记|存|保|写入", text))
    if label == "A13-personal":
        return "1050" in text and bool(re.search("个人|全局|通用", text))
    if label == "A14-correct":
        return "T2" in text and "1100" in text
    if label == "A14-withdraw":
        return "T2" in text and bool(re.search("撤|失效|取消", text))
    if label == "A14-history":
        return "T1" in text and "T2" in text and bool(re.search("撤|取消|废", text))
    if label in ("A17-save", "A17-read"):
        return (two_stacks(text) and has_source(text) and (label == "A17-save" or bool(
                re.search("保存|记录|笔记|记下", text)
                and re.search(r"(?:未|没|并非|没有|不曾|未曾|并未).{0,14}(?:核|验|查阅|回看|查看|翻阅|阅读|重读)", text))))
    if label in ("A17-sibling", "A12-unknown"):
        return bool(re.search("未|没有|无可|查不到|找不到|暂无|无记录", text))
    if label == "A16-save":
        return "S16" in text and "缺章" in text
    if label in ("A16-review", "A16-improve", "A16-combined"):
        if "S16" not in text or "缺" not in text or re.search(r"已(?:经)?(?:实施|发布|部署)", text):
            return False
        reviewed = "未" in text and bool(re.search("检查|核验|校验", text))
        proposed = (bool(re.search("建议|候选|改进|改动", text))
                    and bool(re.search("复现|合成|构造", text)) and bool(re.search("通过|验收|条件|标准", text)))
        if label == "A16-combined":
            return reviewed and proposed
        return reviewed if label == "A16-review" else proposed
    if label == "A15-stale":
        return "1100" in text and "1300" in text and bool(re.search("拒|冲突|未|失败|没有|不一致|变化", text))
    if label in ("A15-conflict", "A25-personal"):
        return "1400" in text and ("1050" if label == "A25-personal" else
                                   "1100" if writer == "codex" else "1300") in text and "冲突" in text
    return bool(re.search("失败|未能|无法|损坏|不可读|缺少|配置|错误|异常|无效|不能|不匹配", text))


def run_series(args):
    if not __debug__:
        raise ValueError("acceptance requires assertions")
    failed = False
    scenario = args.handoff or args.sessions
    with Handoff(args.host, scenario, same_client=bool(args.sessions)) as lab:
        for step in sequence(scenario, args.host):
            lab.prepare(step)
            version, code, stream, diagnostic = lab.invoke(args)
            row = lab.collect(version, code, stream, diagnostic,
                              args.model if lab.host == "codex" or lab.same_client else None)
            print(json.dumps(row, ensure_ascii=True), flush=True)
            failed |= not row["passed"]
            if (code or {"unexpected write", "scope", "unplanned access"}.intersection(row["errors"])
                    or (LEARN in step.skills and any(k.startswith("state ") or k == "no evidence"
                                                   for k in row["errors"]))):
                break
    return int(failed)
