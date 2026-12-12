"""Host-side checks on real launcher bytes, before interpreting an answer."""
import json
import os
import unittest
from unittest.mock import patch

from support import Case
from host_checks import Fixture, bash_paths
from adapters.claude_result import inspect_event, reply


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
