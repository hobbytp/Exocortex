"""Read-only Claude Code post-tool hook for Exocortex's application skills."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from exo.protocol import CLEANUP, check_result, cleanup_action, request_id
from exo.release import MEMORY_SKILLS, SKILLS, verify_installed


def launcher_in(command, cwd):
    """Use the call Claude sent to Bash, never a path or id claimed in its reply."""
    args = shlex.split(command)
    for index, token in enumerate(args):
        if os.name == "nt":
            token = re.sub(r"^/([a-zA-Z])/", r"\1:/", token)
        script = Path(token)
        if script.name != "launch.py" or script.parent.name not in SKILLS:
            continue
        if not script.is_absolute():
            script = Path(cwd) / script
        argv = args[index + 1:]
        if any(arg.split("=", 1)[0] in ("--value-stdin", "--value-sha256") for arg in argv):
            # shlex alone would accept an echo of the invocation or a shell pipeline.
            if (not re.fullmatch(r"(?i)python(?:3(?:\.\d+)?)?(?:\.exe)?", Path(args[0]).name)
                    or args[1:index] not in (["-IB"], ["-IB", "-X", "utf8"])
                    or re.search(r"[;&|<>()\x60$\r\n]", command)):
                raise ValueError("ambiguous streamed write")
        uid = request_id(argv)
        action = cleanup_action(argv, uid) if script.parent.name == CLEANUP else None
        return script.parent, uid, action, argv
    return None


def inspect_event(event, root):
    """Return a verified status, 'unconfirmed', or None for an unrelated command."""
    if event.get("tool_name") != "Bash":
        return None
    command = event.get("tool_input", {}).get("command", "")
    if "launch.py" not in command or "--run-id" not in command:
        return None
    try:
        cwd = Path(event.get("cwd", os.getcwd()))
        call = launcher_in(command, cwd)
        if call is None:
            return None
        folder, expected, action, argv = call
        if event.get("hook_event_name") == "PostToolUse" and isinstance(event.get("tool_response"), dict):
            result = event["tool_response"]
            if result.get("interrupted"):
                return "unconfirmed"
            code, raw = result.get("exitCode", 0), result["stdout"]
        else:
            failure = event.get("error", event.get("tool_response", ""))
            match = re.match(r"(?:Error:\s*)?Exit code (\d+)\s*", failure)
            if not match or event.get("is_interrupt"):
                return "unconfirmed"
            code, raw = int(match[1]), failure[match.end():]
        installation = None if code == 1 else verify_installed(Path(root), folder.name, folder)
        msg = check_result(expected, code, raw, installation=installation, tool=folder.name, action=action,
                           argv=argv, home=root, cwd=cwd)
        if code != 1 and msg["effective_args"]["tool"] != folder.name:
            return "unconfirmed"
        if folder.name in MEMORY_SKILLS and code == 0:
            return "memory"
        if folder.name == CLEANUP and code != 1:
            if action == "analyze":
                return "analysis" if code == 0 else "analysis_limited"
            return "preview" if code == 0 else "preview_limited"
        return msg["status"]
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        return "unconfirmed"


def reply(kind, status):
    """Keep the original tool result visible. Never authorize a command or retry it."""
    if status is None:
        return {}
    if status == "unconfirmed":
        note = ("Exocortex 无法将本次请求与返回结果核对一致，工具给出的成功状态不可信。"
                "停止本次操作，勿重新执行、覆盖、交付或链接文件。请将下面的核验结论直接转告用户，"
                "不要转述未经确认的成功状态。\n"
                "结果待核实。本次响应未通过核验，即使已有文件，也无法确认是本次的正确成果。"
                "请先核对文件，避免重复运行时覆盖已有内容。")
        if kind == "PostToolUse":
            return {"decision": "block", "reason": note}
    elif status == "memory":
        note = "经验查询或更新的标识、退出状态和版本已核对。请按实际结果说明范围和依据。"
    elif status in ("analysis", "analysis_limited"):
        coverage = "分析受限，请说明跳过和阻断原因。" if status == "analysis_limited" else "分析完成。"
        note = coverage + "分别说明可用空间、目录占用和安装包估算，勿相加。本次未删除文件，勿代为清理。"
    elif status in ("preview", "preview_limited"):
        coverage = "预览范围不完整，请说明跳过原因。" if status == "preview_limited" else "预览已完成。"
        note = coverage + "只报告候选量。未删除文件，请用户在本机双击工具自行确认，勿代为执行。"
    elif status == "failed":
        note = "本次工具调用失败。请解释具体原因，不交付文件。"
    elif status == "limited":
        note = "本次已经核实为受限交付。请给出实际文件并说明请求数、实排数和差额。"
    else:
        note = "本次调用标识、退出状态、安装版本和文件摘要已核对。"
    return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": note}}


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    decision = inspect_event(event, os.environ.get("EXOCORTEX_HOME"))
    payload = reply(event.get("hook_event_name"), decision)
    sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")


if __name__ == "__main__":
    main()
