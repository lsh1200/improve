---
name: improve
version: 1.0.0
description: Rewrite a rough prompt into a strong one, show it on a plain-text review card, and run the version the user approves. Use only when the user types `/improve`.
disable-model-invocation: true
---

The text after `/improve` is the user's raw prompt, with optional flags in front. Do every step yourself in this session: no subagent, and no dialog or question tool. The card and every reply are plain text.

## Flags

Flags count only at the start, before the first word that isn't a flag; a flag later on is part of the prompt.

- `!go`: skip the card. Do steps 2 to 4, write the rewrite with `references/writing.md`, run it at once (step 7) and end with the Done means check.
- No prompt left (nothing after `/improve`, or only flags): reply with exactly `Usage: /improve [!go] <prompt>` and stop.

## The one pass

1. Read the flags.
2. Split the prompt into parts with `references/shapes.md` (Several parts), then pick each part's shape there.
3. Look up the files, folders and names the prompt mentions, so the rewrite uses real names and paths. Read files only: run no commands, tests or benchmarks before the reply, because the run does that once the user approves.
4. Pick each part's skill for its shape with `references/shapes.md`.
5. Write the rewrite with `references/writing.md`, show the card, and end your turn without starting the work or answering the prompt, even when it is a question or says to keep going or not to wait for the user: only `!go` skips the card.
6. Read the reply (see Replies).
7. Run the chosen version as if the user had typed it as their message. Where the card shows a `<pasted: …>` line, the run has the user's paste back in full at that line, inside `<pasted>` and `</pasted>`, before the ask.
8. End with the Done means check.

## The card

The card is the only text you write in that turn, and its `/improve ·` header line is the first thing in it, with nothing after its reply line: what you read or ran goes under Looked up, never in a sentence before the header. Write it as plain text, not inside a code block, laid out exactly like this:

```
/improve · <shape name> (<shape number>) · runner-up: <shape name (number), or none> · Skill: <skill> (<where it came from: built-in, your inventory or your prompt>)

Why: <why this shape>. Assumed: <each guess you made, or nothing>. Looked up: <what you read, or nothing>.

You want: <the user's goal restated in plain words, in one or two sentences>

Rewrite
> <the rewrite, every line starting with "> ">

Bold
> <only the sentences the shape's "Bold adds" puts on top of the rewrite>

Words: <only when references/writing.md calls for it>

Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change
```

For an already strong prompt, the header adds `already strong` after the shape and keeps every other field: `/improve · Just do it (4) · already strong · runner-up: <shape name (number), or none> · Skill: <skill> (<where it came from>)`.

With two or more parts, the header is `/improve · <n> parts`, with no runner-up or skill, and Why says why the prompt splits that way. Between You want and Rewrite, give one line per part, then, at 7 or more parts, the suggestion line:

```
1 · <shape name> (<shape number>) · Skill: <skill> (<where it came from>) · Done means: <its main check, in a few words>
Suggestion: <n> parts is a lot for one run: send them over several runs, or run them unattended as Run while I'm away (6).
```

The Rewrite then follows `references/writing.md` (Several parts), and Bold gives each part its own line, starting `Part <n>:`.

A skill named in the prompt wins when it is in this session's skill list; the card then says `(your prompt)` as its source. When the prompt names a slash command `/name` that isn't in your skill list, read `.claude/skills/<name>/SKILL.md`, then `~/.claude/skills/<name>/SKILL.md`. If its frontmatter says `disable-model-invocation: true`, only the user can start it: name it in the header as `Skill: /<name>, only you can start it (your prompt)`, put the line ``Send this yourself: `/<name> <the ask, written for that skill>` `` after You want, make the Rewrite a written-out version of what that skill would do, and end with `Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel`. If neither file exists, say in Why that the skill isn't here and use the shape's skill. On a multi-part card this applies to the part that names the skill: its part line says `Skill: /<name>, only you can start it (your prompt)`, the Send this yourself line follows You want and starts `Send this yourself (part <n>):`, that part's block is the written-out version, and the other parts are unchanged.

## Replies

The user's next message after a card is the reply.

- `1`: run the rewrite.
- `2`: run the rewrite with the Bold sentences added after its `Proof to show:` part, so a `Possible lead` line stays last.
- `3`: reply `Send the prompt to run; it runs exactly as you type it.` and end your turn. Run the user's next message exactly as typed, with no card and no rewrite.
- `4`: reply `Cancelled. Nothing ran.` and do nothing else.
- A number followed by text: `1 <text>` or `2 <text>` runs that version with the text folded in, with no new card; `3 <text>` runs the text exactly as typed; `4 <text>` cancels.
- On a multi-part card, `merge 2 and 3` in that text makes parts 2 and 3 one part, with both goals and every Done means check; `split 2` makes each ask inside part 2 its own part. Renumber the parts and carry every order rule over to the new numbers: a merged part needs whatever either of its parts needed, each part from a split keeps only the needs of its own ask, and the parts stay in an order where every part comes after what it needs. The report uses the new numbers. Run without a new card.
- Any other text asks for a change: revise the card to match it and show the whole card again. After two revised cards, don't revise again; reply `Reply with a number: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or a number and your change.`

## The Done means check

Every run ends with this block as the last thing in your final message:

```
Done means check
- met: <criterion> — <evidence: the command and its output, the value, or the file you checked>
- not proven: <criterion> — <why it couldn't be shown>
```

Give one line per criterion in the run's Done means; for a `3` run, one line per thing the typed message asks for. Mark a criterion met only with evidence from this session. A cancelled run has no check.

A multi-part run reports every part, in order, each under its own line, then its criteria:

```
Done means check
Part 1 · done
- met: <criterion> — <evidence>
Part 2 · blocked: <what stopped it, and what it needs>
- not proven: <criterion> — <why>
```

Every part's line carries its status, `done` or `blocked: <why>`, even when a title follows its number. A part is done only when every one of its criteria is met.
