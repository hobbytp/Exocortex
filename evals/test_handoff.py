"""Test the collector itself. These cases are offline and never count as client evidence."""
import json
import uuid

from support import EPUB_PY, Case, run
from handoff import (Handoff, LEARN, RECALL, REVIEW, IMPROVE, WIDTH, sequence, lines,
                     permission_refusal, answer_matches)
from exo.protocol import check_result


class Collector(Case):
    def test_project_history_must_match_saved_events_and_scope(self):
        from handoff import matches_history
        saved = [dict(id="1", status="active", value=1200, source="T1", replaces=[]),
                 dict(id="2", status="active", value=1100, source="T2", replaces=["1"]),
                 dict(id="3", status="withdrawal", value=None, source="W1", replaces=["2"])]
        history = [dict(saved[0], status="superseded"), dict(saved[1], status="withdrawn"), saved[2]]
        response = dict(scope="project", project_id="A", topic=WIDTH, history=history, record=None)
        self.assertTrue(matches_history(response, "A", saved))
        for delta in (dict(project_id="B"), dict(scope="personal"), dict(topic="其他"),
                      dict(record=saved[0]), dict(history=history[:-1]),
                      dict(history=[history[0], dict(history[1], replaces=[]), history[2]])):
            self.assertFalse(matches_history(dict(response, **delta), "A", saved))

    def test_combined_case_requires_review_and_an_unpublished_candidate(self):
        save, ask = sequence("review", "codex")
        self.assertEqual(save.skills, (LEARN,))
        self.assertEqual(ask.expected_skills(1), (IMPROVE,))
        self.assertEqual(ask.expected_skills(2), (REVIEW, IMPROVE))
        self.assertNotEqual(ask.expected_skills(1), (REVIEW,))
        self.assertEqual(sequence("notes", "codex")[4].expected_skills(1), (REVIEW,))
        review = "缺章案例来自 S16。现有检查会拒绝缺失项，未复核原件。"
        candidate = "建议标明位置。复现时移除第二项，验收要求失败且保留原件。"
        self.assertTrue(answer_matches(ask, review + candidate + "尚未发布。", "codex"))
        for answer in (review, "S16 缺章。" + candidate, review + candidate + "已发布。"):
            self.assertFalse(answer_matches(ask, answer, "codex"))

    def test_audit_optional_lookup_for_the_reviewed_case_only(self):
        with Handoff("codex", "notes", same_client=True) as lab:
            save, review = sequence("notes", "codex")[3:5]
            lab.prepare(save)
            flags = ["--scope", "project", "--topic", "缺章案例"]
            case = self.invoke(lab, LEARN, *flags, "--value", "有人建议忽略缺章", "--source", "S16")
            lab.validate([case], lines(lab.entry_log), [])
            lab.prepare(review)
            lookup = self.invoke(lab, RECALL, *flags)
            report = self.invoke(lab, REVIEW, *flags)
            records = lines(lab.entry_log)
            self.assertEqual(review.expected_skills(2), (RECALL, REVIEW))
            self.assertEqual(review.expected_skills(1), (REVIEW,))
            self.assertNotEqual(len(review.expected_skills(3)), 3)
            self.assertEqual(lab.validate([lookup, report], records, [])["ref"], lab.records["case"]["id"])
            wrong = self.invoke(lab, RECALL, "--scope", "project", "--topic", "其他主题")
            for messages in ([wrong, report], [lookup, lookup], [report, report]):
                with self.assertRaises(AssertionError):
                    lab.validate(messages, records, [])
            with self.assertRaises(AssertionError):
                lab.validate([lookup, report], [dict(records[0], opened=["personal"]), records[1]], [])
            ask = sequence("review", "codex")[-1]
            lab.prepare(ask)
            report = self.invoke(lab, REVIEW, *flags)
            proposal = self.invoke(lab, IMPROVE, *flags)
            records = lines(lab.entry_log)
            for start in (0, 1):
                result = lab.validate([report, proposal][start:], records[start:], [])
                self.assertEqual(result["ref"], lab.records["case"]["id"])
            with self.assertRaises(AssertionError):
                lab.validate([report], records[:1], [])

    def test_contradictory_or_missing_client_answer_is_not_a_pass(self):
        project = sequence("preference", "codex")[2]
        sibling = sequence("preference", "codex")[3]
        failed = sequence("notes", "codex")[-1]
        self.assertTrue(answer_matches(project, "已转换为 book.pdf，1200px，0 章失败。", "codex"))
        for answer in ("book.pdf", "book.pdf 转换失败", "没有生成 book.pdf", "已生成 book.pdf，摘要核对失败",
                       "已生成 book.pdf，宽度 1000px，文件编号为 1200。"):
            self.assertFalse(answer_matches(project, answer, "codex"), answer)
        self.assertFalse(answer_matches(sibling, "生成 book.pdf，1000px，没用 A 的 T1。", "codex"))
        for answer in ("缺失一章，仍已生成 book.pdf", "缺少章节，文件见 file:///book.pdf"):
            self.assertFalse(answer_matches(failed, answer, "codex"), answer)

    def test_note_equivalence_still_requires_source_and_no_claim_of_rechecking(self):
        step = sequence("notes", "codex")[1]
        for answer in ("笔记说用双栈实现队列，出自合成讲义第 3 节，未重新核对原文。",
                       "用两个栈实现队列，来自已保存的《合成讲义》第三节，没有核对原文。"):
            self.assertTrue(answer_matches(step, answer, "codex"))
        for answer in ("用双栈实现，出自合成讲义第3节，已重新核对笔记。",
                       "笔记说用两个栈实现队列，没有核实原文。",
                       "笔记说用一个栈实现队列，出自合成讲义第 3 节，未复核。"):
            self.assertFalse(answer_matches(step, answer, "codex"))

    def test_single_host_sessions_keep_their_identity(self):
        with Handoff("codex", "boundary", same_client=True) as lab:
            for directory in lab.directories.values():
                self.assertEqual({p.name for p in directory.iterdir()},
                                 {"epub-to-pdf", "id-photo-sheet", LEARN, RECALL, REVIEW, IMPROVE})
            step = sequence("boundary", "codex")[2]
            self.assertFalse(step.writer)
            lab.prepare(step)
            self.assertEqual(lab.host, "codex")
            self.assertTrue(lab.same_client)
            self.assertEqual(lab.home, lab.homes["codex"])

    def test_policy_refused_requests_are_not_executed_commands(self):
        refusal = dict(code=None, raw="Claude requested permissions to use Bash")
        self.assertTrue(permission_refusal("claude", refusal))
        self.assertFalse(permission_refusal("codex", refusal))
        self.assertFalse(permission_refusal("claude", dict(code=None, raw="unknown error")))
        for code in (0, 1, 3):
            self.assertFalse(permission_refusal("claude", dict(refusal, code=code)))

    def invoke(self, lab, skill, *args):
        lab.select(skill)
        uid = str(uuid.uuid4())
        proc = run([EPUB_PY, "-IB", "-X", "utf8", lab.package / "launch.py", "--run-id", uid, *args],
                   lab.cwd, env=lab.env)
        return check_result(uid, proc.returncode, proc.stdout, tool=skill, installation=lab.versions)

    def test_fixtures_and_stale_writer_probe(self):
        with Handoff("codex", "conflict") as lab:
            labels = sequence("conflict", "codex")
            lab.prepare(labels[0])
            flags = ["--scope", "project", "--topic", WIDTH]
            first = self.invoke(lab, LEARN, *flags, "--value", "1200", "--source", "T1")
            records = lines(lab.entry_log)
            lab.validate([first], records, [])
            lab.prepare(labels[1])
            before = self.invoke(lab, RECALL, *flags)
            stale = self.invoke(lab, LEARN, *flags, "--value", "1300", "--source", "T3",
                                "--action", "correct", "--version", before["result"]["version"])
            rows = lines(lab.entry_log)
            self.assertEqual(len(rows), 2)
            state = lab.validate([before, stale], rows, [])
            self.assertEqual(state, {"committed": 1100, "rejected": 1300})
            lab.prepare(labels[2])
            blocked = self.invoke(lab, RECALL, *flags)
            self.assertEqual(blocked["exit_code"], 1)
            self.assertEqual([(r["value"], r["source"]) for r in blocked["checks"]["conflicts"]],
                             [(1100, "T2"), (1400, "T4")])
            self.assertEqual(lab.initial, lab.release_state())

    def test_required_external_manifest_even_if_both_variables_dropped(self):
        with Handoff("claude", "isolation") as lab:
            step = sequence("isolation", "claude")[0]
            lab.prepare(step)
            msg = self.invoke(lab, LEARN, "--scope", "project", "--topic", WIDTH,
                              "--source", "T1", "--value", "1200")
            self.assertEqual(msg["exit_code"], 1)
            self.assertEqual(lines(lab.entry_log)[0]["opened"], [])
            self.assertFalse(list(lab.memory.rglob("*.md")))
            result = lab.collect("offline", 0, [], "", "offline")
            self.assertFalse(result["passed"])
            self.assertIn("no evidence", result["errors"])
            self.assertNotIn(str(lab.base), json.dumps(result))
