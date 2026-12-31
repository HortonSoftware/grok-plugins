---
description: How to turn security-guidance layers off
---
security-guidance is on when this plugin is installed, trusted, and enabled.

Kill switch: `SECURITY_GUIDANCE_DISABLE=1`

Per layer (set to `0` to disable):

- `ENABLE_PATTERN_RULES` — regex warnings on edits
- `ENABLE_STOP_REVIEW` — end-of-turn diff review
- `ENABLE_COMMIT_REVIEW` — model review on git commit/push
- `ENABLE_CODE_SECURITY_REVIEW` — all model reviews
- `ENABLE_KEY_SCAN` — local secret scan of added lines (no model)

Custom rules: `security-patterns.yaml` and `grok-security-guidance.md` (or `claude-security-guidance.md`) under `.grok/` or `.claude/` in the project, or in `~/.grok` / `~/.claude`.
