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
2. Pick the shape with `references/shapes.md`.
3. Look up the files, folders and names the prompt mentions, reading only, so the rewrite uses real names and paths.
4. Pick the skill for the shape with `references/shapes.md`.
5. Write the rewrite with `references/writing.md`, show the card, and end your turn without starting the work.
6. Read the reply (see Replies).
7. Run the chosen version as if the user had typed it as their message.
8. End with the Done means check.

## The card

The card is the only text you write in that turn, and its `/improve ·` header line is the first thing in it: what you read or ran goes under Looked up, never in a sentence before the header. Write it as plain text, not inside a code block, laid out exactly like this:

```
/improve · <shape name> (<shape number>) · runner-up: <shape name (number), or none> · Skill: <skill> (<where it came from>)

Why: <why this shape>. Assumed: <each guess you made, or nothing>. Looked up: <what you read, or nothing>.

You want: <the user's goal restated in plain words, in one or two sentences>

Rewrite
> <the rewrite, every line starting with "> ">

Words: <only when references/writing.md calls for it>

Reply: 1 Run · 3 Edit · 4 Cancel · or type a change
```

## Replies

The user's next message after a card is the reply.

- `1`: run the rewrite.
- `3`: reply `Send the prompt to run; it runs exactly as you type it.` and end your turn. Run the user's next message exactly as typed, with no card and no rewrite.
- `4`: reply `Cancelled. Nothing ran.` and do nothing else.
- A number followed by text: `1 <text>` runs the rewrite with the text folded in, with no new card; `3 <text>` runs the text exactly as typed; `4 <text>` cancels.
- Any other text asks for a change: revise the card to match it and show the whole card again. After two revised cards, don't revise again; reply `Reply with a number: 1 Run · 3 Edit · 4 Cancel · or a number and your change.`

## The Done means check

Every run ends with this block as the last thing in your final message:

```
Done means check
- met: <criterion> — <evidence: the command and its output, the value, or the file you checked>
- not proven: <criterion> — <why it couldn't be shown>
```

Give one line per criterion in the run's Done means; for a `3` run, one line per thing the typed message asks for. Mark a criterion met only with evidence from this session. A cancelled run has no check.
