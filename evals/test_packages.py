"""A07/A21: exercise actual package roots and source vs. installed content."""
import hashlib
from pathlib import Path
import shutil
import sys
import unittest

from support import Case, ROOT, TOOLS

sys.path.insert(0, str(TOOLS))
from exo.release import HOSTS, SKILLS, build, digest_files, tool_files
from test_files import junction


def independent_hash(contents):
    stream = bytearray()
    for name in sorted(contents, key=str.encode):
        for part in [name.encode(), contents[name]]:
            stream.extend(len(part).to_bytes(8, "big"))
            stream.extend(part)
    return hashlib.sha256(stream).hexdigest()


def sandbox_source(directory):
    for rel in {path for name in SKILLS for path in tool_files(ROOT, name)}:
        path = directory / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, path)
    shutil.copytree(ROOT / "skills", directory / "skills")


class Packages(Case):
    def test_optional_skill_manager_not_a_packaged_archive(self):
        self.assertNotIn("exo-skill", SKILLS)
        for host in ("dsh", "claude"):
            with self.assertRaises(ValueError):
                build(ROOT, "exo-skill", host)
        pkg = build(ROOT, "exo-skill", "codex")
        self.assertEqual(set(pkg.files), {"SKILL.md", "launch.py"})
        self.assertIn(b"tools/epub_to_pdf/.venv/Scripts/python.exe", pkg.files["SKILL.md"])
        self.assertIn("tools/exo/skill_versions.py", tool_files(ROOT, "exo-skill"))
        for word in ("--approve", "单独确认", "清单", "不执行", "未验证", "EXOCORTEX_SKILL_LIBRARY"):
            self.assertIn(word, pkg.files["SKILL.md"].decode())
        learn = build(ROOT, "exo-learn", "codex").files["SKILL.md"].decode()
        self.assertIn("exo-skill", learn)
        self.assertIn("技能候选", learn.split("---", 2)[1])
        self.assertIn("草稿", pkg.files["SKILL.md"].decode().split("---", 2)[1])
        with self.assertRaises(ValueError):
            build(ROOT, "csv-check", "codex")

    def test_D1_D2_project_choice_and_counterexample(self):
        for host in ("codex", "claude"):
            guide = build(ROOT, "exo-recall", host).files["SKILL.md"].decode()
            for part in ("本次任务", "换词", "翻页", "切换项目", "取消", "用户选定", "--project-id",
                         "--record-id", "题名和出处", "相反条件", "本次核验", "不执行",
                         "不另行读取工作区文件", "不猜测项目或讲义约定"):
                self.assertIn(part, guide)

    def test_F1_F2_F3_feedback_instructions(self):
        for host in ("codex", "claude"):
            learn = build(ROOT, "exo-learn", host).files["SKILL.md"].decode()
            review = build(ROOT, "exo-review", host).files["SKILL.md"].decode()
            for marker in ("--event-id", "--project-id", "withdraw-feedback", "未找到", "禁止重试"):
                self.assertIn(marker, learn)
            for marker in ("--feedback", "--event-id", "14", "UTC", "原列表", "主动报告"):
                self.assertIn(marker, review)

    def test_A16_lookup_distinguishes_review_from_improvement_before_running(self):
        for host in HOSTS:
            with self.subTest(host=host):
                lookup = build(ROOT, "exo-recall", host).files["SKILL.md"].decode()
                instructions = lookup.split("---", 2)[2].split("--topic", 1)[0]
                for name in ("exo-review", "exo-improve"):
                    self.assertIn(f"`{name}`", instructions)
                    self.assertNotIn(f"../{name}", lookup)
                    self.assertIn("launch.py", build(ROOT, name, host).files)

    def test_A07_A21_three_hosts_two_hashes(self):
        self.assertEqual(set(HOSTS), {"codex", "claude", "dsh"})
        self.assertEqual(set(SKILLS), {"epub-to-pdf", "id-photo-sheet", "windows-disk-cleanup", "exo-learn", "exo-recall",
                                       "exo-review", "exo-improve"})
        for name in SKILLS:
            with self.subTest(name=name):
                packs = {host: build(ROOT, name, host) for host in HOSTS}
                self.assertEqual(len({p.source_digest for p in packs.values()}), 1)
                for host, pkg in packs.items():
                    self.assertEqual(set(pkg.files), {"SKILL.md", "launch.py"})
                    self.assertEqual(pkg.rendered_digest, independent_hash(pkg.files))
                    self.assertEqual(pkg.source_digest, independent_hash(packs["codex"].files))
                    self.assertEqual(pkg.tool_version, independent_hash(tool_files(ROOT, name)))
                    self.assertNotIn(str(ROOT).encode(), pkg.files["SKILL.md"])
                    skill = pkg.files["SKILL.md"].decode()
                    self.assertIn(f"name: {name}\n", skill)
                    self.assertIn("description: ", skill)
                    self.assertIn("--run-id", skill)
                    self.assertIn("launch.py", skill)
                    if host != "claude" or name != "epub-to-pdf":
                        self.assertNotIn("allowed-tools", skill)
                if name == "epub-to-pdf":
                    self.assertIn(b"allowed-tools: Read, Write, Bash(python:*, uv:*, playwright:*)",
                                  packs["claude"].files["SKILL.md"])
                    self.assertNotEqual(packs["claude"].rendered_digest, packs["codex"].rendered_digest)
                self.assertEqual(packs["codex"].files, packs["dsh"].files)

    def test_A07_invalid_source_never_packages_extra_material(self):
        sandbox_source(self.folder)
        name = "epub-to-pdf"
        src = self.folder / "skills" / name / "SKILL.md"
        data = src.read_text(encoding="utf-8")
        for change in (data.replace("description:", "typo:"), data.replace("name: epub-to-pdf", "name: other"),
                       data.replace("description:", "allowed-tools: all\ndescription:"),
                       data + "\n[missing](absent.txt)", data + "\n[remote](../anything)",
                       data + "\n[link](/personal/path)", data + "\n[ext](https://example.org/file)"):
            src.write_text(change, encoding="utf-8")
            with self.subTest(change=change[-45:]), self.assertRaises(ValueError):
                build(self.folder, name, "codex")
        src.write_text(data, encoding="utf-8")
        for unwanted in [".env", "private.txt", "photo.png", ".venv"]:
            path = src.parent / unwanted
            path.write_bytes(b"synthetic")
            with self.subTest(path=unwanted), self.assertRaises(ValueError):
                build(self.folder, name, "codex")
            path.unlink()
        junction(self.folder / "tools", src.parent / "redirect")
        with self.assertRaises(ValueError):
            build(self.folder, name, "codex")

    def test_A21_changed_tool_or_shared_module(self):
        sandbox_source(self.folder)
        name = "epub-to-pdf"
        previous = build(self.folder, name, "codex")
        for rel in ("tools/epub_to_pdf/epub2pdf_advanced.py", "tools/epub_to_pdf/package_reader.py",
                    "tools/exo/protocol.py", "tools/exo/nested/new.py", "tools/run_tool.py"):
            file = self.folder / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("ab") as f:
                f.write(b"\n# synthetic change\n")
            update = build(self.folder, name, "codex")
            self.assertNotEqual(previous.tool_version, update.tool_version)
            self.assertEqual(previous.rendered_digest, update.rendered_digest)
            previous = update
        for rel in ("tools/epub_to_pdf/.venv/test.py", "tools/exo/__pycache__/module.py"):
            path = self.folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        self.assertEqual(previous.tool_version, build(self.folder, name, "codex").tool_version)

    def test_length_order_and_bytes(self):
        values = {"z/file": b"a\n", "b": b"1", "照片": b"\x00"}
        self.assertEqual(digest_files(values), independent_hash(values))
        self.assertNotEqual(digest_files({"ab": b"c"}), digest_files({"a": b"bc"}))


if __name__ == "__main__":
    unittest.main()
