"""Bridge between a loaded package, its pinned tool environment and the caller."""
import os
from pathlib import Path
import subprocess
import sys

from .protocol import CLEANUP, Unconfirmed, check_result, cleanup_action, emit, failure, request_id, write_message
from .release import OPT_IN, SKILLS, WIKI, verify_installed
from .storage import child


def deliver_wiki(msg, records=None, digest=None):
    try:
        write_message(msg)
        sys.stdout.buffer.flush()
        if msg["exit_code"] == 0 and msg["effective_args"]["action"] == "search":
            with child(records, msg["run_id"] + ".ok").open("x", encoding="ascii") as delivered:
                delivered.write(digest)
    except (Exception, KeyboardInterrupt):
        # Output may be partial. Never append another response.
        raise SystemExit(1) from None
    raise SystemExit(msg["exit_code"])


def launch(name, folder, argv):
    sys.stderr.reconfigure(encoding="utf-8")
    expected = None
    metadata = {}
    try:
        expected = request_id(argv)
        action = cleanup_action(argv, expected) if name == CLEANUP else None
        root = Path(os.environ["EXOCORTEX_HOME"]).resolve(strict=True)
        metadata = verify_installed(root, name, folder)
        py = Path(sys.executable)
        if name not in OPT_IN:
            env_path = root / "tools" / SKILLS[name] / ".venv"
            py = env_path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not py.is_file():
            raise ValueError(f"{name}: uv environment is missing")
        cmd = [str(py), "-IB", "-X", "utf8", str(root / "tools" / "run_tool.py"), name, *argv]
        env = dict(os.environ, EXOCORTEX_SKILL_SOURCE=str(folder))
        # Preserve the caller's working directory. Only the worker changes to the tool root.
        proc = subprocess.run(cmd, env=env, capture_output=True)
    except (OSError, KeyError, TypeError, ValueError, SyntaxError) as exc:
        if name == WIKI:
            from .wiki import denied
            deliver_wiki(denied(expected))
        msg = failure(f"check installation and preview again: {exc}", run_id=expected, stage="launch")
        msg.update(metadata)
        emit(msg, 1)

    try:
        msg = check_result(expected, proc.returncode, proc.stdout.decode("utf-8"),
                           installation=metadata, tool=name, action=action, argv=argv, home=root,
                           wiki_delivery=deliver_wiki)
        if proc.returncode != 1 and msg["effective_args"]["tool"] != name:
            raise Unconfirmed("结果待核实，工具不匹配。")
    except (Unconfirmed, UnicodeError):
        if name == WIKI:
            from .wiki import denied
            deliver_wiki(denied(expected))
        # No trustworthy result. A file may already have been committed.
        sys.exit("结果待核实，请勿交付或自动重试覆盖。")
    # Hosts can merge both output streams. The verified JSON already includes
    # the failure stage and reason, so keep the host response unambiguous.
    emit(msg, proc.returncode)
