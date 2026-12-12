"""Collect client event timestamps in memory. Never persist the client stream."""
from datetime import datetime, timezone
import subprocess
import threading


def collect(cmd, *, cwd, env, timeout):
    """Record receipt times for JSONL events, draining stderr independently."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    events, diagnostics = [], []

    def read_events():
        with proc.stdout:
            for line in proc.stdout:
                timestamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                events.append((timestamp, line.decode("utf-8", errors="replace")))

    def read_diagnostics():
        with proc.stderr:
            for line in proc.stderr:
                diagnostics.append(line.decode("utf-8", errors="replace"))

    readers = [threading.Thread(target=f, daemon=True) for f in (read_events, read_diagnostics)]
    for reader in readers:
        reader.start()
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code = 124
    for reader in readers:
        reader.join(timeout=2)
        if reader.is_alive():
            code = 124
    # Some wrappers can keep a pipe open after timeout. Return a fixed snapshot.
    return code, events.copy(), "".join(diagnostics)
