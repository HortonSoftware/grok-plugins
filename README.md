# grok-plugins

Public Grok Build marketplace with two plugins:

- **security-guidance** — port of Anthropic's security-guidance plugin
- **you-should-know** — reimplementation of Claude Code's built-in observer notes

MIT for new code. Copied Anthropic files under `plugins/security-guidance/hooks/` stay Apache-2.0 (see that plugin's NOTICE and LICENSE).

## Install

Python 3.9+ on `PATH`. Official `grok` CLI signed in (SuperGrok is enough; no API key required). Target CLI is Grok Build **2.0.31** (`grok update --channel unified`); 2.0.31 embeds the same public TUI plugin/hook surface as 1.0.122.

```bash
grok plugin marketplace add HortonSoftware/grok-plugins
grok plugin install security-guidance --trust
grok plugin install you-should-know --trust
```

Plugins stay off until enabled (`grok plugin enable <name>`, or Space in the Plugins tab).

you-should-know is also off internally until `/you-should-know:enable` or `YOU_SHOULD_KNOW_ENABLE=1`.

## Model calls

Both plugins call `grok -p` (headless) so they use the same sign-in as the interactive CLI. They do not read OAuth token files. `XAI_API_KEY` is optional and only used if you set it for the CLI.

## Parity

| Behavior | security-guidance | vs Claude original |
| --- | --- | --- |
| ~43 regex/config/workflow patterns, once per pattern per file per session | yes | same rules (Apache copy) |
| User `security-patterns.yaml` / guidance markdown | yes (`.grok/` and `.claude/`) | Claude paths plus `.grok/` |
| Per-layer env disable switches | yes | same names |
| Git baseline at prompt submit, Stop review of the turn diff | yes | Stop is **synchronous**; no `asyncRewake` |
| High-severity Stop findings continue the agent | yes (`decision: block` + `additionalContext`) | Claude exit 2 / async rewake |
| Agentic review on git commit/push | yes (`grok -p` + read-only tools) | Claude Agent SDK |
| Local secret scan of added lines, never prints the secret | yes (Apache `key_scan.py`) | same |
| Skip model reviews outside a git work tree | yes | same |
| Windows | `run.py` exec, `git.exe` | original bash launcher |
| Credentials | `grok` CLI sign-in; no token scrape | Claude OAuth / API key |

| Behavior | you-should-know | vs Claude original |
| --- | --- | --- |
| Off by default, easy enable/disable | yes | yes |
| Main-agent steps 6, 12, 18… ; none under 6 | yes | yes |
| Skip subagent steps | yes (`SubagentStart`/`Stop`) | yes |
| One note per turn; never two at once; skip while a note is showing | yes | yes |
| Heads up / You should know; we / the main agent / you | yes | yes |
| Usually silent | yes (observer may return null) | yes |
| 1 / 2 / 0 answers | yes, via `UserPromptSubmit` **block** | overlay above the prompt |
| Learn more, then quote into the main prompt | learn more yes; quote prints text to **paste** | quote can enter the prompt |
| Main agent never sees a note unless quoted | yes | yes |
| Backoff after 2 ignores: skip 1, 2, 4… 16 | yes | yes |
| Dedupe last 50 notes + known topics in plugin data | yes | yes |
| Note UI | `systemMessage` | note above the prompt |

Grok Build does not offer a prompt overlay or digit-only input that bypasses the composer. Blocking `UserPromptSubmit` is the closest supported mechanism. This repo does not patch grok-build.

## Tests

```bash
python -m pytest -q
```

## Layout

```
.grok-plugin/marketplace.json
plugins/security-guidance/
plugins/you-should-know/
tests/
```
