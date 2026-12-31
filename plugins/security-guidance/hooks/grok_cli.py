# SPDX-License-Identifier: MIT
"""Invoke the official Grok Build CLI (`grok`) using the user's sign-in.

The owner of this marketplace signs in through SuperGrok Heavy. This module
never reads Grok credential files. An optional XAI_API_KEY is a fallback the
CLI already honors if the user set it.

Child grok processes get kill-switch env vars so plugin hooks cannot recurse.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Iterable, Optional

CHILD_DISABLE_ENV = {
    "SECURITY_GUIDANCE_DISABLE": "1",
    "ENABLE_PATTERN_RULES": "0",
    "ENABLE_STOP_REVIEW": "0",
    "ENABLE_COMMIT_REVIEW": "0",
    "ENABLE_CODE_SECURITY_REVIEW": "0",
    "ENABLE_KEY_SCAN": "0",
    "YOU_SHOULD_KNOW_ENABLE": "0",
}

# Empty --tools does not disable tools in grok. Deny the built-ins instead.
NO_TOOLS = (
    "read_file,search_replace,run_terminal_cmd,run_terminal_command,"
    "web_search,web_fetch,grep,list_dir,glob,spawn_subagent,Agent,"
    "edit,write,notebook_edit,delete,ask_user,mcp"
)

READONLY_TOOLS = "read_file,grep,list_dir,glob"


def grok_bin() -> Optional[str]:
    override = (os.environ.get("GROK_BIN") or "").strip()
    if override:
        return override
    return shutil.which("grok")


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(CHILD_DISABLE_ENV)
    return env


def invoke(
    prompt: str,
    *,
    system: str = "",
    cwd: Optional[str] = None,
    tools: Optional[str] = None,
    no_tools: bool = False,
    max_turns: int = 8,
    json_schema: Optional[dict[str, Any]] = None,
    timeout: int = 180,
    model: Optional[str] = None,
    extra_args: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    """Run `grok -p` and return {ok, text, data, error, returncode}.

    Prefer the signed-in CLI. Never pass tokens on argv.
    """
    binary = grok_bin()
    if not binary:
        return {"ok": False, "text": "", "data": None, "error": "grok CLI not found", "returncode": 127}

    argv = [binary, "-p", prompt, "--verbatim", "--output-format", "json", "--no-auto-update"]
    if system:
        argv.extend(["--rules", system])
    if model:
        argv.extend(["-m", model])
    if no_tools:
        argv.extend(["--disallowed-tools", NO_TOOLS, "--max-turns", "1"])
    elif tools:
        argv.extend(["--tools", tools, "--permission-mode", "bypassPermissions", "--max-turns", str(max_turns)])
    else:
        argv.extend(["--max-turns", str(max_turns)])
    if extra_args:
        argv.extend(list(extra_args))

    schema_file = None
    if json_schema:
        fd, schema_file = tempfile.mkstemp(prefix="grok-schema-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(json_schema, f)
            argv.extend(["--json-schema", schema_file])
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            schema_file = None

    try:
        proc = subprocess.run(
            argv,
            cwd=cwd or os.getcwd(),
            capture_output=True,
            timeout=timeout,
            env=_child_env(),
            text=True,
        )
    except FileNotFoundError:
        return {"ok": False, "text": "", "data": None, "error": "grok CLI not found", "returncode": 127}
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "", "data": None, "error": "grok CLI timed out", "returncode": 124}
    finally:
        if schema_file:
            try:
                os.remove(schema_file)
            except OSError:
                pass

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    data = None
    text = stdout.strip()
    if stdout.strip().startswith("{"):
        try:
            data = json.loads(stdout)
            text = str(data.get("text") or data.get("result") or text)
        except json.JSONDecodeError:
            data = None
    elif proc.returncode != 0 and "--json-schema" in argv:
        # Older grok builds may not accept --json-schema. Retry without it.
        extra = [a for a in (extra_args or [])]
        return invoke(
            prompt,
            system=system,
            cwd=cwd,
            tools=tools,
            no_tools=no_tools,
            max_turns=max_turns,
            json_schema=None,
            timeout=timeout,
            model=model,
            extra_args=extra,
        )

    if proc.returncode != 0 and not text:
        return {
            "ok": False,
            "text": "",
            "data": data,
            "error": stderr.strip() or f"grok exited {proc.returncode}",
            "returncode": proc.returncode,
        }
    return {"ok": True, "text": text, "data": data, "error": stderr.strip(), "returncode": proc.returncode}


def parse_json_object(text: str) -> Optional[dict[str, Any]]:
    """Best-effort JSON object from model text."""
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def is_windows() -> bool:
    return os.name == "nt" or sys.platform.startswith("win")
