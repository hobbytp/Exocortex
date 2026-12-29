"""Shared file checks and exclusive publication for the two offline archives."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from .release import check_plain
from .storage import directory_id


class Refused(Exception):
    def __init__(self, code, **details):
        self.report = dict(error=code, **details)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def outside_checkout(path):
    for parent in path.parents:
        if os.path.lexists(parent / ".git") or (os.path.lexists(parent / "HEAD")
                                                and os.path.lexists(parent / "objects")):
            raise Refused("inside_repository")


def regular(path):
    check_plain(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not info.st_ino or info.st_nlink != 1:
        raise Refused("unsafe_file")
    return info


def publish(stage, destination):
    if os.name == "nt":
        os.rename(stage, destination)
    else:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if not hasattr(libc, "renameat2"):
            raise Refused("exclusive_rename_unavailable")
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(destination), 1):
            raise OSError(ctypes.get_errno(), "exclusive rename failed")


def remove_readonly(func, path, exc):
    if os.name != "nt" or func not in (os.remove, os.unlink):
        raise exc[1]
    os.chmod(path, stat.S_IWRITE)
    func(path)


@contextmanager
def staged_directory(parent, destination, prefix, check, publish_to=publish):
    stage = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    identity = None

    def check_stage():
        check(stage)
        if identity is None or directory_id(stage) != identity:
            raise Refused("stage_changed")

    try:
        identity = directory_id(stage)
        yield stage
        check_stage()
        publish_to(stage, destination)
    except BaseException:
        try:
            check_stage()
            shutil.rmtree(stage, onerror=remove_readonly)
        except (OSError, ValueError, Refused, KeyboardInterrupt):
            raise Refused("verify_stage", stage=str(stage)) from None
        raise
