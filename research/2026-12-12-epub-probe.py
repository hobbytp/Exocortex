"""Offline research probe for the two Exocortex EPUB converters.

Run from the Exocortex root with the existing EPUB Python environment.
The basic path uses PyMuPDF and the advanced path uses headless Chromium.
The browser context stays offline. No external JavaScript is downloaded.
No user books are read. Only synthetic data in a temporary directory is used.
"""
import asyncio
import contextlib
import io
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import fitz
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "epub_to_pdf"))
import epub2pdf as basic
import epub2pdf_advanced as advanced

ORDER = ("C", "A", "B")  # Deliberately different from file order.
EXPECTED = [f"EXO_CHAPTER_{letter}" for letter in ORDER]


def fixture(folder, missing=False):
    epub = folder / "sample.epub"
    container = """<?xml version="1.0"?>
    <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
      <rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles>
    </container>"""
    items = "".join(f'<item id="{c}" href="{c}.xhtml" media-type="application/xhtml+xml"/>' for c in "ABC")
    refs = "".join(f'<itemref idref="{c}"/>' for c in ORDER)
    package = f"""<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
      <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
        <dc:identifier id="id">urn:example:exo</dc:identifier>
        <dc:title>Probe</dc:title><dc:language>en</dc:language>
        <meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>
      </metadata>
      <manifest>{items}<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/></manifest>
      <spine>{refs}</spine>
    </package>"""
    links = "".join(f'<li><a href="{c}.xhtml">{c}</a></li>' for c in ORDER)
    nav = f"""<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
    <head><title>Contents</title></head><body><nav epub:type="toc"><ol>{links}</ol></nav></body></html>"""
    with zipfile.ZipFile(epub, "w") as out:
        out.writestr("mimetype", "application/epub+zip")
        out.writestr("META-INF/container.xml", container)
        out.writestr("content.opf", package)
        out.writestr("nav.xhtml", nav)
        for letter in "ABC":
            if missing and letter == "A":
                continue
            out.writestr(f"{letter}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{letter}</title></head><body><p>EXO_CHAPTER_{letter}</p></body></html>')
    return epub


async def render_offline(sequence, folder, case):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--disable-background-networking"])
        try:
            context = await browser.new_context(offline=True, service_workers="block")

            async def only_local(route):
                url = route.request.url
                if not url.startswith("file:"):
                    await route.abort("blockedbyclient")
                    return
                if case in ("aborted", "failed") and url.endswith("/A.xhtml"):
                    await route.abort(case)
                    return
                await route.continue_()

            await context.route("**/*", only_local)
            parts = await advanced.html_to_pdf_playwright(context, sequence, folder)
            return parts, browser.version
        finally:
            await browser.close()


def inspect_pdf(file):
    if not file.exists():
        return []
    with fitz.open(file) as doc:
        return re.findall(r"EXO_CHAPTER_[ABC]", "\n".join(page.get_text() for page in doc))


async def run():
    print(json.dumps({"python": sys.version.split()[0], "pymupdf": fitz.VersionBind, "expected": EXPECTED}))
    for case in ("control", "missing", "aborted", "failed"):
        with tempfile.TemporaryDirectory(prefix="exo-probe-") as name:
            folder = Path(name)
            epub = fixture(folder, missing=case == "missing")
            if case in ("control", "missing"):
                target = folder / "basic.pdf"
                with contextlib.redirect_stdout(io.StringIO()):
                    success = basic.convert_epub_to_pdf(epub, target)
                found = inspect_pdf(target)
                print(json.dumps({"case": case, "path": "basic", "returned": success,
                                  "found": found, "complete": found == EXPECTED}))
            target = folder / "advanced.pdf"
            with zipfile.ZipFile(epub) as bundle:
                bundle.extractall(folder)  # Only the synthetic archive built above.
            log = io.StringIO()
            version, rejected = None, None
            try:
                with contextlib.redirect_stdout(log):
                    sequence = advanced.parse_opf(folder)
                    parts, version = await render_offline(sequence, folder, case)
                    if parts:
                        advanced.merge_pdfs(parts, target)
            except advanced.ConversionError as error:
                rejected = {"stage": error.stage, "position": error.position}
            found = inspect_pdf(target)
            print(json.dumps({"case": case, "path": "advanced_chromium", "version": version, "saved": target.exists(),
                              "rejected": rejected, "skipped": log.getvalue().count("Skipping missing"),
                              "render_errors": log.getvalue().count("Error rendering"),
                              "error_page_interrupt": "chrome-error://" in log.getvalue(),
                              "found": found, "complete": found == EXPECTED}))


if __name__ == "__main__":
    asyncio.run(run())
