# SPDX-License-Identifier: MIT
"""Built-in regex/config pattern checks (layer 1)."""
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "plugins" / "security-guidance" / "hooks"
sys.path.insert(0, str(HOOKS))

import checks  # noqa: E402
from patterns import SECURITY_PATTERNS, RuleId  # noqa: E402


def names(matches):
    return {name for name, _reminder in matches}


def test_pattern_count_and_rule_ids():
    assert len(SECURITY_PATTERNS) >= 37
    assert RuleId.SMALL_POST_QUANTUM_KEY.value == 43


def test_eval_injection():
    hits = checks.check_patterns("app.js", "const x = eval(userInput);")
    assert "eval_injection" in names(hits)


def test_innerhtml():
    hits = checks.check_patterns("app.tsx", "el.innerHTML = request.body;")
    assert "innerHTML_xss" in names(hits)


def test_pickle_load():
    hits = checks.check_patterns("load.py", "data = pickle.loads(blob)\n")
    assert "pickle_deserialization" in names(hits)


def test_os_system():
    hits = checks.check_patterns("run.py", "os.system(cmd)\n")
    assert "os_system_injection" in names(hits)


def test_subprocess_shell():
    hits = checks.check_patterns("run.py", "subprocess.Popen(cmd, shell=True)\n")
    assert "python_subprocess_shell" in names(hits)


def test_yaml_unsafe_load():
    hits = checks.check_patterns("cfg.py", "yaml.load(open('a.yaml'))\n")
    assert "unsafe_yaml_load" in names(hits)


def test_child_process_exec():
    hits = checks.check_patterns("run.js", "child_process.exec(userCmd);\n")
    assert "child_process_exec" in names(hits)


def test_clean_file_no_match():
    hits = checks.check_patterns("ok.py", "print('hello')\njson.loads(text)\n")
    assert hits == []


def test_once_helper_is_edit_flag_for_partial_content():
    # new_string-only content still matches when the snippet is dangerous
    hits = checks.check_patterns("x.py", "os.system(x)", is_edit=True)
    assert "os_system_injection" in names(hits)


def test_extract_search_replace():
    content = checks.extract_content_from_input(
        "search_replace", {"path": "a.py", "old_string": "a", "new_string": "os.system(x)"}
    )
    assert "os.system" in content


def test_extract_write():
    content = checks.extract_content_from_input("Write", {"file_path": "a.py", "content": "print(1)"})
    assert content == "print(1)"


def test_extract_cursor_preset_write_contents():
    content = checks.extract_content_from_input(
        "Write", {"path": r"C:\proj\app.py", "contents": "os.system(x)"}
    )
    assert "os.system" in content
    assert checks.tool_file_path({"path": r"C:\proj\app.py"}).endswith("app.py")
    assert checks.is_edit_tool("StrReplace")
    assert checks.is_shell_tool("Shell")


def test_shell_command_grok_name():
    assert checks.is_shell_tool("run_terminal_cmd")
    assert checks.is_shell_tool("run_terminal_command")
    assert checks.is_shell_tool("Bash")
    assert checks.is_edit_tool("search_replace")
    assert checks.shell_command({"command": "git commit -m x"}) == "git commit -m x"


def test_tool_file_path_windows():
    path = checks.tool_file_path({"file_path": r"C:\Users\s\proj\app.py"})
    assert path.endswith("app.py")


def test_user_patterns_from_grok_json(tmp_path, monkeypatch):
    import extensibility

    grok_dir = tmp_path / ".grok"
    grok_dir.mkdir()
    (grok_dir / "security-patterns.json").write_text(
        '{"patterns":[{"rule_name":"user-demo","reminder":"demo reminder","regex":"NEVER_SHIP_THIS"}]}',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    extensibility.load_for_session(str(tmp_path))
    hits = checks.check_patterns("demo.py", "x = NEVER_SHIP_THIS\n")
    assert "user:user-demo" in names(hits) or "user-demo" in names(hits)
