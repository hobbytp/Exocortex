"""Installed windows-disk-cleanup bootstrap. Use only the explicitly configured tool root."""
import json
import os
from pathlib import Path
import sys


if __name__ == "__main__":
    home = Path(os.environ.get("EXOCORTEX_HOME", ""))
    try:
        if not home.is_absolute() or not (home / "tools/exo/launcher.py").is_file():
            raise ValueError("EXOCORTEX_HOME is missing or invalid")
        sys.path.insert(0, str(home / "tools"))
        from exo.launcher import launch
    except (ValueError, OSError, ImportError, SyntaxError) as exc:
        pos = sys.argv.index("--run-id") + 1 if "--run-id" in sys.argv else len(sys.argv)
        print(json.dumps(dict(run_id=sys.argv[pos] if pos < len(sys.argv) else None,
                              status="failed", exit_code=1, output=None, reason=str(exc),
                              checks={"stage": "bootstrap"}, effective_args=None, applied_records=[],
                              skill_source=str(Path(__file__).resolve().parent), source_digest=None,
                              rendered_digest=None, tool_version=None)))
        raise SystemExit(1)
    launch("windows-disk-cleanup", Path(__file__).resolve().parent, sys.argv[1:])
