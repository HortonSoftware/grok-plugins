#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Grok Build hook entry for security-guidance.

Three layers:
  1. Per-edit regex warnings (PostToolUse on file edits)
  2. End-of-turn model review of the turn diff (Stop)
  3. Agentic review + local key scan on git commit/push (PostToolUse shell)

Model calls go through the official `grok` CLI (SuperGrok sign-in). This
process never reads OAuth token files.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from _base import debug_log, write_hook_output, PROVENANCE_BANNER  # noqa: E402
from session_state import with_locked_state, load_state  # noqa: E402
import checks  # noqa: E402
import diffstate  # noqa: E402
import gitutil  # noqa: E402
import grok_cli  # noqa: E402
import key_scan  # noqa: E402
import review_api  # noqa: E402
import extensibility  # noqa: E402


def env_on(name, default="1") -> bool:
    return os.environ.get(name, default) != "0"


def plugin_disabled() -> bool:
    if os.environ.get("SECURITY_GUIDANCE_DISABLE") == "1":
        return True
    if os.environ.get("ENABLE_SECURITY_REMINDER") == "0":
        return True
    return False


ENABLE_PATTERN_RULES = env_on("ENABLE_PATTERN_RULES")
ENABLE_STOP_REVIEW = env_on("ENABLE_STOP_REVIEW")
ENABLE_COMMIT_REVIEW = env_on("ENABLE_COMMIT_REVIEW")
ENABLE_CODE_SECURITY_REVIEW = env_on("ENABLE_CODE_SECURITY_REVIEW")
ENABLE_KEY_SCAN = env_on("ENABLE_KEY_SCAN")

EVENT_ALIASES = {
    "user_prompt_submit": "UserPromptSubmit",
    "beforesubmitprompt": "UserPromptSubmit",
    "post_tool_use": "PostToolUse",
    "posttooluse": "PostToolUse",
    "afterfileedit": "PostToolUse",
    "aftershellexecution": "PostToolUse",
    "stop": "Stop",
    "session_start": "SessionStart",
    "sessionstart": "SessionStart",
}

_WORD_GAP = r'(?:\s|[\\`]\r?\n)+'
_GIT_PROGRAM = r"""(?i:git(?:\.(?:exe|cmd))?)["']?"""
_GIT_COMMIT_RE = re.compile(r'\b' + _GIT_PROGRAM + r'(?:' + _WORD_GAP + r'-\S+)*' + _WORD_GAP + r'commit\b(?!-)')
_GIT_PUSH_RE = re.compile(r'\b' + _GIT_PROGRAM + r'(?:' + _WORD_GAP + r'-\S+)*' + _WORD_GAP + r'push\b')
_GIT_AMEND_RE = re.compile(r'(?:^|\s)--amend\b|\bgt' + _WORD_GAP + r'modify\b')
_COMMIT_SHA_RE = re.compile(r'\b([0-9a-f]{7,40})\b')


def event_name(payload: dict) -> str:
    raw = (
        payload.get("hook_event_name")
        or payload.get("hookEventName")
        or payload.get("event")
        or ""
    )
    key = str(raw).strip()
    mapped = EVENT_ALIASES.get(key.lower())
    return mapped or key


def session_id(payload: dict) -> str:
    return str(payload.get("session_id") or payload.get("sessionId") or "default")


def cwd_of(payload: dict) -> str:
    return str(payload.get("cwd") or os.getcwd())


def tool_name_of(payload: dict) -> str:
    return str(
        payload.get("tool_name")
        or payload.get("toolName")
        or payload.get("tool")
        or ""
    )


def tool_input_of(payload: dict) -> dict:
    value = payload.get("tool_input") or payload.get("toolInput") or payload.get("input") or {}
    return value if isinstance(value, dict) else {}


def emit(obj: dict, exit_code: int = 0) -> None:
    write_hook_output(obj)
    sys.exit(exit_code)


def skip() -> None:
    sys.exit(0)


def atomic_first_warning(sid: str, warning_key: str) -> bool:
    def _check(state):
        warnings = state.setdefault("shown_warnings", [])
        if warning_key in warnings:
            return False
        warnings.append(warning_key)
        return True

    result = with_locked_state(sid, _check)
    return True if result is None else bool(result)


def handle_prompt_submit(payload: dict) -> None:
    if not (ENABLE_STOP_REVIEW and ENABLE_CODE_SECURITY_REVIEW) and not ENABLE_PATTERN_RULES:
        skip()
    cwd = cwd_of(payload)
    sid = session_id(payload)
    if not cwd or gitutil._stay_out(cwd):
        skip()
    sha = diffstate.capture_git_baseline(cwd)
    root, head = gitutil._git_toplevel_and_head(cwd) if hasattr(gitutil, "_git_toplevel_and_head") else (None, None)
    if sha is None and not gitutil._git_toplevel(cwd):
        skip()

    def _save(state):
        if state.get("touched_paths") and state.get("baseline_sha"):
            return
        if sha:
            state["baseline_sha"] = sha
            if head:
                state["head_at_capture"] = head
            if root:
                state["baseline_root"] = root
            state.pop("baseline_kept", None)

    with_locked_state(sid, _save)
    skip()


def handle_edit(payload: dict) -> None:
    if not ENABLE_PATTERN_RULES:
        skip()
    sid = session_id(payload)
    tool = tool_name_of(payload)
    tool_input = tool_input_of(payload)
    path = checks.tool_file_path(tool_input)
    content = checks.extract_content_from_input(tool, tool_input, payload.get("tool_response") or payload.get("toolResponse"))
    if not content and path:
        content = checks.read_text(path) or ""
    if not path and not content:
        skip()
    is_edit = tool.lower() not in ("write",)
    matches = checks.check_patterns(path, content, is_edit=is_edit)
    if not matches:
        skip()

    reminders = []
    for rule_name, reminder in matches:
        key = f"{path}::{rule_name}"
        if atomic_first_warning(sid, key):
            reminders.append(reminder)
    if not reminders:
        skip()

    def _touch(state):
        paths = state.setdefault("touched_paths", [])
        if path and path not in paths:
            paths.append(path)

    with_locked_state(sid, _touch)
    text = "\n\n".join(reminders)
    emit({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": text,
        },
        "systemMessage": text.split("\n", 1)[0][:240],
    })


def _scan_diff_bytes(data: bytes, commit: str = "") -> list:
    scan = key_scan.KeyScan()
    scan.start(commit)
    scan.feed(data)
    scan.close()
    return scan.findings


def _git_show_patch(cwd: str, sha: str) -> bytes:
    try:
        proc = subprocess.run(
            [*gitutil.GIT_CMD, "show", "-p", "--no-color", "--no-ext-diff", "--no-textconv", sha, "--"],
            cwd=cwd, capture_output=True, timeout=20,
        )
        return proc.stdout or b""
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return b""


def _git_diff_working(cwd: str, baseline: str) -> str:
    try:
        return gitutil.get_git_diff(cwd, baseline) or ""
    except Exception as e:
        debug_log(f"git diff failed: {e}")
        return ""


def _parse_commit_sha(stdout: str, cwd: str) -> str:
    text = stdout or ""
    match = re.search(r"\[(?:\S+[ \t]+)?([0-9a-f]{7,40})\]", text)
    if match:
        return match.group(1)
    try:
        proc = subprocess.run(
            [*gitutil.GIT_CMD, "rev-parse", "HEAD"],
            cwd=cwd, capture_output=True, timeout=5, text=True,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    found = _COMMIT_SHA_RE.findall(text)
    return found[0] if found else ""


STOP_REVIEW_SYSTEM = """You are a security reviewer. Review ONLY the diff below (code changed this turn).
Return JSON: {"findings":[{"filePath":"...","category":"...","vulnerableCode":"...","explanation":"...","fix":"...","severity":"critical|high|medium","confidence":0.0}]}
Severity critical/high/medium only. Do not report missing hardening with no concrete impact, test/mock files, or volumetric DoS.
If nothing concrete, return {"findings":[]}. Quote only short snippets. Never repeat a secret value; say the kind of secret and the line.
"""

COMMIT_REVIEW_SYSTEM = review_api.AGENTIC_INVESTIGATE_SYSTEM


def _review_diff(diff: str, cwd: str, agentic: bool, extra_guidance: str = "") -> list:
    if not diff.strip():
        return []
    capped, _dropped = review_api.cap_diff_for_prompt([("<diff>", diff)])
    body = capped[0][1] if capped else diff[: review_api.DIFF_TOTAL_BYTES]
    if extra_guidance:
        guidance = extra_guidance
    else:
        extensibility.load_for_session(cwd)
        guidance = extensibility.guidance_block()
    prompt = "Review this change:\n\n" + body
    if guidance:
        prompt = guidance + "\n\n" + prompt
    result = grok_cli.invoke(
        prompt,
        system=COMMIT_REVIEW_SYSTEM if agentic else STOP_REVIEW_SYSTEM,
        cwd=cwd,
        tools=grok_cli.READONLY_TOOLS if agentic else None,
        no_tools=not agentic,
        max_turns=12 if agentic else 1,
        json_schema=review_api.FINDINGS_SCHEMA,
        timeout=240 if agentic else 90,
        model=os.environ.get("SECURITY_REVIEW_MODEL") or None,
    )
    if not result["ok"]:
        debug_log(f"grok review failed: {result.get('error')}")
        return []
    obj = grok_cli.parse_json_object(result["text"]) or {}
    findings = obj.get("findings") if isinstance(obj, dict) else None
    if not isinstance(findings, list):
        return []
    return [f for f in findings if isinstance(f, dict)]


def handle_shell(payload: dict) -> None:
    if not ENABLE_COMMIT_REVIEW and not ENABLE_KEY_SCAN:
        skip()
    cwd = cwd_of(payload)
    if gitutil._stay_out(cwd) or not gitutil._git_toplevel(cwd):
        skip()
    command = checks.shell_command(tool_input_of(payload))
    if not command:
        skip()
    is_commit = bool(_GIT_COMMIT_RE.search(command))
    is_push = bool(_GIT_PUSH_RE.search(command))
    if not is_commit and not is_push:
        skip()

    sid = session_id(payload)
    response = payload.get("tool_response") or payload.get("toolResponse") or payload.get("output") or ""
    stdout = ""
    if isinstance(response, dict):
        stdout = str(response.get("stdout") or response.get("output") or "")
    elif isinstance(response, str):
        stdout = response

    sha = _parse_commit_sha(stdout, cwd) if is_commit else ""
    findings_text = []
    key_findings = []

    if ENABLE_KEY_SCAN and is_commit and sha:
        patch = _git_show_patch(cwd, sha)
        key_findings = _scan_diff_bytes(patch, sha[:7])
        if key_findings:
            vulns = key_scan.as_vulns(key_findings)
            findings_text.append(review_api.format_findings(vulns))

    if ENABLE_COMMIT_REVIEW and ENABLE_CODE_SECURITY_REVIEW:
        if is_commit and sha:
            diff = (_git_show_patch(cwd, sha) or b"").decode("utf-8", "replace")
        elif is_push:
            try:
                proc = subprocess.run(
                    [*gitutil.GIT_CMD, "log", "-1", "-p", "--no-color", "--no-ext-diff"],
                    cwd=cwd, capture_output=True, timeout=20, text=True,
                )
                diff = proc.stdout or ""
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                diff = ""
        else:
            diff = ""
        if diff.strip():
            model_findings = _review_diff(diff, cwd, agentic=True)
            high = review_api.filter_by_severity(model_findings, include_medium=False)
            if key_findings:
                high = key_scan.merge(key_findings, high)
            elif high:
                high = key_scan.redact(high)
            if high:
                findings_text.append(review_api.format_findings(high))

    if not findings_text:
        skip()
    text = "\n\n".join(findings_text)
    emit({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": PROVENANCE_BANNER + "\n\n" + text,
        },
        "systemMessage": "Security review found issues in the commit. See the agent follow-up.",
    })


def handle_stop(payload: dict) -> None:
    if not ENABLE_STOP_REVIEW or not ENABLE_CODE_SECURITY_REVIEW:
        skip()
    cwd = cwd_of(payload)
    sid = session_id(payload)
    if gitutil._stay_out(cwd) or not gitutil._git_toplevel(cwd):
        skip()
    state = load_state(sid) or {}
    baseline = state.get("baseline_sha")
    if not baseline:
        skip()
    diff = _git_diff_working(cwd, baseline)
    if not diff.strip():
        skip()
    findings = _review_diff(diff, cwd, agentic=False)
    high = review_api.filter_by_severity(findings, include_medium=False)
    if not high:
        skip()
    text = review_api.format_findings(high)

    def _clear(st):
        st.pop("touched_paths", None)

    with_locked_state(sid, _clear)
    emit({
        "decision": "block",
        "reason": text,
        "hookSpecificOutput": {
            "hookEventName": "Stop",
            "additionalContext": PROVENANCE_BANNER + "\n\n" + text,
        },
        "systemMessage": "Security review: high-severity findings. Continuing so they can be addressed.",
    })


def main() -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        skip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        skip()
    if plugin_disabled():
        skip()
    extensibility.load_for_session(cwd_of(payload))
    event = event_name(payload)
    try:
        if event == "UserPromptSubmit":
            handle_prompt_submit(payload)
        elif event == "PostToolUse":
            tool = tool_name_of(payload)
            if checks.is_shell_tool(tool):
                handle_shell(payload)
            elif checks.is_edit_tool(tool):
                handle_edit(payload)
            else:
                skip()
        elif event == "Stop":
            handle_stop(payload)
        else:
            skip()
    except Exception as e:
        debug_log(f"security-guidance hook error: {e}")
        skip()


if __name__ == "__main__":
    main()
