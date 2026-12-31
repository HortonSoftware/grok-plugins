# SPDX-License-Identifier: MIT
"""Invoke the official Grok Build CLI (`grok`) using the user's sign-in.

Never reads Grok credential files. Optional XAI_API_KEY is a CLI fallback the
user may set; this module does not scrape or pass tokens.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from typing import Any, Iterable, Optional

CHILD_DISABLE_ENV = {
    "SECURITY_GUIDANCE_DISABLE": "1",
    "ENABLE_PATTERN_RULES": "0",
    "ENABLE_STOP_REVIEW": "0",
    "ENABLE_COMMIT_REVIEW": "0",
    "ENABLE_CODE_SECURITY_REVIEW": "0",
    "YOU_SHOULD_KNOW_ENABLE": "0",
}

NO_TOOLS = (
    "read_file,search_replace,run_terminal_cmd,run_terminal_command,"
    "web_search,web_fetch,grep,list_dir,glob,spawn_subagent,Agent,"
    "edit,write,notebook_edit,delete,ask_user,mcp"
)


def grok_bin() -> Optional[str]:
    override = (os.environ.get("GROK_BIN") or "").strip()
    if override:
        return override
    return shutil.which("grok")


def invoke(
    prompt: str,
    *,
    system: str = "",
    cwd: Optional[str] = None,
    timeout: int = 90,
    json_schema: Optional[dict[str, Any]] = None,
    extra_args: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    binary = grok_bin()
    if not binary:
        return {"ok": False, "text": "", "error": "grok CLI not found", "returncode": 127}

    argv = [
        binary, "-p", prompt, "--verbatim", "--output-format", "json",
        "--no-auto-update", "--disallowed-tools", NO_TOOLS, "--max-turns", "1",
    ]
    if system:
        argv.extend(["--rules", system])
    if extra_args:
        argv.extend(list(extra_args))

    schema_file = None
    if json_schema:
        fd, schema_file = tempfile.mkstemp(prefix="ysk-schema-", suffix=".json")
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

    env = os.environ.copy()
    env.update(CHILD_DISABLE_ENV)
    try:
        proc = subprocess.run(
            argv, cwd=cwd or os.getcwd(), capture_output=True, timeout=timeout,
            env=env, text=True,
        )
    except FileNotFoundError:
        return {"ok": False, "text": "", "error": "grok CLI not found", "returncode": 127}
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "", "error": "grok CLI timed out", "returncode": 124}
    finally:
        if schema_file:
            try:
                os.remove(schema_file)
            except OSError:
                pass

    stdout = proc.stdout or ""
    text = stdout.strip()
    if stdout.strip().startswith("{"):
        try:
            data = json.loads(stdout)
            text = str(data.get("text") or data.get("result") or text)
        except json.JSONDecodeError:
            pass
    if proc.returncode != 0 and not text:
        return {
            "ok": False,
            "text": "",
            "error": (proc.stderr or "").strip() or f"grok exited {proc.returncode}",
            "returncode": proc.returncode,
        }
    return {"ok": True, "text": text, "error": (proc.stderr or "").strip(), "returncode": proc.returncode}


def parse_json_object(text: str) -> Optional[dict[str, Any]]:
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
