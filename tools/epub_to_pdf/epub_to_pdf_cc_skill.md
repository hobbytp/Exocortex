# EPUB to PDF Conversion - Technical Overview

## Core Principle
EPUB is essentially a **zipped website** (HTML + CSS + images). The optimal conversion strategy is to **execute the web content in a real browser engine** rather than attempting to parse and translate HTML/CSS manually.

## Why Browser-Based Rendering?
- **Problem with static parsers** (PyMuPDF/fitz): Cannot execute JavaScript → math formulas (MathJax) fail; limited CSS support → code blocks overflow
- **Solution**: Use Chromium browser engine to render pages as they would appear on the web, then capture as PDF

## Technical Architecture

### Dependencies
```python
lxml           # strict container, package and spine parsing
playwright     # Headless browser automation
pymupdf        # PDF merging
```

### Implementation Flow

1. **Extract & Parse Structure**
   ```
   EPUB → Validate archive paths → First container rootfile → OPF manifest and spine
   ```

2. **Dynamic Enhancement**
   ```python
   Load each original local document and verify the navigation.
   Add MathJax to the live DOM when needed. Layout fidelity is best effort.
   ```

3. **Browser Rendering**
   ```python
   Launch Chromium (headless)
   For each HTML in order:
     - page.goto(html_uri)
     - Check document URL and browser load status
     - Wait for MathJax.typesetPromise() (formulas render)
     - page.pdf(width=1000px, output=fragment_N.pdf)
   ```

4. **Consolidation**
   ```python
   Merge all spans → Reopen and compare each page → Publish a verified PDF
   ```

## Key Technical Points

| Aspect | Implementation |
|--------|---------------|
| **Formula Rendering** | MathJax script execution in live JS engine |
| **Layout Control** | `page.pdf(width='1000px')` → browser calculates layout |
| **Reading Order** | Follow every position in the first declared package's spine |
| **Performance** | ~2-5 seconds per HTML page (JS execution overhead) |

## Command Interface
```bash
epub2pdf_advanced.py <epub_file> [-o <output.pdf>] [--width <dimension>] [--overwrite]
```

The direct CLI defaults to 800px. The skill passes 1000px by default.
An existing independent target requires explicit `--overwrite` for this invocation.
Input aliases are always refused. Check the process exit code before linking a result.

## Critical Success Factor
The entire solution hinges on **delegating rendering to the browser**, which has a mature CSS engine and JavaScript runtime. This is fundamentally different from "translating" HTML→PDF, which is what traditional converters attempt.

## Installation Steps
```bash
# 1. Create virtual environment with uv
uv venv .venv
source .venv/Scripts/activate  # Git Bash

# 2. Install Python dependencies
uv pip install -r requirements.txt

# 3. Install Chromium browser
uv run playwright install chromium
```

## Usage Examples

### Basic Conversion
```bash
uv run epub2pdf_advanced.py "book.epub"
```

### Custom Output & Width
```bash
uv run epub2pdf_advanced.py "technical_book.epub" -o "output.pdf" --width 1200px
```

### When to Use Advanced vs. Legacy Mode

**Use Advanced Mode (`epub2pdf_advanced.py`)** when:
- ✅ EPUB contains math formulas (MathML, LaTeX)
- ✅ EPUB has complex code blocks with syntax highlighting
- ✅ EPUB uses modern CSS layouts (flexbox, grid)
- ✅ Quality > Speed

**Use Legacy Mode (`epub2pdf.py`)** when:
- ✅ Simple text-only EPUB
- ✅ Speed is critical
- ✅ No browser installation available
