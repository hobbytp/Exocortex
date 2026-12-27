import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import ROOT


CLI = ROOT / "adapters" / "wiki_versions.py"
PNG = b"\x89PNG\r\n\x1a\n"
KIB = 1024
MIB = 1024 * KIB

GUARD = """
import os, runpy, shlex, sys
from pathlib import Path
sys.argv = sys.argv[1:]
root = Path(sys.argv[0]).parent.parent
sys.path[:0] = [str(root), str(root / "tools")]
def check(event, args):
    if event.startswith(('socket.', 'http.client.', 'urllib.')) or event == 'os.system':
        os._exit(96)
    if event == 'subprocess.Popen':
        exe = args[0] or shlex.split(args[1], posix=False)[0].strip('"')
        if Path(exe).name.lower() not in ('git', 'git.exe'):
            os._exit(97)
    if event == 'open' and isinstance(args[0], str) and Path(args[0]).name == 'unlisted.md':
        os._exit(98)
sys.addaudithook(check)
if os.environ.get('LOWER_FOR_TEST'):
    from adapters import wiki_version_files
    wiki_version_files.SAVE_LIMITS = {'markdown': (1, 1, 1), 'image': (1, 1, 1)}
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def inventory(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


class VersionIntegration(unittest.TestCase):
    def setUp(self):
        outside = os.environ.get("EXOCORTEX_EVAL_OUTSIDE")
        if not outside and os.name == "nt":
            outside = Path(os.environ["LOCALAPPDATA"]) / "Temp"
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=outside))).resolve()
        self.source = self.folder / "合成 资料"
        self.daily = self.folder / "daily"
        self.repo = self.folder / "历史.git"
        self.dest = self.folder / "恢复"
        self.pages = self.folder / "pages.txt"
        self.images = self.folder / "images.txt"
        for directory in (self.source, self.daily, self.dest):
            directory.mkdir()
        (self.daily / "marker").write_bytes(b"untouched")
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() in {"PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR"}}
        self.env.update(HOME=str(self.folder), USERPROFILE=str(self.folder),
                        TEMP=str(self.folder), TMP=str(self.folder), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0",
                        EXOCORTEX_STATE_DIR=str(self.daily), EXOCORTEX_MEMORY_DIR=str(self.daily))
        self.save = ["save", "--wiki-root", self.source, "--allowlist", self.pages,
                     "--images", self.images]
        self.restore = ["restore", "--dest", self.dest, "--commit"]

    def invoke(self, *args, fails=False, lower=False, direct=False):
        options = [] if direct else ["-c", GUARD]
        result = subprocess.run([sys.executable, "-IB", "-X", "utf8", *options, CLI, *args,
                                 "--source", "sample", "--repo", self.repo],
                                env=dict(self.env, LOWER_FOR_TEST="1" if lower else ""),
                                cwd=self.folder, capture_output=True, timeout=240)
        self.assertEqual(result.returncode, int(fails), result.stderr[-500:] or result.stdout[:300])
        self.assertEqual(result.stderr, b"")
        self.assertNotIn(b"PRIVATE_MARKER", result.stdout)
        self.assertNotIn(b"example.invalid", result.stdout)
        data = json.loads(result.stdout)
        self.assertIs(data["ok"], not fails)
        return data

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.source, *args], env=self.env,
                                       cwd=self.folder, stderr=subprocess.PIPE)

    def test_git_ignores_redirects_hooks_and_filters(self):
        raw = b"\xef\xbb\xbf# PRIVATE_MARKER\r\n"
        (self.source / "page.md").write_bytes(raw)
        self.pages.write_bytes(b"page.md\n")
        settings = self.folder / "global.conf"
        attrs = self.folder / "attributes"
        attrs.write_bytes(b"*.md text filter=unexpected\n")
        settings.write_text(f'[core]\n autocrlf = true\n attributesfile = "{attrs.as_posix()}"\n'
                            '[filter "unexpected"]\n clean = exit 1\n required = true\n',
                            encoding="utf-8")
        hook = self.folder / "reference-transaction"
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        trace = self.daily / "trace"
        poison = dict(GIT_CONFIG_GLOBAL=str(settings), GIT_CONFIG_COUNT="1",
                      GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0=str(self.folder),
                      GIT_OBJECT_DIRECTORY=str(self.daily), GIT_TRACE=str(trace),
                      GIT_AUTHOR_NAME="PRIVATE_MARKER", GIT_AUTHOR_EMAIL="fake@example.invalid")
        before = inventory(self.daily)
        with patch.dict(self.env, poison):
            args = self.save[:-2]
            digest = self.invoke(*args)["digest"]
            commit = self.invoke(*args, "--approve", digest)["commit"]
        self.assertEqual(inventory(self.daily), before)
        self.assertEqual(self.git("--git-dir", self.repo, "rev-parse", "refs/heads/wiki").strip(),
                         commit.encode())
        self.git("--git-dir", self.repo, "fsck", "--strict")
        paths = self.git("--git-dir", self.repo, "ls-tree", "-rz", "--name-only", commit)
        self.assertEqual(paths, b"files/page.md\0manifest.json\0")
        self.assertEqual(self.git("--git-dir", self.repo, "cat-file", "blob", commit + ":files/page.md"), raw)
        metadata = self.git("--git-dir", self.repo, "cat-file", "blob", commit + ":manifest.json")
        self.assertEqual(json.loads(metadata)["files"][0]["sha256"], hashlib.sha256(raw).hexdigest())
        headers = self.git("--git-dir", self.repo, "cat-file", "commit", commit)
        for value in (b"PRIVATE_MARKER", b"example.invalid", self.folder.name.encode(), digest.encode()):
            self.assertNotIn(value, metadata + headers)

    def test_source_identity_and_first_version_after_source_moves(self):
        self.git("init", "--quiet", "--template=")
        (self.source / "unlisted.md").write_bytes(b"PRIVATE_MARKER")
        self.git("add", "unlisted.md")
        page, image = "目录/首页 一.md", "attachments/图 1.png"
        for path in (page, image):
            (self.source / path).parent.mkdir()
        original = "\ufeff# 甲\r\n![图](../attachments/图%201.png)\r\n[外链](https://example.invalid/x)"
        (self.source / page).write_bytes(original.encode())
        (self.source / image).write_bytes(PNG + b"PRIVATE_MARKER")
        self.pages.write_text(page, encoding="utf-8")
        self.images.write_text(image, encoding="utf-8")
        first = inventory(self.source)
        selected = {path: first[path] for path in (page, image)}
        status = self.git("status", "--porcelain", "-z")

        def check_source():
            self.assertEqual(self.git("status", "--porcelain", "-z"), status)
            return inventory(self.source), inventory(self.daily)

        def checked(*args, **kwargs):
            before = check_source()
            reply = self.invoke(*args, **kwargs)
            self.assertEqual(check_source(), before)
            return reply

        a = checked(*self.save)
        self.assertEqual(a, checked(*self.save))
        self.assertFalse(self.repo.exists())
        self.assertTrue(a["warnings"])
        version = checked(*self.save, "--approve", a["digest"], "--accept-warnings")["commit"]
        self.assertRegex(version, r"^[a-f0-9]{40}$")
        (self.source / "second.md").write_bytes(b"# second\n")
        self.pages.write_text(page + "\nsecond.md", encoding="utf-8")
        status = self.git("status", "--porcelain", "-z")
        b = checked(*self.save)
        self.assertEqual(b["base"], version)
        second = checked(*self.save, "--approve", b["digest"], "--accept-warnings")
        self.assertNotEqual(second["commit"], version)

        old = self.source
        self.source = old.rename(self.folder / "改名")
        self.save[2] = self.source
        checked(*self.save, fails=True)
        shutil.copytree(self.source, old)
        self.source = old
        self.save[2] = old
        checked(*self.save, fails=True)
        for parent in (old, self.folder / "改名"):
            protected = parent / "empty"
            protected.mkdir()
            checked("restore", "--dest", protected, "--commit", version, fails=True)
            self.assertEqual(list(protected.iterdir()), [])
        history = self.repo
        self.repo = self.folder / "another.git"
        c = checked(*self.save)
        checked(*self.save, "--approve", c["digest"], "--accept-warnings")
        self.repo = history
        self.source = old.rename(self.folder / "移开")
        self.assertFalse(old.exists())
        recovery = checked(*self.restore, version)
        self.assertEqual(list(self.dest.iterdir()), [])
        restored = checked(*self.restore, version, "--approve", recovery["digest"])
        self.assertEqual(Path(restored["destination"]), self.dest / version)
        self.assertEqual(inventory(self.dest / version), selected)
        self.assertEqual(restored["warnings"], a["warnings"])
        checked(*self.restore, version, "--approve", recovery["digest"], fails=True)

    def test_portable_history_at_both_limits(self):
        for index, suffix, maximum, total, prefix in (
            (self.pages, ".md", 512 * KIB, 10 * MIB, b"page\n"),
            (self.images, ".png", 10 * MIB, 50 * MIB, PNG),
        ):
            names = [f"{i:03d}{suffix}" for i in range(100)]
            index.write_text("\n".join(names), encoding="utf-8")
            size, extra = divmod(total - maximum, 99)
            for name, length in zip(names, [maximum, size + extra] + [size] * 98):
                (self.source / name).write_bytes(prefix.ljust(length, b"x"))

        for suffix in (".md", ".png"):
            overflow = self.source / ("099" + suffix)
            original = overflow.read_bytes()
            overflow.write_bytes(original + b"x")
            self.invoke(*self.save, fails=True)
            overflow.write_bytes(original)

        expected = inventory(self.source)
        self.assertEqual(len(expected), 200)
        self.assertEqual(sum(p.stat().st_size for p in self.source.iterdir()), 60 * MIB)
        preview = self.invoke(*self.save)
        version = self.invoke(*self.save, "--approve", preview["digest"])["commit"]
        self.invoke(*self.save, lower=True, fails=True)
        restore = [*self.restore, version]
        old = self.invoke(*restore)
        self.repo = shutil.copytree(self.repo, self.folder / "copy.git")
        self.source.rename(self.folder / "offline")
        self.invoke(*restore, "--approve", old["digest"], fails=True, lower=True)
        approved = self.invoke(*restore, lower=True)
        self.assertNotEqual(approved["digest"], old["digest"])
        result = self.invoke(*restore, "--approve", approved["digest"], lower=True)
        self.assertEqual(result["count"], 200)
        self.assertEqual(inventory(self.dest / version), expected)

    @unittest.skipUnless(os.name == "nt" and os.environ.get("EXO_GBRAIN_BIN"), "requires WSL lab")
    def test_native_ubuntu_both_aliases(self):
        script = """
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
with TemporaryDirectory(prefix='exo-version-') as folder:
    root = Path(folder)
    (root/'a.md').write_bytes(b'hello\\r\\n')
    (root/'unlisted.md').write_bytes(b'PRIVATE_MARKER')
    (root/'alias').symlink_to(root)
    print(root.name, flush=True)
    if sys.stdin.readline().strip() == 'next':
        (root/'a.md').write_bytes(b'second')
        (root/'unlisted-new.md').write_bytes(b'PRIVATE_MARKER')
        print('ready', flush=True)
        sys.stdin.readline()
print('removed', not root.exists())
"""
        self.pages.write_bytes(b"a.md\n")
        with subprocess.Popen([Path(self.env["SYSTEMROOT"]) / "System32" / "wsl.exe",
                               "-d", "Ubuntu", "--cd", "/", "--exec", "/usr/bin/env", "-i",
                               "PATH=/usr/bin:/bin", "LC_ALL=C.UTF-8", "/usr/bin/python3",
                               "-IB", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env={"SystemRoot": self.env["SYSTEMROOT"]}) as child:
            try:
                folder = child.stdout.readline().strip().decode("ascii")
                self.assertIsNotNone(re.fullmatch(r"exo-version-[a-z0-9_]+", folder))
                plans = []
                for host in ("wsl.localhost", "wsl$"):
                    root = Path(r"\\" + host + r"\Ubuntu\tmp") / folder
                    args = ["save", "--allowlist", self.pages, "--wiki-root"]
                    self.invoke(*args, root / "alias", fails=True)
                    plans.append(self.invoke(*args, root))
                    self.assertFalse(self.repo.exists())
                self.assertEqual(plans[0]["digest"], plans[1]["digest"])
                self.assertEqual(plans[0]["files"], plans[1]["files"])
                self.assertEqual([f["path"] for f in plans[0]["files"]], ["a.md"])
                saved = self.invoke(*args, root, "--approve", plans[0]["digest"], direct=True)
                self.assertEqual(saved["count"], 1)
                child.stdin.write(b"next\n")
                child.stdin.flush()
                self.assertEqual(child.stdout.readline().strip(), b"ready")
                alias = Path(r"\\wsl.localhost\Ubuntu\tmp") / folder
                changed = self.invoke(*args, alias)
                self.assertEqual(changed["base"], saved["commit"])
                self.assertEqual(changed["changes"]["changed"], ["a.md"])
                later = self.invoke(*args, alias, "--approve", changed["digest"])
                self.assertNotEqual(later["commit"], saved["commit"])
            finally:
                out, _ = child.communicate(b"\n", timeout=30)
                self.assertEqual(child.returncode, 0)
                self.assertIn(b"removed True", out)
        restore = [*self.restore, saved["commit"]]
        plan = self.invoke(*restore)
        self.invoke(*restore, "--approve", plan["digest"])
        self.assertEqual((self.dest / saved["commit"] / "a.md").read_bytes(), b"hello\r\n")
