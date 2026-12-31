# security-guidance

Grok Build port of Anthropic's [security-guidance](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/security-guidance) plugin. Pattern data, git helpers, key scan, and custom-rule loading are Apache-2.0 copies (see NOTICE). Hook orchestration and model calls are new MIT code.

Requires Python 3.9+ on `PATH`. On Windows the hook is `run.py` with no spaces so Grok executes it directly.

## Install

```bash
grok plugin marketplace add HortonSoftware/grok-plugins
grok plugin install security-guidance --trust
```

Then enable it (`grok plugin enable security-guidance`, or Space in the Plugins tab). Plugins stay off until enabled.

## Layers

1. **Pattern warnings** on file edits (`PostToolUse`). ~43 built-in rule IDs plus crypto/config/workflow checks. Once per pattern per file per session. Extend with `security-patterns.yaml` (or `.yml` / `.json`) under `.grok/` or `.claude/` in the project, `*.local.*` variants, or `~/.grok` / `~/.claude`.
2. **End-of-turn review.** `UserPromptSubmit` snapshots a git baseline; `Stop` diffs against it and runs a no-tools `grok -p` review. High-severity findings are returned as Stop `additionalContext` / `block` so the agent continues (Grok caps continuations). There is no `asyncRewake`; the review runs synchronously on Stop.
3. **Commit/push review.** On `git commit` / `git push` (and `git.exe` on Windows): local secret scan of added lines (never prints the secret), plus an agentic `grok -p` review with read-only tools.

Outside a git work tree, layers 2 and 3 skip. Pattern warnings still run.

## Model calls

Reviews invoke the official `grok` CLI (`grok -p --verbatim --output-format json`). That uses the SuperGrok sign-in already on the machine. This plugin does not read OAuth token files. If `XAI_API_KEY` is set, the CLI may use it; it is optional.

Child `grok` processes set `SECURITY_GUIDANCE_DISABLE=1` so hooks do not recurse.

## Switches

| Variable | Default | Effect |
| --- | --- | --- |
| `SECURITY_GUIDANCE_DISABLE=1` | off | Disable the plugin |
| `ENABLE_PATTERN_RULES=0` | on | No regex warnings |
| `ENABLE_STOP_REVIEW=0` | on | No end-of-turn review |
| `ENABLE_COMMIT_REVIEW=0` | on | No commit/push model review |
| `ENABLE_CODE_SECURITY_REVIEW=0` | on | No model reviews |
| `ENABLE_KEY_SCAN=0` | on | No local secret scan |
| `SECURITY_REVIEW_MODEL` | CLI default | Model id for reviews |
| `GROK_BIN` | `grok` on PATH | CLI path |

User rules: `grok-security-guidance.md` or `claude-security-guidance.md` next to the pattern files above.

## Parity notes

See the repository README. Compared with the Claude plugin: Stop review is synchronous (no background rewake); Grok `search_replace` (and Cursor-preset `StrReplace` / `Write` with `path`+`contents`) is treated as Write/Edit; Windows uses `run.py` instead of a bash launcher. Verified against Grok Build 2.0.31 (unified; public TUI 1.0.122).
