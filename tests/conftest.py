# SPDX-License-Identifier: MIT
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SG_HOOKS = ROOT / "plugins" / "security-guidance" / "hooks"
YSK_HOOKS = ROOT / "plugins" / "you-should-know" / "hooks"


@pytest.fixture
def sg_path(monkeypatch):
    monkeypatch.syspath_prepend(str(SG_HOOKS))
    return SG_HOOKS


@pytest.fixture
def ysk_path(monkeypatch):
    monkeypatch.syspath_prepend(str(YSK_HOOKS))
    return YSK_HOOKS


@pytest.fixture
def plugin_data(tmp_path, monkeypatch):
    data = tmp_path / "plugin-data"
    data.mkdir()
    monkeypatch.setenv("GROK_PLUGIN_DATA", str(data))
    monkeypatch.setenv("SECURITY_WARNINGS_STATE_DIR", str(data))
    monkeypatch.setenv("SECURITY_GUIDANCE_DISABLE", "0")
    monkeypatch.delenv("ENABLE_SECURITY_REMINDER", raising=False)
    return data
