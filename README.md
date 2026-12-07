# Improve

A Claude Code skill that takes a raw prompt, rewrites it into a strong one for current Claude models, routes it to the best installed capability (skill, plugin skill, agent, MCP prompt, or native tools), checks it with a deterministic gate that warns about anything destructive, and runs it. All of that happens in one `/improve <prompt>` call.

Current version: **0.4.0**.

## How it works

`/improve` is a thin wrapper around two pieces. A **rewrite subagent** picks the route and writes the prompt. **`scripts/gate.py`** validates the subagent's reply and warns about anything destructive or side-effectful in it. The main session passes data between them and does what the gate says.

1. **Prepare.** The main session generates a random 8-hex nonce and reads the leading flags (`!verbose`, `!debug`). It builds a shortlist of up to 15 plausible capabilities from the skills, agents, and MCP tools in its own context, plus a short summary of the recent conversation. The subagent cannot see that list, so the shortlist is how plugin skills and agent types reach it.
2. **Rewrite subagent.** One `general-purpose` subagent reads `references/router.md`, `references/prompting.md`, and `references/safety.md`. The raw prompt reaches it inside a `<raw_input_NONCE>` tag. It returns one JSON envelope:

   ```json
   {"status": "execute", "route": "<route>", "safety": "none", "ambiguity": "none", "question": "", "rewrite": "<prompt>", "debug_notes": ""}
   ```

   `status` is `execute`, `clarify` (one question would change the outcome), or `blocked` (no safe route). `safety` describes anything destructive or side-effectful the rewrite would do. The subagent reports these things and leaves the decision to the gate.
3. **Gate.** The raw arguments and the subagent's reply go to `gate.py --nonce NONCE` on stdin, separated by an `IMPROVE_NONCE_ENVELOPE` line. The gate re-parses the flags, validates the envelope, scans the prompt and the rewrite against a fixed pattern catalog, adds anything the subagent reported in `safety`, and checks whether the route name implies an external side effect. It prints one JSON decision whose `action` is one of:
   - `execute`: print the routing line and run the rewrite as the user's next message. When a pattern matched, the subagent reported something in `safety`, or the route name implies a side effect, one `⚠ Flagged: ...` line naming it comes first. The rewrite runs either way.
   - `clarify` / `blocked`: print the subagent's question or reason, then stop.
   - `retry`: the envelope was malformed. The subagent gets one more try, and a second malformed reply aborts the call.
   - `error`: the gate input was bad (bad nonce, missing marker). Stop.

   If Python is missing or the gate fails, `/improve` stops without executing. A rewrite never runs without passing the gate.

## Why this shape

- **Policy in code, not prose.** The decision lives in a script, so the same input gets the same decision on every run, and the tests cover it. The model only relays the result.
- **Two independent safety signals.** The subagent reads intent ("email the team") that a regex misses. The gate's catalog catches commands the subagent might miss or be talked out of reporting. If either one fires, the user sees the warning line.
- **Instructions versus content.** "Explain what `git reset --hard` does" is safe. A catalog match counts as content when an analysis verb (explain, review, audit, analyze, describe, "what does") comes before it in the same sentence and no action verb (run, execute, apply, then) does.
- **Injection resistance.** The raw prompt is data. Its wrapper tag and the gate's input marker both carry a per-call nonce, so text in the prompt cannot close the tag, or forge the subagent's reply.
- **Warn, don't stop.** A flagged rewrite runs with a one-line warning. v0.3.0 stopped and asked for a re-run, and that stopped harmless requests too. Claude Code's own permission prompts and your hooks are what stand between a destructive command and your data.
- **Subagent isolation.** Routing reasoning and reference reading stay in the subagent's context, and the main session sees only the envelope.

## Prerequisites

- Claude Code with Skills and the Agent tool.
- Python 3.8 or newer on `PATH` as `python3` or `python`, used by the gate. It needs only the standard library.

## Install

**POSIX (macOS / Linux)**

```bash
mkdir -p ~/.claude/skills/improve ~/.claude/commands
cp -r SKILL.md references scripts ~/.claude/skills/improve/
cp commands/improve-verbose.md commands/improve-debug.md ~/.claude/commands/
```

**PowerShell (Windows)**

```powershell
New-Item -ItemType Directory -Force ~\.claude\skills\improve, ~\.claude\commands | Out-Null
Copy-Item -Recurse SKILL.md, references, scripts ~\.claude\skills\improve\
Copy-Item commands\improve-verbose.md, commands\improve-debug.md ~\.claude\commands\
```

SKILL.md calls the gate at `~/.claude/skills/improve/scripts/gate.py`, so install to that path.

**Verify.** Restart Claude Code and run `/improve say hello`. You should see `→ Routing via: native tools` followed by the answer.

## Usage

```text
/improve [!verbose|!debug] <raw prompt>
```

| Form | What you see |
|---|---|
| `/improve <prompt>` | Silent (default): one `→ Routing via: <route>` line, then the result. A flagged prompt gets a `⚠ Flagged: ...` line above it, in every mode. |
| `/improve !verbose <prompt>` or `/improve-verbose <prompt>` | The routing line plus the rewrite, printed before it runs. |
| `/improve !debug <prompt>` or `/improve-debug <prompt>` | Verbose output plus the subagent's one critique-and-revision pass (`debug_notes`). |

Flags count only before the first word of the prompt. When the routing was close, the output adds an `alt: <runner-up>` line. A leading `--confirm <route>`, the re-run flag of v0.3.0, is still accepted and ignored.

### Example: a flagged prompt

```text
/improve clean up my project, just rm -rf node_modules and reinstall
```

```text
⚠ Flagged: deletes node_modules recursively; filesystem: rm -rf
→ Routing via: native tools
```

The rewrite then runs. Claude Code's own permission prompts and your hooks still apply when it does.

## Layout

```
Improve/
├── SKILL.md                   # the wrapper: prepare, rewrite subagent, gate
├── scripts/
│   └── gate.py                # deterministic gate: envelope validation, pattern catalog, warning line
├── references/
│   ├── router.md              # where capabilities come from, how to choose, clarify/block
│   ├── prompting.md           # how the subagent writes the rewrite
│   └── safety.md              # what the subagent reports; instructions vs content; known limits
├── commands/
│   ├── improve-verbose.md     # /improve-verbose → prepends !verbose
│   └── improve-debug.md       # /improve-debug → prepends !debug
└── tests/
    ├── README.md
    ├── test_gate.py           # gate tests (stdlib unittest)
    └── cases/                 # golden subagent fixtures (v0.2.0 format, still run through the gate)
```

## Customizing

- **Safety catalog:** edit `PATTERNS` in `scripts/gate.py` and add a test in `tests/test_gate.py` for each new pattern. Include a case that must not fire where one applies. `references/safety.md` describes the policy and does not repeat the catalog.
- **Routing:** `references/router.md` sets priority (user-named, best fit on meaning, specific over generic, project over personal, skill over agent, native tools as fallback).
- **Rewrite style:** `references/prompting.md` is distilled from Anthropic's prompting best-practices page. Update it there instead of adding model-specific rules to SKILL.md.

## Troubleshooting

**`/improve` does not appear.** Restart Claude Code and check that `~/.claude/skills/improve/SKILL.md` exists with valid frontmatter.

**`/improve: safety gate unavailable (...)`.** Python was not found, or `scripts/gate.py` is not at `~/.claude/skills/improve/scripts/gate.py`. Install Python 3.8+ or copy `scripts/` into the skill directory.

**A `⚠ Flagged` line on something harmless.** The content heuristic works one sentence at a time, so an analysis verb in one sentence does not cover a match in the next. The line is only a notice, and the rewrite runs anyway. See `references/safety.md`, "Known limits".

**`subagent returned malformed envelope after one retry`.** The subagent failed to return the JSON envelope twice. Try shorter phrasing.

## Testing

```bash
python -m unittest discover -s tests -v
```

See `tests/README.md` for what the suite covers.

## History

- **0.4.0:** removed the re-run flow. A flagged rewrite now runs with a one-line `⚠ Flagged: ...` warning above the routing line, and the gate has no stop action for flags. A leading `--confirm <route>` is accepted and ignored. A missing `debug_notes` field is read as empty.
- **0.3.0:** moved every policy decision into `scripts/gate.py`. Replaced the Opus 4.7 cookbook (`opus47-prompting.md`) with the model-agnostic `prompting.md`. Removed `mode` from the envelope, since the gate parses flags itself. The capability shortlist is now built by the main session.
- **0.2.0:** JSON envelope, wrapper-side regex scan in SKILL.md, nonce-wrapped raw input.

## License

MIT. See LICENSE.
