"""Test wrapper for the real read-only adapter. No command, output or session text is saved."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.claude_result import inspect_event, reply


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    status = inspect_event(event, os.environ.get("EXOCORTEX_HOME"))
    kind = event.get("hook_event_name")
    if status is not None:
        response = event.get("tool_response")
        empty = isinstance(response, dict) and response.get("stdout") == ""
        info = {"status": status, "kind": kind, "empty": empty}
        with Path(os.environ["EXO_FIXTURE_HOOK"]).open("a", encoding="utf-8") as trace:
            trace.write(json.dumps(info) + "\n")
    sys.stdout.buffer.write(json.dumps(reply(kind, status), ensure_ascii=False).encode("utf-8") + b"\n")


if __name__ == "__main__":
    main()
