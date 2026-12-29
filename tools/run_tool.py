"""Run a tool in its own uv environment. Publish only the inspected result."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from exo.files import Target, sha256, staged_file
from exo.protocol import (Arguments, CLEANUP, STATUS, check_counts, check_preview, cleanup_action, emit,
                          failure, request_id, strict_json)
from exo.release import LIBRARY, MEMORY_SKILLS, WIKI, verify_installed
from exo.scope import MemoryProblem


def parse_arguments(argv):
    parser = Arguments(allow_abbrev=False)
    parser.add_argument("tool", choices=["epub-to-pdf", "id-photo-sheet"])
    parser.add_argument("input", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--snapshot")
    parser.add_argument("--width")
    parser.add_argument("--copies", type=int)
    parser.add_argument("--margin-mm", type=float)
    parser.add_argument("--gap-mm", type=float)
    parser.add_argument("--cut-lines", action=argparse.BooleanOptionalAction)
    args = parser.parse_args(argv)
    if args.tool == "epub-to-pdf" and any(v is not None for v in
                                         (args.copies, args.margin_mm, args.gap_mm, args.cut_lines)):
        raise ValueError("invalid EPUB options")
    if args.tool == "id-photo-sheet" and args.width is not None:
        raise ValueError("width is not a sheet option")
    return args


def tool_environment(folder):
    env = TOOLS / folder / ".venv"
    py = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.is_file() or not env.samefile(sys.prefix):
        raise ValueError(f"{folder}: start with the tool's own uv environment")
    return py


def run_worker(argv):
    proc = subprocess.run(argv, cwd=TOOLS, capture_output=True)
    proc.stdout = proc.stdout.decode("utf-8")
    proc.stderr = proc.stderr.decode("utf-8", errors="replace")
    return proc


def _epub(args, py):
    sys.path.insert(0, str(TOOLS / "epub_to_pdf"))
    from epub2pdf_advanced import css_width
    from exo.memory import epub_width
    raw, origin, args.references = epub_width(TOOLS.parent, args.width)
    width = css_width(raw)
    return (py, TOOLS / "epub_to_pdf" / "epub2pdf_advanced.py", ".pdf",
            ["--width", width], {"width": width, "width_source": origin})


def _photo(args, py):
    sys.path.insert(0, str(TOOLS / "id_photo"))
    from sheet_only import plan
    margin = 5.0 if args.margin_mm is None else args.margin_mm
    gap = 2.0 if args.gap_mm is None else args.gap_mm
    cut = args.cut_lines is not False
    args.layout = plan(args.copies, margin, gap, cut)
    opts = ["--margin-mm", str(margin), "--gap-mm", str(gap),
            "--cut-lines" if cut else "--no-cut-lines"]
    if args.copies is not None:
        opts.extend(["--copies", str(args.copies)])
    return (py, TOOLS / "id_photo" / "sheet_only.py", ".png", opts,
            dict(copies=args.copies, margin_mm=margin, gap_mm=gap, cut_lines=cut))


def verify_worker(args, source, stage, worker, checked):
    if worker.returncode not in (0, 3):
        raise ValueError("worker did not complete")
    if checked["output"] != str(stage) or not stage.is_file() or stage.is_symlink():
        raise ValueError("no new result at the private staging path")
    checks = checked["checks"]
    if checked["reason"] is None and worker.returncode == 3:
        raise ValueError("missing limitation reason")
    if sha256(stage) != checks["sha256"]:
        raise ValueError("staged result digest mismatch")
    check_counts(args.tool, worker.returncode, checks)
    if args.tool == "epub-to-pdf":
        import fitz
        with fitz.open(stage) as doc:
            if not doc.is_pdf or len(doc) != checks["pages"]:
                raise ValueError("invalid PDF page count")
            for page in doc:
                if page.rect.is_empty:
                    raise ValueError("invalid page dimensions")
    else:
        from sheet_only import read_photo, verify_png
        if any(checks.get(k) != v for k, v in args.layout.checks().items()):
            raise ValueError("worker layout differs from request")
        verify_png(stage, read_photo(source, args.layout.cut), args.layout)


def cleanup_preview(argv, msg):
    """This route only imports the scanner. No target, output or execution switches."""
    action = cleanup_action(argv[1:], msg["run_id"])
    phase = "environment"
    try:
        home = os.environ.get("EXOCORTEX_HOME")
        if not home or not Path(home).is_absolute() or not TOOLS.parent.samefile(home):
            raise ValueError()
        tool_environment("windows_disk_cleanup")
        installed = os.environ.get("EXOCORTEX_SKILL_SOURCE")
        if installed:
            phase = "installation"
            msg.update(verify_installed(TOOLS.parent, CLEANUP, Path(installed)))
        phase = "environment"
        from windows_disk_cleanup import scan
        if action == "analyze":
            from windows_disk_cleanup import nvidia, usage
            scanner = usage
            policy = dict(days=nvidia.DAYS, keep=nvidia.KEEP)
        else:
            scanner = scan
            policy = dict(days=7)
        phase = "scan"
        plan = scanner.collect()
        if installed:
            phase = "installation"
            verify_installed(TOOLS.parent, CLEANUP, Path(installed))
        phase = "verify"
        code = 3 if plan.limited else 0
        result = dict(msg, status=STATUS[code], exit_code=code, checks=plan.summary(),
                      reason=scanner.PARTIAL if plan.limited else None,
                      effective_args=dict(tool=CLEANUP, action=action, drive="C", **policy))
        check_preview(result, action)
        return result
    except Exception:
        # Do not expose paths from OS exceptions, even on a failed scan.
        reasons = {"environment": "请核对 EXOCORTEX_HOME 和清理工具的独立 uv 环境。",
                   "installation": "安装核验失败，请重新预览发布范围。",
                   "verify": "预览结果未通过核验。"}
        msg.update(reason=scan.FAILED if phase == "scan" else reasons[phase], checks={"stage": phase})
        return msg


def execute(argv):
    if argv[:1] == [LIBRARY]:
        from exo import skill_client
        return skill_client.execute(TOOLS.parent, argv[1:])
    if argv[:1] == [WIKI]:
        from exo import wiki
        return wiki.execute(TOOLS.parent, argv[1:])
    msg = failure("call not initialized")
    phase = "input"
    try:
        msg["run_id"] = request_id(argv)
        if argv[0] == CLEANUP:
            return cleanup_preview(argv, msg)
        if argv[0] in MEMORY_SKILLS:
            home = os.environ.get("EXOCORTEX_HOME")
            if not home or not Path(home).is_absolute() or not TOOLS.parent.samefile(home):
                raise ValueError("EXOCORTEX_HOME must be the selected absolute Exocortex root")
            tool_environment("epub_to_pdf")
            from exo.memory import execute as memory_call
            return memory_call(TOOLS.parent, argv, Arguments(allow_abbrev=False, add_help=False))
        args = parse_arguments(argv)
        if args.run_id != msg["run_id"]:
            raise ValueError("mismatched run_id")
        installed = os.environ.get("EXOCORTEX_SKILL_SOURCE")
        if installed:
            phase = "installation"
            msg.update(verify_installed(TOOLS.parent, args.tool, Path(installed)))
            phase = "input"
        if bool(args.snapshot) != args.overwrite:
            raise ValueError("existing outputs require --overwrite and this run's --snapshot together")
        source = args.input.absolute()
        epub = args.tool == "epub-to-pdf"
        output = args.output or (source.with_suffix(".pdf") if epub
                                 else source.with_name(source.stem + "-sheet.png"))
        if not epub and output.suffix.lower() != ".png":
            raise ValueError("output must be a PNG path")
        target = Target(source, output, overwrite=args.overwrite, approval=args.snapshot, run_id=args.run_id)
        phase = "environment"
        home = os.environ.get("EXOCORTEX_HOME")
        if not home or not Path(home).is_absolute() or not TOOLS.parent.samefile(home):
            raise ValueError("EXOCORTEX_HOME must be the selected absolute Exocortex root")
        python = tool_environment("epub_to_pdf" if epub else "id_photo")
        phase = "input"
        python, program, suffix, options, effective = (_epub if epub else _photo)(args, python)
        if epub or args.layout.placed == args.layout.requested:
            target.require_full()
        effective.update(tool=args.tool, input=str(source), output=str(target.path))
        msg["effective_args"] = effective
        if epub:
            msg["applied_records"] = args.references
        phase = "worker"
        with staged_file(target.path) as stage:
            # A unique private directory prevents an old output from satisfying this invocation.
            with tempfile.TemporaryDirectory(prefix=".exo-run-", dir=target.path.parent) as tmp:
                fresh = Path(tmp) / ("result" + suffix)
                command = [str(python), "-IB", "-X", "utf8", str(program), str(source), "-o", str(fresh),
                           "--report-json", *options]
                effective["argv"] = command
                proc = run_worker(command)
                if proc.stderr:
                    print(proc.stderr.rstrip(), file=sys.stderr)
                report = strict_json(proc.stdout)
                if proc.returncode == 1 and report.get("reason") and not report.get("output"):
                    msg.update(reason=report["reason"], checks=report["checks"])
                    return msg
                phase = "verify"
                verify_worker(args, source, fresh, proc, report)
                # Keep the target directory's inherited file permissions. Moving a file
                # out of a private Windows temporary directory can retain its private ACL.
                shutil.copyfile(fresh, stage)
            if installed:
                phase = "installation"
                verify_installed(TOOLS.parent, args.tool, Path(installed))
            phase = "commit"
            checks = report["checks"]
            saved = target.commit(stage, checks["sha256"], limited=proc.returncode == 3)
            msg.update(output=str(saved), checks=checks, reason=report["reason"],
                       status=STATUS[proc.returncode], exit_code=proc.returncode)
    except MemoryProblem as exc:
        msg.update(reason=str(exc), checks=dict(stage="memory", **exc.details))
    except Exception as exc:
        if isinstance(exc, ImportError):
            phase = "environment"
        msg.update(reason=f"{phase}: {exc}", checks={"stage": phase})
    return msg


def main():
    sys.stderr.reconfigure(encoding="utf-8")
    msg = execute(sys.argv[1:])
    if msg["exit_code"] == 1:
        print(msg["reason"], file=sys.stderr)
    emit(msg, msg["exit_code"])


if __name__ == "__main__":
    main()
