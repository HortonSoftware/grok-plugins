# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
# Ported to Grok Build: check_patterns and content extraction, including Grok
# tool names (search_replace, run_terminal_cmd) in addition to Claude names.

"""Pattern matching and tool-input extraction for security-guidance."""
from __future__ import annotations

import json
import os
import re

import extensibility
from patterns import SECURITY_PATTERNS


def notebook_cell_sources(content):
    """Cell sources of a saved notebook, or None when content is not one."""
    if not isinstance(content, str) or not content.lstrip("\ufeff \t\r\n").startswith("{"):
        return None
    try:
        sources = [cell.get("source", "") for cell in json.loads(content.lstrip("\ufeff"))["cells"]]
        return "\n".join(src if isinstance(src, str) else "".join(src) for src in sources)
    except Exception:
        return None


def read_text(path):
    """The start of a file, or None when it can't be read."""
    try:
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read(1_000_000)
    except (OSError, ValueError):
        pass
    return None


def check_patterns(file_path, content, is_edit=False):
    """Check if file path or content matches any security patterns. Returns ALL matches.
    is_edit: content is only what an edit put into the file."""
    normalized_path = (file_path or "").lstrip("/")
    matches = []

    if normalized_path.endswith(".ipynb"):
        cell_sources = notebook_cell_sources(content)
        if cell_sources is not None:
            content = cell_sources

    custom_searches = []

    for pattern in list(SECURITY_PATTERNS) + extensibility.user_patterns():
        if "path_filter" in pattern:
            try:
                if not pattern["path_filter"](normalized_path):
                    continue
            except Exception:
                continue

        matched = False

        if "substrings" in pattern and content:
            for substring in pattern["substrings"]:
                if substring in content:
                    matched = True
                    break

        if not matched and "check" in pattern and (content or is_edit and "check_edit" in pattern):
            try:
                if is_edit and "check_edit" in pattern:
                    matched = pattern["check_edit"](content, lambda: read_text(file_path))
                else:
                    matched = pattern["check"](content)
            except Exception:
                pass

        if not matched and "regex" in pattern and content:
            if "_source" in pattern:
                custom_searches.append((len(matches), pattern))
                continue
            try:
                if re.search(pattern["regex"], content):
                    matched = True
            except Exception:
                pass

        if matched:
            matches.append((pattern["ruleName"], pattern["reminder"]))

    if custom_searches:
        found = extensibility.search_custom_regexes(
            [pattern["regex"] for _, pattern in custom_searches], content)
        for (where, pattern), hit in reversed(list(zip(custom_searches, found))):
            if hit:
                matches.insert(where, (pattern["ruleName"], pattern["reminder"]))

    return matches


EDIT_TOOLS = {
    "write", "edit", "multiedit", "notebookedit", "editnotebook",
    "search_replace", "strreplace", "str_replace", "hashline_edit",
}
SHELL_TOOLS = {
    "bash", "run_terminal_command", "run_terminal_cmd", "shell",
}


def normalize_tool_name(name: str) -> str:
    return (name or "").strip()


def is_edit_tool(name: str) -> bool:
    n = normalize_tool_name(name).lower()
    return n in EDIT_TOOLS or n.endswith("search_replace")


def is_shell_tool(name: str) -> bool:
    n = normalize_tool_name(name).lower()
    return n in SHELL_TOOLS


def tool_file_path(tool_input: dict) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for key in ("file_path", "filePath", "path", "target_file", "target_notebook"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def extract_content_from_input(tool_name, tool_input, tool_response=None):
    """Extract content to check from tool input based on tool type."""
    if not isinstance(tool_input, dict):
        return ""
    name = normalize_tool_name(tool_name)
    lower = name.lower()
    if lower == "multiedit":
        edits = tool_input.get("edits", [])
        if edits:
            return " ".join(
                edit.get("new_string", "") or edit.get("newString", "") or ""
                for edit in edits
            )
        return ""
    if lower in ("notebookedit", "editnotebook"):
        if tool_input.get("edit_mode") == "delete":
            return ""
        if isinstance(tool_response, dict) and tool_response.get("error"):
            return ""
        new_source = tool_input.get("new_source", "")
        return new_source if isinstance(new_source, str) else ""
    # Grok TUI: content / new_string. Cursor-preset Write: contents; path is the file.
    for key in ("new_string", "newString", "contents", "content"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def shell_command(tool_input) -> str:
    if isinstance(tool_input, dict):
        for key in ("command", "cmd", "script"):
            value = tool_input.get(key)
            if isinstance(value, str):
                return value
    if isinstance(tool_input, str):
        return tool_input
    return ""
