"""Resolve the default EPUB package without dropping any spine positions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from lxml import etree


class ConversionError(ValueError):
    def __init__(self, stage, detail, position=None, total=None):
        self.stage = stage
        self.position = position
        self.total = total
        where = f" {position}/{total}" if position is not None else ""
        super().__init__(f"{stage}{where}: {detail}")


@dataclass(frozen=True)
class Reading:
    idref: str
    path: Path


def _relative(raw, *, archive=False):
    if not raw or raw.startswith(("/", "\\")) or "\\" in raw or "\0" in raw:
        raise ValueError(f"invalid relative path {raw!r}")
    for part in raw.split("/"):
        if not archive and part in (".", ".."):
            continue
        if (not part or part.endswith((" ", ".")) or ":" in part
                or PureWindowsPath(part).is_reserved() or any(c in part for c in '<>"|?*')):
            raise ValueError(f"unsafe path {raw!r}")
    return Path(raw)


def extract(source: Path, root: Path):
    """Validate the whole archive before extracting anything into a new private root."""
    with ZipFile(source) as z:
        pending = []
        seen = set()
        for entry in z.infolist():
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("EPUB links are unsupported")
            path = root / _relative(entry.filename.rstrip("/"), archive=True)
            key = str(path).casefold()
            if key in seen or not path.resolve().is_relative_to(root):
                raise ValueError(f"ambiguous or external archive path: {entry.filename}")
            seen.add(key)
            if not entry.is_dir():
                pending.append((entry, path))
        for entry, path in pending:
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(entry) as reader, path.open("xb") as writer:
                shutil.copyfileobj(reader, writer)


def _xml(path: Path, expected: str):
    parser = etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=False, recover=False)
    node = etree.parse(str(path), parser).getroot()
    if etree.QName(node).localname != expected:
        raise ValueError(f"expected {expected} in {path.name}")
    return node


def _single(root, name):
    nodes = root.findall("{*}" + name)
    if len(nodes) != 1:
        raise ValueError(f"expected exactly one {name}")
    return nodes[0]


def _file(root: Path, base: Path, ref: str) -> Path:
    url = urlsplit(ref)
    if url.scheme or url.netloc or url.query or re.search(r"%(?![\da-fA-F]{2})", url.path):
        raise ValueError(f"invalid publication reference {ref!r}")
    relative = _relative(unquote(url.path, errors="strict"))
    path = (base / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"missing or external resource {ref!r}")
    return path


def reading_order(root: Path) -> list[Reading]:
    root = root.resolve(strict=True)
    container = _xml(root / "META-INF" / "container.xml", "container")
    roots = _single(container, "rootfiles").findall("{*}rootfile")
    if not roots:
        raise ValueError("no default rootfile")
    first = roots[0]
    if first.get("media-type") not in (None, "application/oebps-package+xml"):
        raise ValueError("invalid rootfile media-type")
    opf = _file(root, root, first.get("full-path", ""))
    package = _xml(opf, "package")
    manifest = _single(package, "manifest")
    refs = _single(package, "spine").findall("{*}itemref")
    if not refs:
        raise ValueError("empty spine")
    hrefs = {}
    for item in manifest.findall("{*}item"):
        hrefs.setdefault(item.get("id"), []).append(item.get("href"))
    order = []
    for index, node in enumerate(refs, 1):
        ident = node.get("idref")
        matches = hrefs.get(ident, [])
        try:
            if not ident or len(matches) != 1 or not matches[0]:
                raise ValueError("expected a unique manifest reference")
            path = _file(root, opf.parent, matches[0])
        except (OSError, ValueError) as exc:
            raise ConversionError("parse", f"idref={ident!r}: {exc}", index, len(refs)) from exc
        order.append(Reading(ident, path))
    return order
