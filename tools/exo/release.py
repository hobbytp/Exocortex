"""Build the reviewed local packages. Only the standard library is needed."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat

from .protocol import CLEANUP

MEMORY_SKILLS = ("exo-learn", "exo-recall", "exo-review", "exo-improve")
WIKI = "exo-wiki"
LIBRARY = "exo-skill"
SKILLS = {"epub-to-pdf": "epub_to_pdf", "id-photo-sheet": "id_photo",
          CLEANUP: "windows_disk_cleanup",
          **dict.fromkeys(MEMORY_SKILLS, "epub_to_pdf")}
OPT_IN = {WIKI, LIBRARY}
PACKAGES = SKILLS.keys() | OPT_IN
HOSTS = ("codex", "claude", "dsh")
CLAUDE_EPUB = b"allowed-tools: Read, Write, Bash(python:*, uv:*, playwright:*)"
PACKAGE_FILES = {"SKILL.md", "launch.py"}


def digest_files(contents: dict[str, bytes]) -> str:
    result = hashlib.sha256()
    for name in sorted(contents, key=lambda path: path.encode("utf-8")):
        for part in (name.encode("utf-8"), contents[name]):
            result.update(len(part).to_bytes(8, "big"))
            result.update(part)
    return result.hexdigest()


def check_plain(path: Path):
    info = path.lstat()
    if (getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        raise ValueError(f"links or special files are not part of a release: {path.name}")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise ValueError(f"external hard links are not supported: {path.name}")


def tree(path: Path, *, code_only=False):
    """Enumerate and validate the actual tree, including files unknown at preview time."""
    check_plain(path)
    files = {}
    for entry in path.iterdir():
        if code_only and entry.name in {".venv", "__pycache__", ".pytest_cache", ".git"}:
            continue
        check_plain(entry)
        if entry.is_dir():
            for name, data in tree(entry, code_only=code_only).items():
                files[f"{entry.name}/{name}"] = data
        elif not code_only or entry.suffix == ".py":
            files[entry.name] = entry.read_bytes()
    return files


def tool_files(root: Path, name: str):
    tools = root / "tools"
    check_plain(tools)
    files = {}
    for module in ("run_tool.py", "target_snapshot.py"):
        check_plain(tools / module)
        files[f"tools/{module}"] = (tools / module).read_bytes()
    modules = ("exo",) if name in OPT_IN else ("exo", SKILLS[name])
    for sub in modules:
        for rel, content in tree(tools / sub, code_only=True).items():
            if rel.startswith("tests/") or rel in {"epub2pdf.py", "main.py", "src/processor.py",
                                                   "src/validator.py", "src/cli.py"}:
                continue
            files[f"tools/{sub}/{rel}"] = content
    return files


def validate_source(name, files):
    if set(files) != PACKAGE_FILES:
        raise ValueError("expected only SKILL.md and launch.py")
    text = files["SKILL.md"].decode("utf-8").replace("\r\n", "\n")
    # Use a strict, small, predictable subset of frontmatter for portable sources.
    pattern = rf"---\nname: {re.escape(name)}\ndescription: ([^\n]+)\n---\n(.+)"
    match = re.fullmatch(pattern, text, re.S)
    if not match or not match[1].strip() or not match[2].strip() or ": " in match[1]:
        raise ValueError(f"{name}: invalid name, description or host-specific frontmatter")
    links = re.findall(r"\]\(([^)]*)\)", text)
    if not links or any(link != "launch.py" for link in links):
        raise ValueError("missing resource or reference outside package")
    launcher = files["launch.py"].decode("utf-8")
    compile(launcher, "launch.py", "exec")
    if f'launch("{name}",' not in launcher:
        raise ValueError("launcher is for another skill")
    for value in (text, launcher):
        if re.search(r"(?i)([A-Z]:[\\/]|/Users/|/home/|(?:api[_-]?key|password|secret)\s*[:=]|"
                     r"-----BEGIN [A-Z ]*PRIVATE KEY-----)", value):
            raise ValueError("private paths or credentials cannot be deployed")


@dataclass(frozen=True)
class Package:
    files: dict[str, bytes]
    source_digest: str
    rendered_digest: str
    tool_version: str

    def versions(self):
        return dict(source_digest=self.source_digest, rendered_digest=self.rendered_digest,
                    tool_version=self.tool_version)


def build(root: Path, name: str, host: str) -> Package:
    if name not in PACKAGES or host not in HOSTS or (name in OPT_IN and host != "codex"):
        raise ValueError("unknown application skill or host")
    check_plain(root / "skills")
    base = tree(root / "skills" / name)
    validate_source(name, base)
    rendered = base.copy()
    if host == "claude" and name == "epub-to-pdf":
        source = base["SKILL.md"]
        newline = b"\r\n" if source.startswith(b"---\r\n") else b"\n"
        separator = newline + b"---" + newline
        rendered["SKILL.md"] = source.replace(separator, newline + CLAUDE_EPUB + separator, 1)
    return Package(rendered, digest_files(base), digest_files(rendered),
                   digest_files(tool_files(root, name)))

def location_id(path):
    info = path.stat()
    if not info.st_ino:
        raise ValueError(f"no stable identity for {path}")
    return [info.st_dev, info.st_ino]


def local_state(root):
    path = Path(os.environ.get("EXOCORTEX_STATE_DIR", root / ".exo-local" / "state"))
    if not path.is_absolute():
        raise ValueError("EXOCORTEX_STATE_DIR must be absolute")
    return path.resolve()


def active_entries(state):
    from .protocol import strict_json
    path = state / "active.json"
    if not path.exists():
        return {}
    check_plain(path)
    return strict_json(path.read_text(encoding="utf-8"))


def active_entry(state, folder):
    return active_entries(state).get(str(folder.resolve()))

def verify_installed(root, name, folder):
    """Check the physical package and local code against the external active release."""
    root = root.resolve(strict=True)
    folder = folder.resolve(strict=True)
    if name == WIKI:
        from .wiki_paths import wiki_state
        state = wiki_state(root)
    else:
        state = local_state(root)
    entry = active_entry(state, folder)
    if not entry or entry["name"] != name or entry["path"] != str(folder):
        raise ValueError("no matching release, preview installation again")
    if name == WIKI and (entry["hosts"] != ["codex"] or not entry.get("wiki")):
        raise ValueError("missing Codex lab binding")
    if name == LIBRARY:
        from .skill_library import library_binding
        if (entry["hosts"] != ["codex"] or
                entry.get("skill_library") != library_binding(os.environ.get("EXOCORTEX_SKILL_LIBRARY"))):
            raise ValueError("skill library binding changed")
    if "memory" in entry:
        from .storage import memory_binding, separate_store
        selected = os.environ.get("EXOCORTEX_MEMORY_DIR")
        if not selected or memory_binding(separate_store(root, Path(selected))) != entry["memory"]:
            raise ValueError("EXOCORTEX_MEMORY_DIR is missing or changed, preview again")
    if (location_id(folder) != entry["identity"]
            or location_id(folder.parent) != entry["directory_id"]
            or any(Path(loc).resolve() != folder.parent for loc in entry["aliases"])):
        raise ValueError("installation redirected, preview again")
    actual = digest_files(tree(folder))
    if actual != entry["rendered_digest"]:
        raise ValueError("installed package changed, preview again")
    for host in entry["hosts"]:
        expected = build(root, name, host)
        if any(entry[key] != value for key, value in expected.versions().items()):
            raise ValueError("skill source or tool version changed, preview again")
    return dict(skill_source=str(folder), source_digest=entry["source_digest"],
                rendered_digest=actual, tool_version=entry["tool_version"])
