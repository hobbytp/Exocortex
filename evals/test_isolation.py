"""A24 before any history. The sentinel lives only below a disposable checkout."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support import Case, ROOT, TOOLS, digest, run
from test_files import junction

sys.path.insert(0, str(TOOLS))
NAMES = ["exo-learn", "exo-recall", "exo-review", "exo-improve"]


class Isolation(Case):
    def test_A24_git_exclusions(self):
        ignore = ["knowledge/local/bindings/a.json", "knowledge/local/projects/a/b/history.md",
                  ".exo-local/state/memory-test.json", ".exo-local/tmp/a"]
        ignore.extend(f".{host}/skills/{skill}/SKILL.md"
                      for host in ("agents", "codex", "claude", "dsh") for skill in NAMES)
        result = run(["git", "-c", "core.excludesFile=", "check-ignore", "--no-index", *ignore], ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(result.stdout.splitlines()), set(ignore))
        for name in NAMES:
            self.assertEqual(run(["git", "-c", "core.excludesFile=", "check-ignore", "--no-index",
                                  f"skills/{name}/SKILL.md"], ROOT).returncode, 1)

    def test_A24_validate_before_any_records(self):
        from exo.storage import memory_directory, test_identity
        from isolation import test_environment
        root, state = self.folder / "isolated", self.folder / "external"
        default = root / "knowledge/local"
        default.mkdir(parents=True)
        sentinel = default / "untouched"
        sentinel.write_bytes(b"A24-test-only")
        old = digest(sentinel)
        first, second = self.folder / "first", self.folder / "second"
        for path in (first, second, default / "child"):
            path.mkdir()
        alias = self.folder / "alias"
        junction(default, alias)
        opened = []
        deny = False
        watching = True

        def observe(event, args):
            if not watching or event != "open" or not isinstance(args[0], (str, bytes)):
                return
            path = Path(os.fsdecode(args[0]))
            if path.name == sentinel.name:
                opened.append(path)
                raise AssertionError("personal sentinel opened")
            if deny and path.parent == first and args[2] & os.O_CREAT:
                raise PermissionError("test denies fresh files")
        sys.addaudithook(observe)
        try:
            for invalid in (default, default.parent, default / "child", alias,
                            self.folder / "missing", Path("relative"), sentinel):
                with self.subTest(path=invalid.name), self.assertRaises((ValueError, OSError)):
                    test_identity(root, invalid)
            env = test_environment(root, state, first)
            for missing in (["EXOCORTEX_TEST_MODE"], ["EXOCORTEX_MEMORY_DIR"],
                            ["EXOCORTEX_TEST_MODE", "EXOCORTEX_MEMORY_DIR"]):
                reduced = {k: v for k, v in env.items() if k not in missing}
                with patch.dict(os.environ, reduced, clear=True), self.assertRaises(ValueError):
                    memory_directory(root)
            for bad in (second, Path("first"), default, alias, self.folder / "not-found"):
                with patch.dict(os.environ, dict(env, EXOCORTEX_MEMORY_DIR=str(bad))), self.assertRaises(
                        (OSError, ValueError)):
                    memory_directory(root)
            with patch.dict(os.environ, env):
                self.assertEqual(memory_directory(root), first)
                deny = True
                with self.assertRaises((ValueError, PermissionError)):
                    memory_directory(root)
                deny = False
                first.rename(self.folder / "retired")
                first.mkdir()
                with self.assertRaises(ValueError):
                    memory_directory(root)
            self.assertEqual(list(first.iterdir()), [])
            self.assertEqual(list(second.iterdir()), [])
            other = test_environment(root, self.folder / "external2", second)
            with patch.dict(os.environ, other):
                self.assertEqual(memory_directory(root), second)
            (state / "memory-test.json").write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                memory_directory(root)
            with patch.dict(os.environ, dict(env, EXOCORTEX_STATE_DIR=str(self.folder / "missing"))):
                with self.assertRaises(ValueError):
                    memory_directory(root)
            self.assertEqual(opened, [])
        finally:
            watching = False
        self.assertEqual(digest(sentinel), old)

    def test_A24_no_directory_on_normal_read(self):
        from exo.storage import memory_directory, child
        home = self.folder / "copy"
        home.mkdir()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(memory_directory(home), home / "knowledge/local")
            self.assertEqual(list(home.iterdir()), [])
            selected = memory_directory(home, create=True)
            other = self.folder / "outside"
            other.mkdir()
            junction(other, selected / "projects")
            with self.assertRaises(ValueError):
                child(selected, "projects", "abc", create=True)
            self.assertFalse(list(other.iterdir()))
            file = other / "plain"
            file.write_bytes(b"synthetic")
            os.link(file, selected / "hidden.md")
            with self.assertRaises(ValueError):
                child(selected, "hidden.md")
