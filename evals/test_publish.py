"""A07/A08/A21. Never discover or deploy to the actual home directory."""
from copy import deepcopy
from pathlib import Path
import tempfile
import json
import os
import sys
from unittest.mock import patch
import unittest

from support import Case, EPUB_PY, ROOT, TOOLS, run
from test_files import junction
from test_packages import sandbox_source

sys.path.insert(0, str(ROOT))
from adapters import publish as installer
from exo.release import tree, active_entry, verify_installed


EPUB = "epub-to-pdf"
PHOTO = "id-photo-sheet"


def location(host, folder, *skills):
    return dict(host=host, directory=str(folder), skills=list(skills))


def create_old(path, stamp=b"old"):
    path.mkdir(parents=True)
    (path / "SKILL.md").write_bytes(b"---\nname: epub-to-pdf\ndescription: old\n---\n" + stamp)
    (path / "local").mkdir()
    (path / "local" / "example.bin").write_bytes(b"shared fixture\0")


class Deployment(Case):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "checkout"
        sandbox_source(self.root)
        self.home = self.folder / "profile"
        self.state = self.folder / "external"
        self.claude = self.root / ".claude" / "skills"
        self.codex = self.home / ".codex" / "skills"
        self.dsh = self.home / ".dsh" / "skills"
        self.shared = self.home / ".agents" / "skills"
        self.locations = [location("claude", self.claude, EPUB, PHOTO),
                          location("codex", self.codex, EPUB, PHOTO),
                          location("dsh", self.dsh, EPUB, PHOTO)]
        self.config = {"home": str(self.home), "project": str(self.root), "locations": self.locations}

    def preview(self):
        return installer.preview(self.root, self.config, self.state)

    def apply(self):
        return installer.publish(self.root, self.config, self.state, self.preview()["approval"])

    def undo(self, rid, config=None):
        config = config or self.config
        return installer.revoke(self.state, rid, config,
                                installer.preview_revoke(self.state, rid, config)["approval"])

    def test_A07_preview_authorize_and_cancel(self):
        before = tree(self.folder)
        plan = self.preview()
        self.assertEqual(len(plan["targets"]), 6)
        self.assertFalse(plan["blocked"])
        self.assertEqual(before, tree(self.folder))
        with self.assertRaises(ValueError):
            installer.publish(self.root, self.config, self.state, "wrong")
        self.assertFalse(self.state.exists())
        self.assertFalse(self.claude.exists())
        self.assertFalse(self.codex.exists())

    def test_optional_skill_manager_requires_selected_library_and_codex(self):
        outside = os.environ.get("EXOCORTEX_EVAL_OUTSIDE", ROOT.parent)
        with tempfile.TemporaryDirectory(dir=outside) as folder:
            library = Path(folder).resolve() / "private.git"
            self.locations[:] = [location("codex", self.codex, "exo-skill")]
            with self.assertRaises(ValueError):
                self.preview()
            self.config["skill_library"] = str(library)
            self.assertFalse(self.preview()["blocked"])
            self.locations[:] = [location("codex", self.shared, "exo-skill")]
            self.assertTrue(self.preview()["blocked"])
            self.locations[:] = [location("codex", self.codex, "exo-skill")]
            rid = self.apply()["release_id"]
            root = self.codex / "exo-skill"
            self.assertFalse(library.exists())
            with patch.dict(os.environ, EXOCORTEX_STATE_DIR=str(self.state),
                            EXOCORTEX_SKILL_LIBRARY=str(library)):
                verify_installed(self.root, "exo-skill", root)
                os.environ["EXOCORTEX_SKILL_LIBRARY"] = str(library.with_name("other.git"))
                with self.assertRaises(ValueError):
                    verify_installed(self.root, "exo-skill", root)
            self.assertFalse(self.undo(rid)["conflicts"])
            self.assertFalse(root.exists())
            self.assertFalse(library.exists())

    def test_daily_four_skills_isolated_preview_and_rollback(self):
        names = ("exo-recall", "exo-learn", "exo-review", "exo-improve")
        memory = self.folder / "memory"
        memory.mkdir()
        self.config["memory_dir"] = str(memory)
        self.locations[:] = [location("codex", self.codex, EPUB)]
        self.apply()
        existing = tree(self.codex)
        version = self.preview()["targets"][0]["tool_version"]
        self.locations[:] = [location("codex", self.shared, *names)]
        self.assertIn("dsh", str(self.preview()["blocked"]))
        self.locations[:] = [location("codex", self.codex, *names),
                             location("claude", self.home / ".claude/skills", *names)]
        original = self.preview()
        self.assertEqual(len(original["targets"]), 8)
        for target in original["targets"]:
            self.assertIn("memory", target, target["name"])
            self.assertEqual(target["memory"], original["targets"][0]["memory"])
        module = self.root / "tools/exo/feedback.py"
        source = module.read_bytes()
        module.write_bytes(source + b"\n# synthetic revision\n")
        changed = self.preview()
        self.assertTrue(all(t["tool_version"] != old["tool_version"]
                            for t, old in zip(changed["targets"], original["targets"])))
        self.assertNotEqual(installer.preview(self.root, dict(self.config, locations=[
            location("codex", self.codex, EPUB)]), self.state)["targets"][0]["tool_version"], version)
        with self.assertRaises(ValueError):
            installer.publish(self.root, self.config, self.state, original["approval"])
        module.write_bytes(source)
        release = self.apply()
        self.assertEqual(len(release["installed"]), 8)
        wrong = self.folder / "other-memory"
        wrong.mkdir()
        with patch.dict(os.environ, EXOCORTEX_STATE_DIR=str(self.state), EXOCORTEX_MEMORY_DIR=str(wrong)):
            for name in names:
                with self.assertRaisesRegex(ValueError, "EXOCORTEX_MEMORY_DIR"):
                    verify_installed(self.root, name, self.codex / name)
        self.assertFalse(self.undo(release["release_id"])["conflicts"])
        self.assertEqual(tree(self.codex), existing)
        self.assertFalse(list(memory.iterdir()))

    def test_K1_pin_approval_and_restore_previous_store(self):
        first, other = self.folder / "first", self.folder / "other"
        first.mkdir()
        other.mkdir()
        self.locations[:] = [location("codex", self.codex, "exo-learn", "exo-recall")]
        self.config["memory_dir"] = str(first)
        plan = self.preview()
        self.assertEqual(plan["memory_dir"], str(first))
        binding = plan["targets"][0]["memory"]
        self.assertEqual(len(binding["key"]), 64)
        self.assertTrue(binding["identity"])
        self.apply()
        self.config["memory_dir"] = str(other)
        token = self.preview()["approval"]
        other.rename(self.folder / "retired")
        other.mkdir()
        for path in (other, first):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "stale"):
                installer.publish(self.root, dict(self.config, memory_dir=str(path)), self.state, token)
        second = self.apply()
        target = self.codex / "exo-learn"
        self.assertNotEqual(active_entry(self.state, target)["memory"], binding)
        edited = self.codex / "exo-recall" / "SKILL.md"
        edited.write_bytes(b"hand edited")
        self.assertEqual(len(self.undo(second["release_id"])["conflicts"]), 1)
        self.assertEqual(active_entry(self.state, target)["memory"], binding)
        self.assertEqual(edited.read_bytes(), b"hand edited")
        self.assertEqual([*first.iterdir(), *other.iterdir()], [])

    def test_K1_memory_overlap_and_personal_shadow(self):
        self.locations[:] = [location("codex", self.shared, "exo-recall")]
        memory = self.folder / "memory"
        memory.mkdir()
        self.config["memory_dir"] = str(memory)
        self.assertIn("dsh", str(self.preview()["blocked"]))
        self.locations[:] = [location("codex", self.codex, "exo-recall")]
        project = self.root / ".codex/skills/exo-recall"
        create_old(project)
        self.assertEqual(self.preview()["shadows"][0]["path"], str(project))
        with self.assertRaises(ValueError):
            self.apply()
        for path in (self.state / "store", self.shared / "store", self.root / "knowledge/local",
                     self.root / "tools/private", self.home, self.folder):
            path.mkdir(parents=True, exist_ok=True)
            with self.subTest(path=path), self.assertRaises(ValueError):
                installer.preview(self.root, dict(self.config, memory_dir=str(path)), self.state)
        alias = self.folder / "alias"
        junction(self.shared, alias)
        for path in ("relative", self.folder / "missing", alias):
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                installer.preview(self.root, dict(self.config, memory_dir=str(path)), self.state)

    def test_A07_A21_shared_content_and_approval(self):
        self.locations[:] = [location("codex", self.shared, EPUB)]
        self.assertTrue(self.preview()["blocked"])
        with self.assertRaises(ValueError):
            self.apply()
        self.locations.append(location("dsh", self.shared, EPUB))
        self.assertEqual(len(self.preview()["targets"]), 1)
        deployed = self.apply()
        self.assertEqual(len(deployed["installed"]), 1)
        before = tree(self.folder)
        partial = dict(self.config, locations=self.locations[:1])
        result = self.undo(deployed["release_id"], partial)
        self.assertTrue(result["conflicts"])
        self.assertEqual(tree(self.folder), before)
        self.assertFalse(self.undo(deployed["release_id"])["conflicts"])
        self.assertFalse((self.shared / EPUB).exists())

    def test_A21_same_physical_directory_different_hosts(self):
        self.claude.mkdir(parents=True)
        self.codex.parent.mkdir(parents=True)
        junction(self.claude, self.codex)
        self.assertTrue(self.preview()["blocked"])
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(list(self.claude.iterdir()), [])
        self.locations[:] = [location("codex", self.codex, PHOTO), location("claude", self.claude, PHOTO)]
        self.assertEqual(len(self.apply()["installed"]), 1)

    def test_A08_A21_old_project_and_user_shadows(self):
        self.locations[:] = [location("claude", self.claude, EPUB)]
        project = self.claude / EPUB
        personal = self.home / ".claude" / "skills" / EPUB
        create_old(project)
        create_old(personal, b"user edition")
        for name in ("openspec", "openspec-update-change", "other"):
            (self.claude / name).mkdir()
            (self.claude / name / "SKILL.md").write_text(name)
        (self.claude / ".openspec-target").write_text("unchanged")
        before, user = tree(self.claude), tree(self.home)
        plan = self.preview()
        self.assertTrue(plan["shadows"])
        with self.assertRaises(ValueError):
            self.apply()
        rid = installer.publish(self.root, self.config, self.state, plan["approval"],
                                accept_shadows=True)["release_id"]
        self.assertTrue(active_entry(self.state, project))
        self.assertIn("allowed-tools:", (project / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(tree(self.home), user)
        self.assertEqual({k: v for k, v in before.items() if not k.startswith(EPUB)},
                         {k: v for k, v in tree(self.claude).items() if not k.startswith(EPUB)})
        self.assertFalse(self.undo(rid)["conflicts"])
        self.assertEqual(tree(self.claude), before)
        self.assertEqual(tree(self.home), user)

    def test_A21_preview_then_edit_source_or_target(self):
        create_old(self.codex / EPUB)
        for file in (self.codex/EPUB/"SKILL.md", self.root/"skills"/EPUB/"SKILL.md",
                     self.root/"tools/exo/files.py"):
            token = self.preview()["approval"]
            with file.open("ab") as f:
                f.write(b"\n# edited\n")
            before = tree(self.folder)
            with self.assertRaises(ValueError):
                installer.publish(self.root, self.config, self.state, token)
            self.assertEqual(tree(self.folder), before)

    def test_A08_hand_edits_missing_and_newer_release(self):
        first = self.apply()["release_id"]
        edited = self.claude / EPUB / "SKILL.md"
        edited.write_bytes(b"local edit")
        missing = self.dsh / PHOTO / "SKILL.md"
        missing.unlink()
        prev = deepcopy(self.locations)
        self.locations[:] = [location("codex", self.codex, PHOTO)]
        second = self.apply()["release_id"]
        self.locations[:] = prev
        result = self.undo(first)
        self.assertEqual(len(result["conflicts"]), 3, result)
        self.assertEqual(edited.read_bytes(), b"local edit")
        self.assertFalse(missing.exists())
        self.assertEqual(active_entry(self.state, self.codex/PHOTO)["release_id"], second)
        self.assertEqual(len(result["restored"]), 3)
        self.assertFalse(self.undo(second)["conflicts"])
        self.assertEqual(active_entry(self.state, self.codex/PHOTO)["release_id"], first)

    def test_A21_failure_compensates_only_unchanged(self):
        create_old(self.codex / EPUB)
        old = tree(self.codex)
        original = installer.install_one
        done = []

        def intermittent(*args, **kw):
            if len(done) == 2:
                raise OSError("fixture write failed")
            entry = original(*args, **kw)
            done.append(entry)
            return entry

        with patch.object(installer, "install_one", side_effect=intermittent):
            with self.assertRaisesRegex(RuntimeError, "fixture write failed"):
                self.apply()
        self.assertEqual(tree(self.codex), old)
        self.assertFalse((self.codex / PHOTO).exists())
        self.assertFalse((self.dsh / PHOTO).exists())
        self.assertFalse(active_entry(self.state, self.codex / EPUB))

    def test_A21_do_not_overwrite_concurrent_manual_change_during_recovery(self):
        original = installer.install_one
        done = []

        def change_while_publishing(*args, **kwargs):
            if len(done) == 2:
                (self.codex / EPUB / "SKILL.md").write_bytes(b"edited while deploying")
                raise OSError("interrupted")
            done.append(original(*args, **kwargs))
            return done[-1]

        with patch.object(installer, "install_one", side_effect=change_while_publishing):
            with self.assertRaisesRegex(RuntimeError, "modified"):
                self.apply()
        self.assertEqual((self.codex / EPUB / "SKILL.md").read_bytes(), b"edited while deploying")
        self.assertFalse((self.codex / PHOTO).exists())

    def test_A21_retarget_after_preview_or_revoke(self):
        self.locations[:] = [location("claude", self.claude, EPUB)]
        rid = self.apply()["release_id"]
        previous = self.claude.with_name("saved")
        self.claude.rename(previous)
        alternate = self.folder / "alternative"
        create_old(alternate / EPUB)
        junction(alternate, self.claude)
        old = tree(alternate)
        self.assertTrue(self.undo(rid)["conflicts"])
        self.assertEqual(tree(alternate), old)
        self.assertTrue((previous / EPUB / "launch.py").is_file())

    def test_A21_previous_custom_consumers_cannot_be_dropped(self):
        shared = self.folder / "custom" / "skills"
        self.locations[:] = [location("codex", shared, PHOTO), location("dsh", shared, PHOTO)]
        self.apply()
        del self.locations[1]
        self.assertTrue(self.preview()["blocked"])
        with self.assertRaises(ValueError):
            self.apply()

    def test_A21_edits_after_revoke_preview_invalidate_token(self):
        rid = self.apply()["release_id"]
        plan = installer.preview_revoke(self.state, rid, self.config)
        edited = self.claude / EPUB / "SKILL.md"
        edited.write_bytes(b"changed")
        before = tree(self.folder)
        with self.assertRaises(ValueError):
            installer.revoke(self.state, rid, self.config, plan["approval"])
        self.assertEqual(tree(self.folder), before)

    def test_never_publish_over_unrelated_or_authoring_directories(self):
        for folder, name in ((self.root/"skills", EPUB), (self.claude, "openspec"),
                             (self.claude, "../other"), (self.state, PHOTO)):
            self.locations[:] = [location("claude", folder, name)]
            with self.assertRaises(ValueError):
                self.apply()

    def test_cli_commands(self):
        config = self.folder / "locations.json"
        config.write_text(json.dumps(self.config))
        cmd = [EPUB_PY, "-IB", ROOT/"adapters/publish.py"]
        def execute(*args):
            p = run([*cmd, *args, "--config", config], self.folder,
                    env={"EXOCORTEX_STATE_DIR": str(self.state)})
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout)
        plan = execute("preview")
        rid = execute("publish", "--approve", plan["approval"])["release_id"]
        token = execute("preview-revoke", "--release", rid)["approval"]
        result = execute("revoke", "--release", rid, "--approve", token)
        self.assertEqual(len(result["restored"]), 6)


if __name__ == "__main__":
    unittest.main()
