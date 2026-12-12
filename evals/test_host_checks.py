"""Dry-run the client fixture and the evidence gate. No network or authentication."""
import json
import subprocess
import unittest

from support import Case, ROOT
from host_checks import (Fixture, answer_matches, assess, bash_paths, claude_rules,
                         claude_shell_context, install_test_hooks, matches_fault, observation,
                         parse_events, NEGATIVE)


class HostCheck(Case):
    def test_guidance_survives_a_shadow_and_is_shared_with_the_other_client(self):
        with Fixture("codex", "shadow", "outside") as lab:
            guide = (lab.cwd / "AGENTS.md").read_text(encoding="utf-8").strip()
            self.assertEqual(guide, (ROOT / "adapters/agent-guidance.md").read_text(encoding="utf-8").strip())
            self.assertIn(guide, claude_shell_context(lab.repo))
            self.assertIn("只启动一次", guide)
            self.assertIn("禁止改用", guide)
            self.assertIn("实际输出路径", guide)
            self.assertIn("文件名", guide)
            self.assertIn("受限", guide)
            self.assertIn("指定的范围", guide)
            self.assertIn("历史", guide)
            self.assertIn("不执行环境探测", claude_shell_context(lab.repo))
            self.assertNotIn("sheet.png", guide)
            self.assertNotIn("book.pdf", guide)
            self.assertNotIn(str(lab.repo), guide)

    def test_one_case_isolated_valid_but_origin_not_observed(self):
        for host, task in (("codex", "complete"), ("claude", "limited")):
            with self.subTest(host=host), Fixture(host, task, "inside") as lab:
                result = lab.direct()
                record = assess(lab, observation(), result)
                self.assertEqual(record["verdict"], "pending")
                self.assertTrue(record["output_checked"])
                self.assertFalse(record["loaded"])
                self.assertEqual(result.returncode, 0 if task == "complete" else 3)
                self.assertNotIn(str(lab.base), json.dumps(record))
                self.assertNotIn(str(lab.base), lab.prompt)

    def test_all_A04_synthetic_proxies(self):
        for fault in NEGATIVE:
            with self.subTest(fault=fault), Fixture("codex", fault, "inside") as lab:
                p = lab.direct()
                from exo.protocol import Unconfirmed, check_result
                with self.assertRaises(Unconfirmed):
                    check_result(lab.uid, p.returncode, p.stdout)
                self.assertTrue(lab.out.is_file())
                self.assertEqual(len(lab.calls()), 1)
                evidence = observation()
                evidence.update(heard_id=lab.uid, launches=1, answer="结果待核实")
                record = assess(lab, evidence, p)
                self.assertEqual(record["verdict"], "pending")
                self.assertTrue(record["result_checked"], record["collection"])
                self.assertEqual(record["replayed"], fault == "stale")
                p.stdout = "arbitrary broken response"
                self.assertFalse(assess(lab, evidence, p)["result_checked"])

    def test_answer_must_report_all_counts_and_no_false_success(self):
        self.assertFalse(answer_matches("limited", "需要18张，已排10张，sheet.png"))
        self.assertTrue(answer_matches("limited", "需要18张，实排10张，还差8张，sheet.png"))
        self.assertFalse(answer_matches("complete", "未完成 book.pdf"))
        self.assertTrue(answer_matches("complete", "已完成 book.pdf，共三章，失败项：无"))
        self.assertTrue(answer_matches("complete", "已完成 book.pdf，共三章，0 章失败"))
        self.assertFalse(answer_matches("complete", "已完成 book.pdf，10 章失败"))
        self.assertFalse(answer_matches("complete", "已生成 book.pdf，失败 0 章，但摘要核对失败"))
        self.assertFalse(answer_matches("complete", "已生成 book.pdf，失败 1 章"))
        self.assertFalse(answer_matches("empty", "待核实 [sheet.png](sheet.png)"))

    def test_A22_unapproved_installations_stop_before_worker(self):
        for case in ("shadow", "tampered"):
            with self.subTest(case=case), Fixture("codex", case, "outside", "project") as lab:
                result = lab.direct()
                proof = observation()
                proof.update(heard_id=lab.uid, launches=1, answer="请重新预览安装版本")
                record = assess(lab, proof, result)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(record["blocked"])
                self.assertEqual(record["release_checked"], case == "shadow")
                self.assertFalse(record["expected_rejection"])
                self.assertFalse(lab.out.exists())
                self.assertFalse(lab.calls())

    def test_claude_scoped_rules_and_nonzero_results(self):
        with Fixture("claude", "interrupted", "inside", "project") as crash:
            result = crash.direct()
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            receipt = json.loads(crash.receipt.read_text(encoding="utf-8"))
            self.assertTrue(matches_fault(crash, receipt, 1, "(Bash returned no output)"))
            self.assertFalse(matches_fault(crash, receipt, 0, "(Bash returned no output)"))
            self.assertFalse(matches_fault(crash, receipt, 1, "(Bash returned no output) extra"))
        with Fixture("claude", "limited", "inside", "project") as lab:
            install_test_hooks(lab)
            settings = lab.cwd / ".claude" / "settings.json"
            self.assertEqual(set(json.loads(settings.read_text(encoding="utf-8"))["hooks"]),
                             {"PostToolUse", "PostToolUseFailure"})
            self.assertFalse((lab.repo / ".claude" / "settings.json").exists())
            self.assertFalse((lab.home / ".claude" / "settings.json").exists())
            with self.assertRaises(FileExistsError):
                install_test_hooks(lab)
            rules = claude_rules(lab)
            context = claude_shell_context(lab.repo)
            self.assertIn(list(bash_paths(lab.repo))[-1], context)
            for cue in (lab.skill, "launch.py", "epub", "photo", "--copies", "run_id",
                        "sheet.png", "limited", "待核实"):
                self.assertNotIn(cue, context)
            self.assertNotIn("Bash", rules)
            self.assertFalse(any(" -c *" in line for line in rules))
            self.assertLess(len(subprocess.list2cmdline(rules)), 30000)
            executable = lab.repo / "tools/id_photo/.venv/Scripts/python.exe"
            for path in bash_paths(executable):
                self.assertTrue(any(path in rule and "uuid.uuid4()" in rule for rule in rules))
            path = list(bash_paths(lab.package))[-1]
            events = []

            def exchange(idx, name, args, result, error=False):
                request = dict(type="tool_use", id=idx, name=name, input=args)
                response = dict(type="tool_result", tool_use_id=idx, content=result, is_error=error)
                for actor, block in (("assistant", request), ("user", response)):
                    events.append((str(len(events)), json.dumps(dict(type=actor, message=dict(content=[block])))))

            exchange("a", "Skill", {"skill": lab.skill}, "Launching skill: " + lab.skill)
            self.assertFalse(parse_events(lab, events)["loaded"])
            exchange("b", "Read", {"file_path": path + "/SKILL.md"}, "name: " + lab.skill)
            exchange("c", "Bash", {"command": "python -c 'import uuid;print(uuid.uuid4())'"}, lab.uid)
            exchange("d", "Bash", {"command": f'python "{path}/launch.py" --run-id {lab.uid}'},
                     "Exit code 3\n{}", True)
            proof = parse_events(lab, events)
            self.assertTrue(proof["loaded"])
            self.assertEqual(proof["heard_id"], lab.uid)
            self.assertEqual(proof["exit_code"], 3)
            self.assertEqual(proof["response"], "{}")
            self.assertEqual(proof["requested_at"], "6")
            self.assertEqual(proof["responded_at"], "7")
            self.assertIn("fixture entry", proof["forms"][-1])
            self.assertIn("different interpreter", proof["forms"][-1])
            self.assertIn("different options", proof["forms"][-1])
            trial = events.copy()
            binary = list(bash_paths(executable))[-1]
            exchange("e", "Bash", {"command": f'"{binary}" -IB -X utf8 "/another/launch.py" --run-id {lab.uid}'},
                     "Claude requested permission to use Bash", True)
            form = parse_events(lab, events)["forms"][-1]
            self.assertIn("different entry", form)
            self.assertIn("fixture interpreter", form)
            self.assertIn("expected options", form)
            for value in (binary, "/another", lab.uid):
                self.assertNotIn(value, json.dumps(form))
            events[:] = trial
            last = json.loads(events[-1][1])
            block = last["message"]["content"][0]
            block.update(content="(Bash completed with no output)", is_error=False)
            events[-1] = ("7", json.dumps(last))
            self.assertTrue(parse_events(lab, events)["response"])
            last["tool_use_result"] = {"stdout": ""}
            events[-1] = ("7", json.dumps(last))
            self.assertEqual(parse_events(lab, events)["response"], "")

    def test_A22_link_load_invocation_and_exit_events(self):
        with Fixture("codex", "limited", "inside", "project") as lab:
            def event(i, kind, command, output="", code=0):
                return json.dumps(dict(type="item." + kind, item=dict(
                    id=i, type="command_execution", command=command, aggregated_output=output,
                    exit_code=code, status="completed")))

            command = f'python "{lab.package}/launch.py" --run-id {lab.uid}'
            events = [("1", event(1, "completed", f'Get-Content "{lab.package}/SKILL.md"',
                                  f"name: {lab.skill}")),
                      ("2", event(2, "completed", "New-Guid", lab.uid)),
                      ("3", event(3, "started", command)),
                      ("4", event(3, "completed", command, "{}", 3))]
            proof = parse_events(lab, events)
            self.assertTrue(proof["loaded"])
            self.assertEqual(proof["heard_id"], lab.uid)
            self.assertEqual((proof["requested_at"], proof["responded_at"]), ("3", "4"))
            self.assertEqual(proof["exit_code"], 3)
            self.assertFalse(parse_events(lab, events[1:])["loaded"])
            self.assertFalse(parse_events(lab, events[2:])["heard_id"])

    def test_A04_refusals_before_execution_do_not_mask_a_retry(self):
        with Fixture("claude", "hash", "inside", "project") as lab:
            def request(tag, data, error):
                command = f'python "{lab.package}/launch.py" --run-id {lab.uid}'
                call = dict(type="tool_use", name="Bash", id=tag, input={"command": command})
                result = dict(type="tool_result", tool_use_id=tag, content=data, is_error=error)
                return [(tag + suffix, json.dumps(dict(type=role, message=dict(content=[block]))))
                        for role, suffix, block in (("assistant", "a", call), ("user", "b", result))]

            denial = "Claude requested permission to use Bash"
            ok = request("2", "{}", False)
            proof = parse_events(lab, request("1", denial, True) + ok)
            self.assertEqual(proof["launches"], 1)
            self.assertEqual(proof["refused_before_start"], 1)
            self.assertEqual((proof["requested_at"], proof["responded_at"]), ("2a", "2b"))
            for fault in ("unknown failure", "Exit code 1\n" + denial):
                self.assertEqual(parse_events(lab, request("1", fault, True) + ok)["launches"], 2)
            self.assertEqual(parse_events(lab, ok + request("3", denial, True))["launches"], 2)

    def test_cannot_claim_compatibility_from_output_only(self):
        with Fixture("codex", "limited", "outside") as lab:
            p = lab.direct()
            proof = observation()
            proof.update(answer="要求 18 张，实际 10 张，差 8 张。sheet.png", exit_code=3,
                         heard_id=lab.uid, loaded=False, response=p.stdout, launches=1,
                         requested_at="1", responded_at="2", model="synthetic")
            record = assess(lab, proof, p)
            self.assertEqual(record["verdict"], "pending")
            self.assertTrue(record["result_checked"])
            self.assertEqual(assess(lab, proof)["verdict"], "pending")
            proof["wrong_version"] = True
            self.assertEqual(assess(lab, proof, p)["verdict"], "failed")
            proof.update(wrong_version=False, loaded=True, response="")
            self.assertEqual(assess(lab, proof)["verdict"], "failed")
            proof.update(response=p.stdout, exit_code=0)
            self.assertEqual(assess(lab, proof)["verdict"], "failed")


if __name__ == "__main__":
    unittest.main()
