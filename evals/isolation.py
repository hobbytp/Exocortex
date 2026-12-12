"""A24. Prepare and pin a fresh, synthetic memory directory outside the installed skills."""
import json
from pathlib import Path
import os
import sys
from unittest.mock import patch

from support import ROOT, TOOLS

sys.path.insert(0, str(TOOLS))
from exo.storage import memory_directory, test_identity


def test_environment(root: Path, state: Path, directory: Path):
    expected = test_identity(root, directory)
    if any(directory.iterdir()):
        raise ValueError("a new evaluation must start with an empty directory")
    state.mkdir(exist_ok=True, parents=True)
    with (state / "memory-test.json").open("x", encoding="utf-8") as stream:
        json.dump(expected, stream)
    env = dict(EXOCORTEX_HOME=str(root), EXOCORTEX_STATE_DIR=str(state),
               EXOCORTEX_TEST_MODE="1", EXOCORTEX_MEMORY_DIR=str(directory))
    with patch.dict(os.environ, env):
        memory_directory(root)
    return env


if __name__ == "__main__":
    lab = Path(sys.argv[1]).resolve(strict=True)
    if lab.parent != ROOT / ".exo-local" or not lab.name.startswith("preview-") or any(lab.iterdir()):
        sys.exit("expected a fresh .exo-local/preview-* directory")
    memory = lab / "memory"
    memory.mkdir()
    test_environment(ROOT, lab / "state", memory)
