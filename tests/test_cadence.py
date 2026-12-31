# SPDX-License-Identifier: MIT
"""Cadence, backoff, and dedupe for you-should-know."""
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / "plugins" / "you-should-know" / "hooks"
sys.path.insert(0, str(HOOKS))

import cadence  # noqa: E402


def offer(**overrides):
    base = dict(
        enabled=True,
        is_subagent=False,
        step=6,
        offered_this_turn=False,
        note_showing=False,
        inflight=False,
        checks_to_skip=0,
    )
    base.update(overrides)
    return cadence.should_offer(**base)


def test_no_check_before_step_six():
    for step in (0, 1, 5):
        ok, reason = offer(step=step)
        assert ok is False
        assert reason in ("before_cadence",)


def test_cadence_six_twelve_eighteen():
    for step in (6, 12, 18, 24):
        ok, reason = offer(step=step)
        assert (ok, reason) == (True, "ok")
    ok, reason = offer(step=7)
    assert ok is False
    assert reason == "not_cadence"


def test_skip_subagent_and_flags():
    assert offer(is_subagent=True)[1] == "subagent"
    assert offer(note_showing=True)[1] == "note_showing"
    assert offer(offered_this_turn=True)[1] == "already_offered"
    assert offer(inflight=True)[1] == "inflight"
    assert offer(enabled=False)[1] == "disabled"


def test_backoff_sequence():
    streak, skip = 0, 0
    # two ignores → skip 1
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (1, 0)
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (2, 1)
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (3, 2)
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (4, 4)
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (5, 8)
    streak, skip = cadence.apply_ignore(streak)
    assert (streak, skip) == (6, 16)
    streak, skip = cadence.apply_ignore(streak)
    assert skip == 16  # cap


def test_answer_resets_backoff():
    streak, skip = cadence.apply_ignore(0)
    streak, skip = cadence.apply_ignore(streak)
    assert skip == 1
    streak, skip = cadence.apply_answer()
    assert (streak, skip) == (0, 0)


def test_consume_backoff_on_cadence():
    assert cadence.consume_backoff(2) == 1
    assert cadence.consume_backoff(1) == 0
    assert cadence.consume_backoff(0) == 0
    ok, reason = offer(step=6, checks_to_skip=1)
    assert (ok, reason) == (False, "backoff")


def test_dedupe_last_fifty_and_topics():
    fps, topics = [], []
    for i in range(60):
        fp = cadence.note_fingerprint("Heads up", f"topic-{i}", f"text {i}")
        fps, topics = cadence.record_note(fp, f"topic-{i}", fps, topics)
    assert len(fps) == 50
    first = cadence.note_fingerprint("Heads up", "topic-0", "text 0")
    assert first not in fps
    late = cadence.note_fingerprint("Heads up", "topic-59", "text 59")
    assert cadence.is_duplicate(late, "topic-59", fps, topics)
    assert cadence.is_duplicate("unused", "topic-40", fps, topics)


def test_state_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("GROK_PLUGIN_DATA", str(tmp_path))
    path = cadence.state_path(str(tmp_path))
    state = cadence.default_state()
    state["enabled"] = True
    cadence.save_state(path, state)
    loaded = cadence.load_state(path)
    assert loaded["enabled"] is True
    assert loaded["recent_fps"] == []
