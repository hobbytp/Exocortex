"""Host-side checks on real launcher bytes, before interpreting an answer."""
import hashlib
import json
import os
import unittest
import uuid
from unittest.mock import patch

from memory_lab import MemoryLab, NOTE
from support import Case, EPUB_PY, run
from test_publish import installer, location
from host_checks import Fixture, bash_paths
from adapters.claude_result import inspect_event, reply


class MemoryHook(MemoryLab):
    def test_K7_literal_digest_and_single_launcher_only(self):
        self.install_memory("exo-learn")
        raw = ("合成笔记\n" * 800).encode()
        sha = hashlib.sha256(raw).hexdigest()
        script = self.directory / "exo-learn/launch.py"
        flags = ["--run-id", self.uid, "--scope", "personal", "--topic", NOTE, "--source", "T1",
                 "--value-stdin", "--value-sha256", sha]
        proc = run([EPUB_PY, "-IB", script, *flags], self.a, env=self.env, input_bytes=raw)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cmd = f'python -IB "{script.as_posix()}" ' + " ".join(flags)

        def inspect(command, stdout=proc.stdout):
            return inspect_event(dict(tool_name="Bash", tool_input=dict(command=command),
                                      hook_event_name="PostToolUse", cwd=str(self.a),
                                      tool_response=dict(stdout=stdout, exitCode=0)), self.checkout)

        with patch.dict(os.environ, self.env), patch("sys.stdin") as stream:
            self.assertEqual(inspect(cmd), "memory")
            for unsafe in ["echo hidden | " + cmd, "echo " + cmd, "true ; " + cmd,
                           cmd.replace(sha, "0" * 64), cmd.replace(sha, "$UNRESOLVED")]:
                self.assertEqual(inspect(unsafe), "unconfirmed")
            self.assertEqual(inspect(cmd, proc.stdout[:40]), "unconfirmed")
            stream.buffer.read.assert_not_called()

    def install_memory(self, *names):
        home = self.folder / "profile"
        self.directory = home / ".claude/skills"
        config = dict(home=str(home), project=str(self.repo), memory_dir=str(self.memory),
                      locations=[location("claude", self.directory, *names)])
        plan = installer.preview(self.checkout, config, self.state)
        installer.publish(self.checkout, config, self.state, plan["approval"])

    def check_receipt(self, skill, flags, corruptions):
        uid = str(uuid.uuid4())
        script = self.directory / skill / "launch.py"
        proc = run([EPUB_PY, "-IB", script, "--run-id", uid, *flags.split()], self.a, env=self.env)
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        cmd = f'python -IB "{script.as_posix()}" --run-id {uid} {flags}'
        event = dict(tool_name="Bash", tool_input=dict(command=cmd), hook_event_name="PostToolUse",
                     tool_response=dict(stdout=proc.stdout, exitCode=0), cwd=str(self.a))
        with patch.dict(os.environ, self.env):
            self.assertEqual(inspect_event(event, self.checkout), "memory")
            for damage in corruptions:
                msg = json.loads(proc.stdout)
                damage(msg["result"])
                fake = dict(event, tool_response=dict(stdout=json.dumps(msg), exitCode=0))
                self.assertEqual(inspect_event(fake, self.checkout), "unconfirmed")

    def test_F1_F2_feedback_matches_request_and_removes_reference(self):
        self.install_memory("exo-learn")
        project = self.bind(self.a)["project_id"]
        note = self.learn(self.a, NOTE, "测试")
        event = str(uuid.uuid4())
        base = f"--scope project --project-id {project} --event-id {event}"
        flags = (f"{base} --action feedback --kind study --outcome helped --topic {NOTE} "
                 f"--record-id {note['record']['id']} --version {note['version']}")
        self.check_receipt("exo-learn", flags, [
            lambda r: r.update(event_id=str(uuid.uuid4())), lambda r: r.update(outcome="neutral"),
            lambda r: r.update(version="0" * 64), lambda r: r.update(scope="personal"),
            lambda r: r.update(kind="work"), lambda r: r.update(topic_key="private")])
        self.check_receipt("exo-learn", base + " --action withdraw-feedback", [
            lambda r: r.update(record_id=note["record"]["id"]), lambda r: r.update(state="active"),
            lambda r: r.update(date="2026-01-01")])

    def test_F4_unlinked_feedback_cannot_claim_match_or_publish(self):
        self.install_memory("exo-improve")
        project = self.bind(self.a)["project_id"]
        event = str(uuid.uuid4())
        flags = f"--scope project --project-id {project} --event-id {event}"
        self.query(self.a, "exo-learn", *flags.split(), "--action", "feedback", "--kind", "work", "--outcome", "miss")
        self.check_receipt("exo-improve", flags, [
            lambda r: r.update(match="current"), lambda r: r.update(published=True),
            lambda r: r.update(candidate={}), lambda r: r.update(topic="secret")])

    def test_F3_read_only_window_and_scoped_detail(self):
        self.install_memory("exo-review")
        project = self.bind(self.a)["project_id"]
        event = str(uuid.uuid4())
        self.learn(self.a, NOTE, "私有正文")
        self.query(self.a, "exo-learn", "--scope", "project", "--project-id", project, "--event-id", event,
                   "--action", "feedback", "--kind", "study", "--outcome", "miss")
        self.bind(self.b)
        log = self.instrument()
        before = self.snapshot()
        flags = "--scope project --feedback"
        self.check_receipt("exo-review", flags, [
            lambda r: r.update(total=True), lambda r: r.update(total=0), lambda r: r.update(read_only=False),
            lambda r: r["items"][0].update(event_id=str(uuid.uuid4())), lambda r: r["counts"]["study"].update(miss=0)])
        self.check_receipt("exo-review", f"{flags} --project-id {project} --event-id {event}", [
            lambda r: r.update(state="missing"), lambda r: r.update(irrelevant=True), lambda r: r.update(kind="work")])
        for extra in (["--topic", NOTE], ["--page", "2"], ["--event-id", event],
                      ["--project-id", project, "--event-id", event, "--page", "1"]):
            self.query(self.a, "exo-review", *flags.split(), *extra, code=1)
        self.query(self.a, "exo-review", "--feedback", code=1)
        self.query(self.b, "exo-review", *flags.split(), "--project-id", project, code=1)
        self.assertEqual(self.query(self.b, "exo-review", *flags.split())["total"], 0)
        self.assertEqual(self.opened(log), [])
        self.assertEqual(before, self.snapshot())

    def test_F1_reject_incomplete_or_mixed_feedback(self):
        project = self.bind(self.a)["project_id"]
        event = str(uuid.uuid4())
        base = ["--scope", "project", "--project-id", project, "--event-id", event]
        miss = [*base, "--action", "feedback", "--kind", "work", "--outcome", "miss"]
        before = self.snapshot()
        for args in ([*miss, "--event-id", event], [*miss, "--value", "ignored"],
                     [*miss, "--topic", NOTE], [*miss, "--version", "0" * 64],
                     [*base, "--action", "withdraw-feedback", "--kind", "study"],
                     [*base, "--topic", NOTE, "--value", "x", "--source", "y"],
                     [*miss[:-1], "helped"], [*miss[:2], *miss[4:]], ["--scope", "personal", *miss[2:]]):
            self.query(self.a, "exo-learn", *args, code=1)
        self.assertEqual(self.snapshot(), before)
        self.query(self.b, "exo-learn", *miss, code=1)
        self.assertEqual(self.query(self.a, "exo-learn", *miss)["state"], "active")

    def test_D2_reject_substituted_selection_or_extra_payload(self):
        self.install_memory("exo-recall")
        project = self.bind(self.a)["project_id"]
        record = self.learn(self.a, NOTE, "test")["record"]["id"]
        flags = f"--scope project --topic {NOTE} --project-id {project} --record-id {record}"
        self.check_receipt("exo-recall", flags, [
            lambda r: r["record"].update(id=str(uuid.uuid4())), lambda r: r.update(version="wrong"),
            lambda r: r.update(history=[]), lambda r: r.update(secret="raw"),
            lambda r: r["record"].update(extra=True), lambda r: r.update(record=None, value=None),
            lambda r: r["record"].update(source="替换的出处"), lambda r: r.update(version="0" * 64)])

    def test_D3_save_receipt_must_match_the_persisted_note(self):
        self.install_memory("exo-learn")
        project = self.bind(self.a)["project_id"]
        flags = f"--scope project --project-id {project} --topic {NOTE} --value 已确认 --source 讲义"
        self.check_receipt("exo-learn", flags, [
            lambda r: r.update(version="0" * 64),
            lambda r: r["change"].update(time="2020-01-01T00:00:00+00:00")])

    def test_K3_K4_disallow_swapped_scope_action_keyword_or_page(self):
        home = self.folder / "profile"
        directory = home / ".claude/skills"
        config = dict(home=str(home), project=str(self.repo), memory_dir=str(self.memory),
                      locations=[location("claude", directory, "exo-recall")])
        plan = installer.preview(self.checkout, config, self.state)
        installer.publish(self.checkout, config, self.state, plan["approval"])
        self.bind(self.a)
        self.learn(self.a, NOTE, "仅供参考")
        uid = str(uuid.uuid4())
        script = directory / "exo-recall/launch.py"
        flags = "--scope project --search 参考 --page 1"
        proc = run([EPUB_PY, "-IB", script, "--run-id", uid, *flags.split()], self.a, env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        cmd = f'python -IB "{script.as_posix()}" --run-id {uid} {flags}'
        event = dict(tool_name="Bash", tool_input=dict(command=cmd), hook_event_name="PostToolUse",
                     tool_response=dict(stdout=proc.stdout, exitCode=0), cwd=str(self.a))
        with patch.dict(os.environ, self.env):
            self.assertEqual(inspect_event(event, self.checkout), "memory")
            for field, other in (("project", "personal"), ("参考", "不同"), ("page 1", "page 2"),
                                 ("--search 参考", "--list-topics"), (uid, str(uuid.uuid4()))):
                changed = dict(event, tool_input=dict(command=cmd.replace(field, other)))
                self.assertEqual(inspect_event(changed, self.checkout), "unconfirmed")
            bad = json.loads(proc.stdout)
            bad["result"]["project_id"] = str(uuid.uuid4())
            self.assertEqual(inspect_event(dict(event, tool_response=dict(stdout=json.dumps(bad))),
                                           self.checkout), "unconfirmed")


class ClaudeResult(Case):
    def event(self, lab, result):
        script = list(bash_paths(lab.package / "launch.py"))[-1]
        cmd = (f'python -IB -X utf8 "{script}" {lab.input.name} --run-id {lab.uid} '
               f'-o {lab.out.name} {" ".join(lab.options)}')
        data = dict(tool_name="Bash", tool_input=dict(command=cmd), hook_event_name="PostToolUse")
        if result.returncode:
            data.update(hook_event_name="PostToolUseFailure",
                        error=f"Exit code {result.returncode}\n{result.stdout}")
        else:
            data.update(tool_response=dict(stdout=result.stdout, stderr="", interrupted=False))
        return data

    def test_replay_of_valid_artifact_is_blocked_for_new_command(self):
        with Fixture("claude", "stale", "inside", "project") as lab:
            old = lab.direct()
            event = self.event(lab, old)
            self.assertTrue(lab.artifact_ok())
            self.assertNotEqual(json.loads(old.stdout)["run_id"], lab.uid)
            with patch.dict(os.environ, lab.env):
                self.assertEqual(inspect_event(event, lab.repo), "unconfirmed")
            result = reply(event["hook_event_name"], "unconfirmed")
            self.assertEqual(result["decision"], "block")
            self.assertIn("待核实", result["reason"])
            self.assertNotIn(str(lab.base), result["reason"])
            self.assertEqual(len(lab.calls()), 1)

    def test_success_empty_and_actual_nonzero_exit(self):
        for case, state in (("limited", "limited"), ("missing", "failed"), ("empty", "unconfirmed"),
                            ("ok3", "unconfirmed"), ("interrupted", "unconfirmed")):
            with self.subTest(case=case), Fixture("claude", case, "inside", "project") as lab:
                event = self.event(lab, lab.direct())
                with patch.dict(os.environ, lab.env):
                    self.assertEqual(inspect_event(event, lab.repo), state)
                response = reply(event["hook_event_name"], state)
                self.assertNotIn("updatedToolOutput", json.dumps(response))
                self.assertEqual(len(lab.calls()), 1)

    def test_does_not_intercept_other_tools(self):
        for item in ({"tool_name": "Read"}, {"tool_name": "Bash", "tool_input": {"command": "pwd"}},
                     {"tool_name": "Bash", "tool_input": {"command": "cat project/launch.py"}}):
            self.assertIsNone(inspect_event(item, self.folder))
        self.assertEqual(reply("PostToolUse", None), {})

    def test_success_then_changed_release(self):
        with Fixture("claude", "complete", "inside", "project") as lab:
            event = self.event(lab, lab.direct())
            with patch.dict(os.environ, lab.env):
                self.assertEqual(inspect_event(event, lab.repo), "ok")
                with (lab.package / "SKILL.md").open("ab") as f:
                    f.write(b"\n<!-- changed -->\n")
                self.assertEqual(inspect_event(event, lab.repo), "unconfirmed")
            self.assertEqual(len(lab.calls()), 1)


if __name__ == "__main__":
    unittest.main()
