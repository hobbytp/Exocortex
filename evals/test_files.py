"""A18: exercise the common publication boundary independently of renderers."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from support import Case, ROOT, digest

sys.path.insert(0, str(ROOT / "tools"))
from exo.files import Target, approval_for, staged_file


def junction(source, alias):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(source), str(alias))
    else:
        alias.symlink_to(source, target_is_directory=True)


class Commit(Case):
    def setUp(self):
        super().setUp()
        self.source = self.folder / "input"
        self.dest = self.folder / "sheet.png"
        self.source.write_bytes(b"original")

    def submit(self, target, limited=False):
        with staged_file(target.path) as stage:
            stage.write_bytes(b"verified")
            return target.commit(stage, digest(stage), limited=limited)

    def test_raced_new_file_is_preserved(self):
        t = Target(self.source, self.dest)
        self.dest.write_bytes(b"winner")
        with self.assertRaises((OSError, ValueError)):
            self.submit(t)
        self.assertEqual(self.dest.read_bytes(), b"winner")

    def test_races_before_or_after_launch(self):
        for change in ("delete", "replace-identical", "edit"):
            with self.subTest(action=change):
                self.dest.write_bytes(b"old")
                snap = approval_for(self.dest)
                t = Target(self.source, self.dest, overwrite=True, approval=snap)
                if change == "delete":
                    self.dest.unlink()
                elif change == "replace-identical":
                    new = self.folder / "new"
                    new.write_bytes(b"old")
                    os.replace(new, self.dest)
                else:
                    self.dest.write_bytes(b"new")
                with self.assertRaises((OSError, ValueError)):
                    self.submit(t)
                with self.assertRaises((OSError, ValueError)):
                    Target(self.source, self.dest, overwrite=True, approval=snap)
                if change == "delete":
                    self.assertFalse(self.dest.exists())
                else:
                    self.assertEqual(self.dest.read_bytes(), b"new" if change == "edit" else b"old")

    def test_junction_and_hardlink(self):
        real = self.folder / "real"
        real.mkdir()
        alias = self.folder / "alias"
        junction(real, alias)
        os.link(self.source, real / "copy")
        for dest in (alias / "copy", real / "copy", self.source):
            with self.assertRaises((OSError, ValueError)):
                Target(self.source, dest, overwrite=True)
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_limited_never_overwrites_even_on_race(self):
        t = Target(self.source, self.dest)
        self.dest.write_bytes(b"old")
        (self.folder / "sheet-limited-1.png").write_bytes(b"other")
        path = self.submit(t, limited=True)
        self.assertEqual(path.name, "sheet-limited-2.png")
        self.assertEqual(self.dest.read_bytes(), b"old")
        self.assertEqual(path.read_bytes(), b"verified")

    def test_limited_io_error_is_not_a_collision(self):
        self.dest.write_bytes(b"old")
        t = Target(self.source, self.dest, overwrite=True)
        with patch("exo.files._publish_new", side_effect=PermissionError) as op:
            with self.assertRaises(PermissionError):
                self.submit(t, limited=True)
            self.assertEqual(op.call_count, 1)
        self.assertEqual(set(self.folder.iterdir()), {self.source, self.dest})
        self.assertEqual(self.dest.read_bytes(), b"old")

    def test_stage_recheck(self):
        t = Target(self.source, self.dest)
        with staged_file(t.path) as stage:
            stage.write_bytes(b"good")
            expected = digest(stage)
            stage.write_bytes(b"changed")
            with self.assertRaises((OSError, ValueError)):
                t.commit(stage, expected)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
