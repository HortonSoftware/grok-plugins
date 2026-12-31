# SPDX-License-Identifier: MIT
"""Cadence, backoff, and dedupe for you-should-know.

Pure functions plus a small JSON state file. No model calls.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Optional

CADENCE = 6
MAX_BACKOFF_SKIP = 16
DEDUPE_LAST = 50
KNOWN_TOPICS_MAX = 200

# After two ignored notes, skip 1, then 2, 4, … up to 16 checks.
def backoff_skip_for(ignored_streak: int) -> int:
    if ignored_streak < 2:
        return 0
    exp = ignored_streak - 2
    return min(MAX_BACKOFF_SKIP, 1 << exp)


def is_cadence_step(step: int, cadence: int = CADENCE) -> bool:
    return step > 0 and step % cadence == 0


def should_offer(
    *,
    enabled: bool,
    is_subagent: bool,
    step: int,
    offered_this_turn: bool,
    note_showing: bool,
    inflight: bool,
    checks_to_skip: int,
    cadence: int = CADENCE,
) -> tuple[bool, str]:
    """Return (ok, reason). reason is a stable skip token for tests/logs."""
    if not enabled:
        return False, "disabled"
    if is_subagent:
        return False, "subagent"
    if note_showing:
        return False, "note_showing"
    if offered_this_turn:
        return False, "already_offered"
    if inflight:
        return False, "inflight"
    if step < cadence:
        return False, "before_cadence"
    if not is_cadence_step(step, cadence):
        return False, "not_cadence"
    if checks_to_skip > 0:
        return False, "backoff"
    return True, "ok"


def consume_backoff(checks_to_skip: int) -> int:
    return max(0, checks_to_skip - 1)


def apply_ignore(ignored_streak: int) -> tuple[int, int]:
    """Return (new_streak, checks_to_skip) after a dismiss with no answer."""
    streak = ignored_streak + 1
    return streak, backoff_skip_for(streak)


def apply_answer() -> tuple[int, int]:
    """Any 1 / 2 / learn-more / knew-this resets backoff."""
    return 0, 0


def note_fingerprint(kind: str, topic: str, text: str) -> str:
    blob = f"{(kind or '').strip().lower()}\n{(topic or '').strip().lower()}\n{(text or '').strip().lower()}"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def topic_key(topic: str) -> str:
    return re.sub(r"\s+", " ", (topic or "").strip().lower())[:80]


def is_duplicate(fp: str, topic: str, recent_fps: list[str], known_topics: list[str]) -> bool:
    if fp in recent_fps:
        return True
    key = topic_key(topic)
    return bool(key) and key in known_topics


def record_note(fp: str, topic: str, recent_fps: list[str], known_topics: list[str]) -> tuple[list[str], list[str]]:
    recent = list(recent_fps)
    recent.append(fp)
    recent = recent[-DEDUPE_LAST:]
    topics = list(known_topics)
    key = topic_key(topic)
    if key and key not in topics:
        topics.append(key)
        topics = topics[-KNOWN_TOPICS_MAX:]
    return recent, topics


def default_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "turn": 0,
        "step": 0,
        "offered_this_turn": False,
        "note_showing": False,
        "inflight": False,
        "in_subagent": 0,
        "ignored_streak": 0,
        "checks_to_skip": 0,
        "pending": None,
        "last_explanation": None,
        "recent_fps": [],
        "known_topics": [],
    }


def load_state(path: str) -> dict[str, Any]:
    state = default_state()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            state.update(data)
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return state


def save_state(path: str, state: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def state_path(plugin_data: Optional[str] = None) -> str:
    root = (plugin_data or os.environ.get("GROK_PLUGIN_DATA") or os.environ.get("CLAUDE_PLUGIN_DATA") or "").strip()
    if not root:
        root = os.path.expanduser("~/.grok/you-should-know")
    return os.path.join(root, "state.json")
