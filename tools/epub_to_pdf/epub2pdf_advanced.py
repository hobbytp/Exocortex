"""Render and verify every position in the default EPUB reading order."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import unquote

import fitz
from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from exo.files import Target, sha256, staged_file
from exo.protocol import emit
from package_reader import ConversionError, extract, reading_order


MATHJAX_CDN = "https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"


def parse_opf(epub_root):
    """Keep the original path-only helper for the offline research probe."""
    return [item.path for item in reading_order(Path(epub_root))]


def css_width(value: str) -> str:
    if re.fullmatch(r"[0-9]+", value):
        value += "px"
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?:px|in|mm|cm)", value)
    if not match or not 0 < float(match[1]) < float("inf"):
        raise ValueError("width must be positive (px, mm, cm or in)")
    return value


async def _check_document(page, url):
    if unquote(page.url) != unquote(url):
        raise ValueError("unexpected redirect or browser error page")
    valid = await page.evaluate("""() => document.documentURI === location.href
        && !document.querySelector('parsererror') && !!document.documentElement""")
    if not valid:
        raise ValueError("document did not load or contains an XML parsing error")


async def _typeset(page):
    # Do not rewrite the XHTML on disk. Math layout is best effort, chapter loading isn't.
    await page.evaluate("""async (cdn) => {
        const enhance = async () => {
            if (![...document.scripts].some(s => /mathjax/i.test(s.src))) {
                const script = document.createElementNS('http://www.w3.org/1999/xhtml', 'script');
                script.src = cdn;
                await new Promise(resolve => {
                    script.onload = script.onerror = resolve;
                    (document.head || document.documentElement).appendChild(script);
                });
            }
            if (window.MathJax?.typesetPromise) await window.MathJax.typesetPromise();
        };
        await Promise.race([enhance().catch(() => {}), new Promise(r => setTimeout(r, 3000))]);
    }""", MATHJAX_CDN)


async def html_to_pdf_playwright(browser, html_paths, temp_dir, width="800px"):
    pdf_files = []
    total = len(html_paths)
    for index, path in enumerate(html_paths, 1):
        stage = "load"
        page = await browser.new_page()
        try:
            url = path.as_uri()
            response = await page.goto(url, wait_until="load")
            if response is not None and not response.ok:
                raise ValueError(f"browser returned {response.status}")
            await _check_document(page, url)
            await _typeset(page)
            await _check_document(page, url)
            stage = "render"
            fragment = temp_dir / f"part-{index:06}.pdf"
            await page.pdf(path=str(fragment), width=width, print_background=True,
                           margin={s: "20px" for s in ("top", "bottom", "left", "right")})
            await _check_document(page, url)
            with fitz.open(fragment) as doc:
                if not doc.is_pdf or not len(doc):
                    raise ValueError("empty fragment")
            pdf_files.append(fragment)
        except Exception as exc:
            raise ConversionError(stage, f"{path.name}: {exc}", index, total) from exc
        finally:
            await page.close()
    return pdf_files


def _fingerprint(page):
    # Document object numbers change in a merge. Compare actual page pixels and text.
    digest = hashlib.sha256(page.get_pixmap(alpha=False).samples)
    digest.update(str(page.rect).encode())
    digest.update(page.get_text().encode())
    return digest.digest()


def merge_pdfs(pdf_files, output_path):
    """Record one distinct span per original item and compare every page after save."""
    spans, expected = [], []
    total = len(pdf_files)
    if not total:
        raise ConversionError("merge", "no fragments")
    with fitz.open() as combined:
        for index, part in enumerate(pdf_files, 1):
            try:
                with fitz.open(part) as fragment:
                    if not fragment.is_pdf or not len(fragment):
                        raise ValueError("empty PDF fragment")
                    first = len(expected) + 1
                    expected.extend(_fingerprint(p) for p in fragment)
                    combined.insert_pdf(fragment)
                    spans.append({"position": index, "first_page": first, "last_page": len(expected)})
            except Exception as exc:
                raise ConversionError("merge", str(exc), index, total) from exc
        try:
            combined.save(output_path)
        except Exception as exc:
            raise ConversionError("merge", str(exc), total=total) from exc

    try:
        with fitz.open(output_path) as result:
            if not result.is_pdf or len(result) != len(expected):
                raise ValueError("page count changed")
            for span in spans:
                for n in range(span["first_page"] - 1, span["last_page"]):
                    if _fingerprint(result[n]) != expected[n]:
                        raise ConversionError("verify", f"page {n + 1} differs from fragment",
                                              span["position"], total)
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError("verify", str(exc), total=total) from exc
    return spans


async def convert(source: Path, output: Path, width: str, overwrite: bool):
    stage, total = "input", None
    try:
        width = css_width(width)
        target = Target(source, output, overwrite=overwrite)
        target.require_full()
        with staged_file(target.path) as temp:
            with tempfile.TemporaryDirectory(prefix="exo-book-") as folder:
                work = Path(folder).resolve()
                root = work / "publication"
                root.mkdir()
                stage = "parse"
                extract(target.source, root)
                sequence = reading_order(root)
                total = len(sequence)
                stage = "load"
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch()
                    try:
                        parts = await html_to_pdf_playwright(
                            browser, [r.path for r in sequence], work, width=width)
                    finally:
                        await browser.close()
                if len(parts) != total:
                    raise ConversionError("render", "incomplete fragment list", total=total)
                stage = "merge"
                spans = merge_pdfs(parts, temp)
                for span, item in zip(spans, sequence):
                    span.update(idref=item.idref, resource=item.path.relative_to(root).as_posix())
                stage = "verify"
                checks = {"expected": total, "completed": len(spans),
                          "pages": spans[-1]["last_page"], "items": spans, "sha256": sha256(temp)}
            stage = "commit"
            saved = target.commit(temp, checks["sha256"])
            return saved, checks
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(stage, str(exc), total=total) from exc


def main():
    parser = argparse.ArgumentParser(description="Convert the full EPUB spine to PDF with Chromium")
    parser.add_argument("epub_path", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="Default: input with .pdf suffix")
    parser.add_argument("--width", default="800px", help="Page width (default 800px, e.g. 1000 or 21cm)")
    parser.add_argument("--overwrite", action="store_true", help="Authorize replacement of this target only")
    parser.add_argument("--report-json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        output = args.output or args.epub_path.with_suffix(".pdf")
        saved, checks = asyncio.run(convert(args.epub_path, output, args.width, args.overwrite))
    except (OSError, ValueError) as exc:
        print(f"Conversion failed: {exc}", file=sys.stderr)
        if args.report_json:
            stage = getattr(exc, "stage", "input")
            pos, total = getattr(exc, "position", None), getattr(exc, "total", None)
            checks = {"stage": stage, "position": pos, "expected": total}
            if total is not None:
                done = pos - 1 if pos and stage in ("load", "render", "merge", "verify") else 0
                if stage == "commit":
                    done = total
                checks.update(completed=done, failed_position=pos,
                              unattempted=[n for n in range(done + 1, total + 1) if n != pos]
                              if pos else [])
            emit({"output": None, "checks": checks, "reason": str(exc)}, 1)
        raise SystemExit(1)
    if args.report_json:
        checks["summary"] = f"{checks['completed']}/{checks['expected']}"
        emit({"output": str(saved), "checks": checks, "reason": None}, 0)
    print(f"Verified {checks['completed']}/{checks['expected']} reading items, "
          f"{checks['pages']} pages. Saved combined PDF to {saved}")


if __name__ == "__main__":
    main()
