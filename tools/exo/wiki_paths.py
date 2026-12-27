"""Local paths for the offline Wiki host."""
import os
from pathlib import Path
import re

from .release import check_plain


def check_local(path: Path, *, wsl_input=False) -> None:
    """Reject remote roots before filesystem probes and links before descent."""
    if path.anchor and not path.is_absolute():
        raise ValueError("ambiguous Wiki path")
    path = path.absolute()
    parts = path.parts[1:]
    if any(p == ".." or p.casefold() == ".gbrain" for p in parts):
        raise ValueError("invalid or protected Wiki path")
    if os.name == "nt":
        import ctypes
        if wsl_input and path.drive.casefold() in (r"\\wsl.localhost\ubuntu", r"\\wsl$\ubuntu"):
            if not parts or parts[0].casefold() == "mnt":
                raise ValueError("use a native WSL directory or the Windows drive path")
        elif (not re.fullmatch("[A-Za-z]:", path.drive)
              or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6)):
            raise ValueError("Wiki requires a local drive")
        if any(":" in p or p.endswith((" ", ".")) or Path(p).is_reserved() for p in parts):
            raise ValueError("invalid Windows Wiki path")
    for component in (*reversed(path.parents), path):
        try:
            check_plain(component)
        except FileNotFoundError:
            break


def wiki_state(root: Path, state=None) -> Path:
    path = Path(os.environ.get("EXOCORTEX_STATE_DIR", root / ".exo-local" / "state")
                if state is None else state)
    if not path.is_absolute():
        raise ValueError("Wiki state must be absolute")
    check_local(path)
    return path.resolve()


def plain_directory(path: Path, label: str, *, wsl_input=False) -> Path:
    if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
        raise ValueError(f"{label} must be an absolute directory")
    directory = Path(path)
    check_local(directory, wsl_input=wsl_input)
    try:
        check_plain(directory)
    except FileNotFoundError:
        raise ValueError(f"{label} does not exist") from None
    if not directory.is_dir() or directory.resolve(strict=True) != directory:
        raise ValueError(f"{label} must be an existing canonical plain directory")
    return directory
