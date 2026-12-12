"""Exercise real CLI failure paths without adding test switches to production."""
from pathlib import Path
import os
import sys

import fitz
from playwright.async_api import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "epub_to_pdf"))
import epub2pdf_advanced as advanced

fault = sys.argv.pop(1)
goto, pdf, save = Page.goto, Page.pdf, fitz.Document.save
doc_open, replace = fitz.open, os.replace


async def load_page(self, url, **kw):
    if url.endswith("/A.xhtml"):
        if fault == "abort":
            raise OSError("test load interrupted")
        if fault == "error-page":
            return await goto(self, "about:blank")
    return await goto(self, url, **kw)


async def print_page(self, *args, **kw):
    if fault == "render" and self.url.endswith("/A.xhtml"):
        raise OSError("test render interrupted")
    return await pdf(self, *args, **kw)


def save_pages(self, *args, **kw):
    if fault == "merge":
        raise OSError("test merge interrupted")
    if fault == "order":
        self.select(list(reversed(range(len(self)))))
    return save(self, *args, **kw)


def reopen(*args, **kw):
    doc = doc_open(*args, **kw)
    if fault == "readback" and len(doc) > 1:
        doc.close()
        raise OSError("test readback interrupted")
    return doc


def submit(src, dest, *args, **kw):
    if fault == "commit" and str(dest).endswith(".pdf"):
        raise PermissionError("test commit interrupted")
    return replace(src, dest, *args, **kw)


Page.goto, Page.pdf, fitz.Document.save = load_page, print_page, save_pages
fitz.open, os.replace = reopen, submit
if fault == "commit":
    def fail_commit(*args, **kwargs):
        raise PermissionError("test commit interrupted")

    advanced.Target.commit = fail_commit
advanced.main()
