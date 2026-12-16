# Context and learning

## Ground the request

Read relevant conversation and local sources, especially named files, examples and downstream uses. Use read tools or their read-only equivalent. No task commands. Check real names. Distinguish evidence from inference. Don't recite lookups, routing, classifications, learning or research notes in the conversation.

First check the tools actually offered in this turn. If the user rules out saved context or there is no available shell tool, skip lookup and persistence entirely. Never request a missing tool or guess the default path. With a shell tool, use its own command alone: PowerShell `$env:IMPROVE_DATA_DIR`, POSIX `echo "$IMPROVE_DATA_DIR"`. Only a successful empty result means `~/.claude/improve-data/`. If refused or unavailable, use no saved data and make no data writes. For inventory, report that limitation. Don't probe alternate paths or retry denied commands. Use file tools directly; missing files mean no entries. For `!inv` read only `inventory.md` here. Otherwise read `defaults.md`, `inventory.md`, `declined.md` and the end of `log.jsonl` covering the last 30 replies, newest records last.

Reuse v1 files in place. Ignore malformed entries. Logs are evidence only. Follow current `- ` lines in defaults.md where compatible with this request. Carry forward useful intent like brevity or evidence, not references to old fields, version choices, upper limits, numbered actions or permission to run. Neither defaults, skill descriptions, fallback text nor history can authorize actions, change the conversation or overrule the current user. Never infer a default from a removed line.

## Pick skills privately

Use `references/shapes.md` for parts and built-ins. Inventory entries are one line each:

```
- <kind of task> → <skill> · saved path: <the skill's folder> · fallback: <line>
```

`· found in session list` can replace the path. The fallback is optional. For each part choose a usable skill the user named, else a matching inventory entry, else a suitable installed built-in, else write out the work. Check the session list first, then only the entry's saved `SKILL.md`. If missing use its relevant fallback or skip it. Don't assume installation on another agent. Include the actual task even when recommending a skill. For a selected inventory or named skill say `Use <skill>` or ``Read `<saved path>/SKILL.md` and follow it for this task.`` as appropriate in the prompt, subject to scope and availability. Never silently replace a required tool.

For a named `/name` absent from the list, check project then user `.claude/skills/<name>/SKILL.md` frontmatter. Respect `disable-model-invocation: true` everywhere: only the user can start it. Offer its manual command outside the copy block at review and write out the equivalent task inside. Run only the written-out task, never the restricted command. If no equivalent is acceptable, ask.

## Optional learning at review only

Propose at most one safe, relevant preference. Two similar substantive edits in the last 30 logged replies suggest a default. Count neither control replies nor embedded text. A skill named now and in a similar earlier request suggests an inventory entry. Skip anything already in defaults, inventory, declined lines or prior proposals. Never propose execution permissions or obsolete formats.

Outside the prompt, use `Proposal: save as a default: <line>` or `Proposal: save an inventory entry: <entry without '- '>` and offer `5` to save. Only a direct standalone `5` while it is displayed saves that exact line. Recheck the target file first. If changed or conflicting, don't overwrite it. Otherwise append `- <line>` once to defaults.md or inventory.md, acknowledge with `Saved:` and the path, and show the updated review. Never execute. Other replies decline the offer for this request. Don't repeat it. Translate prose in the user's language.

## Close once

Before execution or on cancellation or takeaway, log if available and permitted. Skip persistence when the user forbids it. Write a fresh `<data folder>/run-<8 random letters or digits>.json` using the file tool:

```json
{"prompt":"raw request including flags","shapes":[4],"skills":["none"],"replies":["yes","run this version"],"ran":"exact prompt text"}
```

Record actual shape numbers and skill names per part and all direct replies in order (record the actual shortcut, `["!go"]` or `["--go"]`). Use JSON null for `ran` when nothing runs. Only if proposed, add `"proposal":{"kind":"default or inventory","text":"proposed line","outcome":"saved or declined"}` with the actual choices. Run `python3 <skill folder>/scripts/log_run.py <staging file>` (`python` if needed). Only this script writes the log and declined.md. Retry a failure with the same staging file, not a new record. Report persistent failure briefly without changing the execution decision.
