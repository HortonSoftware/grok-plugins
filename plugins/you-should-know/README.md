# you-should-know

Grok Build port of Claude Code's built-in `cc-plugin-you-should-know` behavior. The Claude source is not public; this is a reimplementation from published descriptions, not a copy of extracted plugin JS.

Off by default. Requires Python 3.9+ on `PATH`.

## Install

```bash
grok plugin marketplace add HortonSoftware/grok-plugins
grok plugin install you-should-know --trust
```

Enable the Grok plugin, then turn notes on:

```text
/you-should-know:enable
```

or set `YOU_SHOULD_KNOW_ENABLE=1`. Disable with `/you-should-know:disable` or `YOU_SHOULD_KNOW_ENABLE=0`.

## Behavior

On main-agent tool steps 6, 12, 18, … of a turn, a side `grok -p` process (no tools) rereads the session transcript. Turns with fewer than 6 steps never fire. Subagent tool steps are ignored. At most one note per turn; never while a note is showing or another observer is running.

Most checks return nothing. Otherwise one note:

- **Heads up** — this session's work, a tradeoff that was not called out, or a result that may be wrong
- **You should know** — how a system in this session works

Wording uses "we" / "the main agent" / "you" for who decided.

The main agent does not see the note unless you quote it.

Reply while a note is showing:

| Input | Meaning |
| --- | --- |
| `1` or `/you-should-know:learn-more` | Short explanation (blocked from the main agent) |
| `2` or `/you-should-know:knew-this` | Acknowledge; reset backoff |
| `0` or `/you-should-know:dismiss` | Ignore; counts toward backoff |
| `/you-should-know:quote` | Print the note so you can paste it |

After two dismissed notes, later checks skip 1, then 2, 4, … up to 16 cadence slots. Any 1 / 2 / quote resets that. Notes are deduped against the last 50 fingerprints and known topics in `GROK_PLUGIN_DATA`.

## Model calls

Observer and learn-more use `grok -p` with the SuperGrok sign-in. This plugin does not read OAuth token files. `XAI_API_KEY` is an optional CLI fallback.

## Parity gaps

Grok Build has no note-above-the-prompt widget. Notes are `systemMessage` text in the session UI. Digit replies work only because `UserPromptSubmit` can **block** a prompt (the reason is shown to you, not the model). `UserPromptSubmit` `additionalContext` is discarded, so quote cannot inject into the current prompt: you paste. Slash commands are extra; they are not the Claude overlay. Details are in the repository README.
