"""CLI harness for A03/A04. Overrides only the in-process worker invocation."""
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_tool
from exo.files import sha256

fault = sys.argv.pop(1)
actual = run_tool.run_worker


def inject(argv):
    if fault not in {"missing", "unreadable", "old", "bad-json"}:
        cmd = list(map(str, argv))
        pos = next(i for i, arg in enumerate(cmd) if arg.endswith("epub2pdf_advanced.py"))
        cmd[pos:pos+1] = [str(Path(__file__).with_name("fault_epub.py")), fault]
        return actual(cmd)
    out = Path(argv[argv.index("-o") + 1])
    if fault == "old":
        out = Path(sys.argv[2]).with_suffix(".pdf")
    if fault == "unreadable":
        out.write_bytes(b"pretend this is a PDF")
    fake = {"output": str(out), "reason": None, "checks": {
        "expected": 1, "completed": 1, "pages": 1, "sha256": sha256(out) if out.exists() else "c"*64,
        "items": [{"position": 1, "first_page": 1, "last_page": 1, "idref": "A", "resource": "A.xhtml"}]}}
    return subprocess.CompletedProcess(argv, 0, "{" if fault == "bad-json" else json.dumps(fake), "")


run_tool.run_worker = inject
run_tool.main()
