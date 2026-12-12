"""Protect inputs and commit a verified file without clobbering another job."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import itertools
import json
import os
from pathlib import Path
import stat
import tempfile


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    if not info.st_ino:
        raise ValueError("file identity unavailable")
    return info.st_dev, info.st_ino


def _regular(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"expected an independent regular file: {path.name}")
    return info


def _canonical(path: Path) -> Path:
    if not path.name or path.name in (".", ".."):
        raise ValueError("output filename required")
    if os.name == "nt" and (path.is_reserved() or ":" in path.name
                            or path.name.endswith((" ", "."))):
        raise ValueError("invalid Windows output name")
    parent = path.parent.resolve(strict=True)
    if not parent.is_dir():
        raise NotADirectoryError(parent)
    return parent / path.name


def approval_for(path: Path, run_id=None) -> str:
    """Bind a one-use user confirmation to a path, file identity and content."""
    path = _canonical(path)
    info = _regular(path)
    identity = _identity(path)
    content = sha256(path)
    now = _regular(path)
    if identity != _identity(path) or info.st_mtime_ns != now.st_mtime_ns or info.st_size != now.st_size:
        raise ValueError("target changed during inspection")
    snapshot = [run_id, str(path), _identity(path.parent), identity, info.st_mtime_ns, info.st_size, content]
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()


@contextmanager
def staged_file(destination: Path):
    fd, name = tempfile.mkstemp(dir=destination.parent, prefix=".exo-", suffix=destination.suffix)
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def directory_lock(directory: Path):
    """Serialize cooperating writers without leaving a lock in the output tree."""
    if os.name != "nt":
        import fcntl
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)
        return

    import ctypes
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
    kernel.CreateMutexW.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.WaitForSingleObject.restype = w.DWORD
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [w.HANDLE]
    dev, ino = _identity(directory)
    handle = kernel.CreateMutexW(None, False, rf"Local\Exocortex-{dev:x}-{ino:x}")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # WAIT_OBJECT_0 and WAIT_ABANDONED both grant ownership. Recheck inside.
        if kernel.WaitForSingleObject(handle, 30000) not in (0, 0x80):
            raise OSError("could not acquire publication lock")
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def _publish_new(stage: Path, path: Path) -> None:
    if os.name == "nt":
        os.rename(stage, path)  # Windows rename never replaces an existing target.
    else:
        os.link(stage, path)  # Atomic create-if-absent. The caller owns stage cleanup.


class Target:
    def __init__(self, source: Path, requested: Path, *, overwrite=False, approval=None, run_id=None):
        self.run_id = run_id
        self.requested = Path(requested).absolute()
        self.path = _canonical(self.requested)
        self.parent_id = _identity(self.path.parent)
        self.source = Path(source).resolve(strict=True)
        _regular(self.source)
        self.source_id = _identity(self.source)
        self.overwrite = overwrite
        self.initial = self._inspect()
        if approval is not None and (not overwrite or approval != self.initial):
            raise ValueError("overwrite confirmation missing or stale")

    def _inspect(self):
        if (_canonical(self.requested) != self.path or _identity(self.path.parent) != self.parent_id
                or _identity(self.source) != self.source_id):
            raise ValueError("input or output directory changed")
        if self.source == self.path:
            raise ValueError("input and output are the same file")
        try:
            _regular(self.path)
        except FileNotFoundError:
            return None
        if self.source_id == _identity(self.path):
            raise ValueError("input and output are the same file")
        return approval_for(self.path, self.run_id)

    def require_full(self):
        if self.initial is not None and not self.overwrite:
            raise FileExistsError("target exists, choose a new path or explicitly authorize --overwrite")

    def commit(self, stage: Path, verified_hash: str, *, limited=False) -> Path:
        with directory_lock(self.path.parent):
            if (_regular(stage).st_size == 0 or _identity(stage) == self.source_id
                    or sha256(stage) != verified_hash):
                raise ValueError("staged file missing or changed after verification")
            current = self._inspect()
            if limited:
                for number in itertools.count():
                    if number == 0:
                        if self.initial is not None or current is not None:
                            continue
                        candidate = self.path
                    else:
                        candidate = self.path.with_name(
                            f"{self.path.stem}-limited-{number}{self.path.suffix}")
                    try:
                        _publish_new(stage, candidate)
                    except FileExistsError:
                        continue
                    return candidate
            self.require_full()
            if self.initial != current:
                raise ValueError("target changed, confirm again")
            if current is None:
                _publish_new(stage, self.path)
            else:
                os.replace(stage, self.path)
            return self.path
