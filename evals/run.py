"""Run offline checks without calling a model, client CLI or publishing to a real profile."""
import os
from pathlib import Path
import subprocess
import sys

from support import CLEANUP_PY, EPUB_PY, PHOTO_PY, ROOT, TEST_DIR


def interpreter(module):
    if os.name == "nt" and module.name.startswith("test_cleanup_"):
        return CLEANUP_PY
    return PHOTO_PY if module.name == "test_photo.py" else EPUB_PY


def main():
    required = [EPUB_PY, PHOTO_PY]
    if os.name == "nt":
        required.append(CLEANUP_PY)
    for python in required:
        if not python.is_file():
            sys.exit(f"Missing {python.relative_to(ROOT)}. Prepare the corresponding tool environment first.")
    TEST_DIR.mkdir(exist_ok=True, parents=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               TMP=str(TEST_DIR), TEMP=str(TEST_DIR), TMPDIR=str(TEST_DIR))
    for key in ("PYTHONPATH", "PYTHONHOME", "EXOCORTEX_HOME", "EXOCORTEX_STATE_DIR",
                "EXOCORTEX_SKILL_SOURCE", "EXOCORTEX_SKILL_LIBRARY", "EXOCORTEX_MEMORY_DIR",
                "EXOCORTEX_TEST_MODE"):
        env.pop(key, None)
    modules = sorted(Path(__file__).parent.glob("test_*.py"),
                     key=lambda path: (path.name != "test_isolation.py", path.name))
    if not modules:
        sys.exit("No test modules found")
    for module in modules:
        python = interpreter(module)
        print(f"== {module.name} ==", flush=True)
        code = subprocess.call([python, "-B", "-m", "unittest", "discover", "-s", "evals",
                                "-p", module.name], cwd=ROOT, env=env)
        if code:
            return code
    print("== existing sheet tests ==", flush=True)
    return subprocess.call([PHOTO_PY, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                            "tools/id_photo/tests/test_sheet.py"], cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main())
