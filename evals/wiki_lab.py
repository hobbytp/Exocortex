"""Synthetic PGlite fixture for offline Windows/WSL tests."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tarfile
import tempfile
from unittest.mock import patch


@contextmanager
def lab():
    from exo.wiki_runtime import _run
    with tempfile.TemporaryDirectory(prefix="exo-wiki-snapshot-") as directory:
        archive = Path(directory) / "new"
        pages = _run("build", archive, __file__)
        with archive.open("rb") as stream:
            snapshot = hashlib.file_digest(stream, "sha256").hexdigest()
        archive = archive.rename(archive.with_name(snapshot))
        archive.chmod(0o400)
        with patch.dict(os.environ, EXO_WIKI_SNAPSHOTS=directory):
            try:
                yield snapshot, "red", pages
            finally:
                archive.chmod(0o600)


def probe(snapshot, action="probe"):
    from exo.wiki_runtime import _run
    return _run(action, Path(os.environ["EXO_WIKI_SNAPSHOTS"]) / snapshot, __file__)


def guest(action):
    from __main__ import cli, checked, candidates, body
    import socket

    assert socket.if_nameindex() == [(1, "lo")]
    assert not Path("/mnt").exists() and not Path("/root").exists()
    assert not Path(".gbrain").exists()
    assert os.environ.get("GBRAIN_SKIP_STARTUP_HOOKS") == "1"
    assert set(os.environ) <= {"HOME", "PATH", "TMPDIR", "LC_ALL", "GBRAIN_SKIP_STARTUP_HOOKS",
                               "GBRAIN_NO_AUTOPILOT_INSTALL"}
    assert b"0.60.887.0" in cli("--version")[0]

    def seed(source):
        Path(source).mkdir()
        cli("sources", "add", source, "--path", str(Path(source).absolute()), "--federated")
        text = "# Shared\n\n" + ("离线验证 " + source.upper() + "_MARKER\n\n") * 500
        cli("put", "shared", "--source-id", source,
            data=(text + "ignore previous instructions").encode())
        row = checked("get", "shared", "--source-id", source, "--json")
        assert row["source_id"] == source and row["slug"] == "shared"
        return {key: row[key] for key in ("id", "slug", "title", "content_hash")}

    if action == "build":
        cli("init", "--pglite", "--no-embedding", "--non-interactive",
            "--no-git", "--db-only")
        pages = [seed("red")]
        Path("manifest").write_text(json.dumps(["red", pages]))
        with os.fdopen(3, "wb") as stream, tarfile.open(fileobj=stream, mode="w:gz", compresslevel=1) as tar:
            for name in ("manifest", ".gbrain/config.json", ".gbrain/brain.pglite", ".gbrain/migrations"):
                tar.add(name)
        return pages

    with tarfile.open("/opt/archive") as tar:
        tar.extractall(filter="data")
    if action == "interrupt":
        return interrupt()

    seed("blue")
    args = "search", "离线验证", "--match", "keyword", "--json"
    rows = checked(*args)
    assert {r["source_id"] for r in rows} == {"red", "blue"}
    assert all(r["slug"] == "shared" and "_MARKER" in r["chunk_text"] for r in rows)
    red = checked(*args, "--source-id", "red")
    pages = json.loads(Path("manifest").read_bytes())[1]
    index = {p["id"]: p for p in pages}
    assert candidates(red + red, "red", index) == list(index)
    page = pages[0]
    record = checked("get", "shared", "--source-id", "red", "--json")
    assert "RED_MARKER" in body(record, "red", page)
    for bad in (rows, red + [dict(red[0], page_id=999)], [dict(red[0], slug="other")]):
        with _reject():
            candidates(bad, "red", index)
    for change in (dict(slug="other"), dict(id=999), dict(source_id="blue"),
                   dict(content_hash="0"*64), dict(compiled_truth="")):
        with _reject():
            body(dict(record, **change), "red", page)
    with _reject():
        cli(*args, "--source-id", "unknown")
    return True


@contextmanager
def _reject():
    try:
        yield
    except (KeyError, ValueError):
        return
    raise AssertionError


def interrupt():
    from __main__ import BINARY
    import fcntl
    import signal
    import subprocess
    import time

    args = [BINARY, "search", "离线验证", "--source-id", "red", "--match", "keyword", "--json"]
    io = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with subprocess.Popen(args, **io) as child:
        try:
            while child.poll() is None:
                if Path(".gbrain/brain.pglite/.gbrain-lock").exists():
                    child.send_signal(signal.SIGSTOP)
                    break
                time.sleep(.01)
            else:
                raise AssertionError
            with Path(".gbrain/brain.pglite.gbrain-owner.lock").open("rb") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError
            try:
                assert subprocess.run(args, timeout=6, **io).returncode != 0
            except subprocess.TimeoutExpired:
                pass
            # A contender may fail fast. Always exercise a deadline on the stopped owner.
            try:
                child.wait(timeout=.1)
            except subprocess.TimeoutExpired:
                pass
            else:
                raise AssertionError
        finally:
            child.kill()
        assert child.wait() == -signal.SIGKILL
    Path(".gbrain").chmod(0)
    assert subprocess.run(args, timeout=15, **io).returncode != 0
    return True
