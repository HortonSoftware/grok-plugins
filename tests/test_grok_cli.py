# SPDX-License-Identifier: MIT
"""Model calls go through the grok CLI; no OAuth token files are read."""
import inspect
import sys
from pathlib import Path

SG = Path(__file__).resolve().parents[1] / "plugins" / "security-guidance" / "hooks"
sys.path.insert(0, str(SG))
import grok_cli  # noqa: E402


def test_source_does_not_touch_auth_files():
    src = inspect.getsource(grok_cli)
    assert "auth.json" not in src
    assert "refresh_token" not in src
    assert "~/.grok/auth" not in src


def test_child_env_disables_plugin_recursion():
    assert grok_cli.CHILD_DISABLE_ENV["SECURITY_GUIDANCE_DISABLE"] == "1"
    assert grok_cli.CHILD_DISABLE_ENV["YOU_SHOULD_KNOW_ENABLE"] == "0"


def test_invoke_without_binary(monkeypatch):
    monkeypatch.setattr(grok_cli, "grok_bin", lambda: None)
    result = grok_cli.invoke("hello", no_tools=True)
    assert result["ok"] is False
    assert result["returncode"] == 127
