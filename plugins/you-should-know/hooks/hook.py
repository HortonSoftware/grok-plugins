#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""you-should-know hook for Grok Build.

A side observer (same grok CLI sign-in, no tools) may emit one note on main
agent steps 6, 12, 18, … of a turn. Notes are shown to the user via
systemMessage. Digit replies 1/2/0 are intercepted on UserPromptSubmit and
blocked so the main agent never sees them. Quote is opt-in.

Off by default: set YOU_SHOULD_KNOW_ENABLE=1 or run /you-should-know:enable.
"""
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import cadence  # noqa: E402
import grok_cli  # noqa: E402

NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "note": {
            "type": ["object", "null"],
            "properties": {
                "kind": {"type": "string", "enum": ["Heads up", "You should know"]},
                "topic": {"type": "string"},
                "text": {"type": "string"},
            },
        }
    },
}

OBSERVER_SYSTEM = """You are a quiet observer of one coding session. You have no tools.
Read the transcript. Usually return {"note": null}.

Return one note only when it would clearly help the user, and only about:
- Heads up: this session's work, a tradeoff that was not called out, or a
  result that may be wrong.
- You should know: how a system involved in this session actually works.

Wording: use "we" for joint work, "the main agent" for a choice the agent
made, and "you" for a choice the user made. Do not lecture. Do not repeat
what was already said plainly. One or two short sentences. No markdown
headings. No secrets.

If nothing is worth saying, {"note": null}.
"""

ENABLE_RE = re.compile(r"(?i)^\s*/?(?:you-should-know:)?enable\s*$")
DISABLE_RE = re.compile(r"(?i)^\s*/?(?:you-should-know:)?disable\s*$")
LEARN_RE = re.compile(r"(?i)^\s*(?:1|/?(?:you-should-know:)?learn-more)\s*$")
KNEW_RE = re.compile(r"(?i)^\s*(?:2|/?(?:you-should-know:)?knew-this(?:-already)?)\s*$")
DISMISS_RE = re.compile(r"(?i)^\s*(?:0|/?(?:you-should-know:)?dismiss)\s*$")
QUOTE_RE = re.compile(r"(?i)^\s*/?(?:you-should-know:)?quote\s*$")
DIGIT_RE = re.compile(r"^\s*([012])\s*$")

SUBAGENT_EVENTS = {"SubagentStart", "SubagentStop", "SubagentEnd"}


def env_enabled_override() -> Optional[bool]:
    raw = os.environ.get("YOU_SHOULD_KNOW_ENABLE")
    if raw is None or raw == "":
        return None
    if raw.strip() in ("0", "false", "False", "off", "OFF"):
        return False
    return True


def plugin_data_dir() -> str:
    return (
        os.environ.get("GROK_PLUGIN_DATA")
        or os.environ.get("CLAUDE_PLUGIN_DATA")
        or os.path.expanduser("~/.grok/you-should-know")
    )


def path_state() -> str:
    return cadence.state_path(plugin_data_dir())


def load() -> dict:
    return cadence.load_state(path_state())


def save(state: dict) -> None:
    cadence.save_state(path_state(), state)


def is_enabled(state: dict) -> bool:
    override = env_enabled_override()
    if override is not None:
        return override
    return bool(state.get("enabled"))


def event_name(payload: dict) -> str:
    raw = payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or ""
    aliases = {
        "user_prompt_submit": "UserPromptSubmit",
        "beforesubmitprompt": "UserPromptSubmit",
        "post_tool_use": "PostToolUse",
        "posttooluse": "PostToolUse",
        "subagentstart": "SubagentStart",
        "subagent_start": "SubagentStart",
        "subagentstop": "SubagentStop",
        "subagent_stop": "SubagentStop",
        "subagentend": "SubagentStop",
        "stop": "Stop",
        "sessionstart": "SessionStart",
        "session_start": "SessionStart",
    }
    key = str(raw).strip()
    return aliases.get(key.lower(), key)


def prompt_text(payload: dict) -> str:
    for key in ("prompt", "user_prompt", "userPrompt", "text"):
        value = payload.get(key)
        if isinstance(value, str):
            return value
    return ""


def transcript_path(payload: dict) -> str:
    return str(payload.get("transcript_path") or payload.get("transcriptPath") or "")


def read_transcript(path: str, limit: int = 120_000) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def emit(obj: dict, exit_code: int = 0) -> None:
    print(json.dumps(obj), flush=True)
    sys.exit(exit_code)


def skip() -> None:
    sys.exit(0)


def format_note(note: dict) -> str:
    kind = note.get("kind") or "Heads up"
    text = (note.get("text") or "").strip()
    return (
        f"{kind}: {text}\n\n"
        "Reply 1 to learn more, 2 if you knew this already, 0 to dismiss. "
        "Or /you-should-know:quote to send this note into the main prompt. "
        "The main agent does not see this unless you quote it."
    )


def handle_prompt(payload: dict) -> None:
    state = load()
    text = prompt_text(payload).strip()
    pending = state.get("pending") if state.get("note_showing") else None

    def block_user(message: str) -> None:
        emit({
            "decision": "block",
            "reason": message,
            "systemMessage": message,
        })

    if ENABLE_RE.match(text) or text.lower() in ("/you-should-know:enable",):
        state["enabled"] = True
        save(state)
        block_user("you-should-know is on. Notes may appear after step 6 of a turn.")

    if DISABLE_RE.match(text) or text.lower() in ("/you-should-know:disable",):
        state["enabled"] = False
        state["note_showing"] = False
        state["pending"] = None
        save(state)
        block_user("you-should-know is off.")

    if pending and (LEARN_RE.match(text) or DIGIT_RE.match(text) and DIGIT_RE.match(text).group(1) == "1"):
        explanation = explain_note(pending, payload)
        state["ignored_streak"], state["checks_to_skip"] = cadence.apply_answer()
        state["note_showing"] = False
        state["last_explanation"] = explanation
        save(state)
        block_user(
            explanation
            + "\n\nReply /you-should-know:quote to put the original note in the next main-agent prompt."
        )

    if pending and (KNEW_RE.match(text) or DIGIT_RE.match(text) and DIGIT_RE.match(text).group(1) == "2"):
        state["ignored_streak"], state["checks_to_skip"] = cadence.apply_answer()
        state["note_showing"] = False
        state["pending"] = None
        save(state)
        block_user("Noted. The main agent was not shown that.")

    if pending and (DISMISS_RE.match(text) or DIGIT_RE.match(text) and DIGIT_RE.match(text).group(1) == "0"):
        state["ignored_streak"], state["checks_to_skip"] = cadence.apply_ignore(int(state.get("ignored_streak") or 0))
        state["note_showing"] = False
        state["pending"] = None
        save(state)
        block_user("Dismissed.")

    if QUOTE_RE.match(text):
        note = pending or state.get("pending") or {}
        quoted = (note.get("text") or "").strip()
        kind = note.get("kind") or "Heads up"
        state["ignored_streak"], state["checks_to_skip"] = cadence.apply_answer()
        state["note_showing"] = False
        save(state)
        if not quoted:
            block_user("Nothing to quote.")
        emit({
            "decision": "block",
            "reason": (
                "Quote captured. Paste this into your next prompt if Grok did not attach it:\n\n"
                f"{kind}: {quoted}"
            ),
            "systemMessage": f"Quoted for you. Include this in a follow-up prompt: {kind}: {quoted}",
        })

    # New user turn: reset per-turn counters. Do not reset pending if the
    # prompt was a normal request while a note is showing — skip observer.
    state["turn"] = int(state.get("turn") or 0) + 1
    state["step"] = 0
    state["offered_this_turn"] = False
    state["inflight"] = False
    save(state)
    skip()


def explain_note(note: dict, payload: dict) -> str:
    kind = note.get("kind") or "Heads up"
    text = (note.get("text") or "").strip()
    topic = note.get("topic") or ""
    result = grok_cli.invoke(
        f"Explain this note in 4-8 sentences for the user. Do not add a new warning.\nKind: {kind}\nTopic: {topic}\nNote: {text}",
        system="You explain a short observer note. Be concrete. Use we / the main agent / you as appropriate.",
        cwd=str(payload.get("cwd") or os.getcwd()),
        timeout=60,
    )
    if result["ok"] and result["text"].strip():
        return result["text"].strip()
    return f"{kind}: {text}\n\n(No extra explanation: grok CLI unavailable.)"


def handle_subagent(payload: dict, starting: bool) -> None:
    state = load()
    depth = int(state.get("in_subagent") or 0)
    state["in_subagent"] = depth + 1 if starting else max(0, depth - 1)
    save(state)
    skip()


def handle_post_tool(payload: dict) -> None:
    state = load()
    if int(state.get("in_subagent") or 0) > 0:
        skip()
    if not is_enabled(state):
        skip()
    state["step"] = int(state.get("step") or 0) + 1
    step = state["step"]
    ok, reason = cadence.should_offer(
        enabled=True,
        is_subagent=False,
        step=step,
        offered_this_turn=bool(state.get("offered_this_turn")),
        note_showing=bool(state.get("note_showing")),
        inflight=bool(state.get("inflight")),
        checks_to_skip=int(state.get("checks_to_skip") or 0),
    )
    if not ok:
        if reason == "backoff" and cadence.is_cadence_step(step):
            state["checks_to_skip"] = cadence.consume_backoff(int(state.get("checks_to_skip") or 0))
        save(state)
        skip()

    state["inflight"] = True
    save(state)
    try:
        note = run_observer(payload)
    finally:
        state = load()
        state["inflight"] = False
        save(state)

    if not note:
        skip()

    fp = cadence.note_fingerprint(note.get("kind", ""), note.get("topic", ""), note.get("text", ""))
    if cadence.is_duplicate(fp, note.get("topic", ""), list(state.get("recent_fps") or []), list(state.get("known_topics") or [])):
        skip()
    recent, topics = cadence.record_note(
        fp, note.get("topic", ""), list(state.get("recent_fps") or []), list(state.get("known_topics") or [])
    )
    state["recent_fps"] = recent
    state["known_topics"] = topics
    state["pending"] = note
    state["note_showing"] = True
    state["offered_this_turn"] = True
    save(state)
    message = format_note(note)
    emit({"systemMessage": message})


def run_observer(payload: dict) -> Optional[dict]:
    transcript = read_transcript(transcript_path(payload))
    if not transcript.strip():
        # Hooks still fire without a transcript file; send a stub so tests
        # and unsigned-in environments fail closed (no note).
        return None
    result = grok_cli.invoke(
        "Transcript follows. Return JSON only.\n\n" + transcript[-80_000:],
        system=OBSERVER_SYSTEM,
        cwd=str(payload.get("cwd") or os.getcwd()),
        timeout=90,
        json_schema=NOTE_SCHEMA,
    )
    if not result["ok"]:
        return None
    obj = grok_cli.parse_json_object(result["text"]) or {}
    note = obj.get("note")
    if not isinstance(note, dict):
        return None
    text = (note.get("text") or "").strip()
    kind = note.get("kind") or ""
    if not text or kind not in ("Heads up", "You should know"):
        return None
    note["text"] = text[:400]
    note["topic"] = (note.get("topic") or text[:60]).strip()
    return note


def handle_stop(payload: dict) -> None:
    # A turn ending without a note is fine. Keep pending if a note is showing.
    skip()


def main() -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        skip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        skip()
    event = event_name(payload)
    try:
        if event == "UserPromptSubmit":
            handle_prompt(payload)
        elif event == "SubagentStart":
            handle_subagent(payload, True)
        elif event in ("SubagentStop", "SubagentEnd"):
            handle_subagent(payload, False)
        elif event == "PostToolUse":
            handle_post_tool(payload)
        elif event == "Stop":
            handle_stop(payload)
        else:
            skip()
    except Exception:
        skip()


if __name__ == "__main__":
    main()
