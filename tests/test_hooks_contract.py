# SPDX-License-Identifier: MIT
"""Hook JSON contract: stdin event, stdout JSON, skip-outside-git, disable switches."""
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
SG_RUN = ROOT / "plugins" / "security-guidance" / "hooks" / "run.py"
YSK_RUN = ROOT / "plugins" / "you-should-know" / "hooks" / "run.py"


def run_hook(script: Path, payload: dict, extra_env: Optional[dict] = None, cwd: Optional[Path] = None):
    env = os.environ.copy()
    env.update(extra_env or {})
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    stdout = (proc.stdout or "").strip()
    parsed = None
    if stdout:
        try:
            parsed = json.loads(stdout.splitlines()[-1])
        except json.JSONDecodeError:
            parsed = stdout
    return proc.returncode, parsed, proc.stderr


def test_sg_empty_stdin_ok():
    proc = subprocess.run(
        [sys.executable, str(SG_RUN)],
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0


def test_sg_disable_switch(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    code, out, _err = run_hook(
        SG_RUN,
        {
            "hook_event_name": "PostToolUse",
            "session_id": "t1",
            "cwd": str(ROOT),
            "tool_name": "search_replace",
            "tool_input": {"path": "x.py", "new_string": "os.system(cmd)"},
        },
        extra_env={
            "SECURITY_GUIDANCE_DISABLE": "1",
            "GROK_PLUGIN_DATA": str(data),
            "SECURITY_WARNINGS_STATE_DIR": str(data),
        },
    )
    assert code == 0
    assert out is None


def test_sg_pattern_warning_once(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    env = {
        "GROK_PLUGIN_DATA": str(data),
        "SECURITY_WARNINGS_STATE_DIR": str(data),
        "ENABLE_STOP_REVIEW": "0",
        "ENABLE_COMMIT_REVIEW": "0",
        "ENABLE_CODE_SECURITY_REVIEW": "0",
        "ENABLE_KEY_SCAN": "0",
    }
    payload = {
        "hook_event_name": "PostToolUse",
        "session_id": "sess-pattern",
        "cwd": str(ROOT),
        "tool_name": "search_replace",
        "tool_input": {"file_path": "app.py", "new_string": "os.system(user_cmd)\n"},
    }
    code, out, err = run_hook(SG_RUN, payload, extra_env=env)
    assert code == 0, err
    assert isinstance(out, dict)
    ctx = out.get("hookSpecificOutput", {}).get("additionalContext") or ""
    assert "os.system" in ctx or "Security Warning" in ctx or "subprocess" in ctx.lower() or "command" in ctx.lower()

    code2, out2, _ = run_hook(SG_RUN, payload, extra_env=env)
    assert code2 == 0
    # second time in the same session for the same pattern/file is suppressed
    assert out2 is None


def test_sg_stop_skips_outside_git(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    empty = tmp_path / "not-a-repo"
    empty.mkdir()
    code, out, _ = run_hook(
        SG_RUN,
        {"hook_event_name": "Stop", "session_id": "s", "cwd": str(empty)},
        extra_env={
            "GROK_PLUGIN_DATA": str(data),
            "SECURITY_WARNINGS_STATE_DIR": str(data),
        },
    )
    assert code == 0
    assert out is None


def test_sg_camel_case_event_alias(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    code, out, _ = run_hook(
        SG_RUN,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "camel",
            "cwd": str(ROOT),
            "toolName": "search_replace",
            "toolInput": {"path": "z.py", "new_string": "eval(x)"},
        },
        extra_env={
            "GROK_PLUGIN_DATA": str(data),
            "SECURITY_WARNINGS_STATE_DIR": str(data),
            "ENABLE_CODE_SECURITY_REVIEW": "0",
        },
    )
    assert code == 0
    assert isinstance(out, dict)


def test_ysk_off_by_default(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    code, out, _ = run_hook(
        YSK_RUN,
        {
            "hook_event_name": "PostToolUse",
            "session_id": "y",
            "cwd": str(ROOT),
            "tool_name": "read_file",
            "tool_input": {"path": "a.py"},
        },
        extra_env={"GROK_PLUGIN_DATA": str(data), "YOU_SHOULD_KNOW_ENABLE": "0"},
    )
    assert code == 0
    assert out is None


def test_ysk_enable_blocks_prompt(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    code, out, _ = run_hook(
        YSK_RUN,
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "y",
            "cwd": str(ROOT),
            "prompt": "/you-should-know:enable",
        },
        extra_env={"GROK_PLUGIN_DATA": str(data)},
    )
    assert code == 0
    assert isinstance(out, dict)
    assert out.get("decision") == "block"
    state = json.loads((data / "state.json").read_text())
    assert state["enabled"] is True


def test_ysk_digit_blocked_from_model(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "state.json").write_text(json.dumps({
        "enabled": True,
        "note_showing": True,
        "pending": {"kind": "Heads up", "topic": "t", "text": "a tradeoff"},
        "ignored_streak": 0,
        "checks_to_skip": 0,
        "recent_fps": [],
        "known_topics": [],
    }))
    code, out, _ = run_hook(
        YSK_RUN,
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "y",
            "cwd": str(ROOT),
            "prompt": "0",
        },
        extra_env={"GROK_PLUGIN_DATA": str(data)},
    )
    assert code == 0
    assert out.get("decision") == "block"
    state = json.loads((data / "state.json").read_text())
    assert state["note_showing"] is False
    assert state["ignored_streak"] == 1
