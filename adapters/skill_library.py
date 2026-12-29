"""Local offline skill library CLI. Writes require a reviewed preview."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from exo.protocol import emit
from exo.skill_library import run


if __name__ == "__main__":
    result = run(sys.argv[1:])
    emit(result, 0 if result["ok"] else 1)
