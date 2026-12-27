"""Bootstrap only from the host-selected installation."""
import json
import os
from pathlib import Path
import sys


if __name__ == "__main__":
    try:
        home = Path(os.environ["EXOCORTEX_HOME"])
        if not home.is_absolute() or not (home / "tools/exo/launcher.py").is_file():
            raise ValueError()
        sys.path.insert(0, str(home / "tools"))
        from exo.launcher import launch
        launch("exo-wiki", Path(__file__).resolve().parent, sys.argv[1:])
    except (Exception, KeyboardInterrupt):
        print(json.dumps(dict(run_id=None, status="failed", exit_code=1, output=None,
                              checks={"stage": "bootstrap"}, reason="未能核对 Wiki 安装。",
                              effective_args=None, applied_records=[], skill_source=None,
                              source_digest=None, rendered_digest=None, tool_version=None)))
        raise SystemExit(1)
