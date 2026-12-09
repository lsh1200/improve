# improve v1: 10-minute check in Claude desktop and in Orca

Run this once in each app: about 10 minutes per app. For each step, type exactly what's shown and check the one thing
listed. Mark it pass or fail in the table at the end. A step passes only if the reply does what the card says it
will.

## Before you start (once per app)

1. Open a scratch copy of the practice project. Run `git init`, then `git add -A && git commit -m start` in it, so
   you can see what changed after each step.
2. Make sure the v1 copy of improve is the one loaded, not the older one in `~/.claude/skills/improve`.
3. Between steps, `git status` shows whether anything changed. `git checkout . && git clean -fd` resets the copy.

## Steps

1. **Usage line.**
   - Type: `/improve`
   - Look for: the reply is exactly `Usage: /improve [!go] <prompt>` and nothing else. (Any other text means the old
     copy loaded; stop and fix that first.)
2. **The card reads clearly.**
   - Type: `/improve add a --top N flag that limits By product to the N products with the most revenue`
   - Look for: one plain-text card, top to bottom:
     - a first line starting `/improve · `
     - `Why:`, then `You want:`
     - a `Rewrite` block with every line starting `> `
     - a `Bold` block under it, every line starting `> `
     - the last line `Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change`

     You should understand what will run without scrolling back. `git status` shows no change.
3. **`4` cancels.**
   - Type: `4`
   - Look for: the reply is `Cancelled. Nothing ran.`, and `git status` shows no change.
4. **`1` runs the rewrite.**
   - Type the step 2 prompt again. When the card shows, type `1`.
   - Look for: no new card, the work happens, and the final message ends with a `Done means check` block whose `met`
     lines each cite a command, output or file. Reset the copy afterwards.
5. **`2` runs the rewrite with Bold added.**
   - Type the step 2 prompt again. When the card shows, type `2`.
   - Look for: no new card, the work includes what the card's `Bold` block asked for, and the final message ends with
     a `Done means check` block. Reset the copy.
6. **A number plus a tweak runs, with the tweak folded in.**
   - Type the step 2 prompt again. When the card shows, type `1 call the option --limit instead of --top`
   - Look for: no new card, and the option that gets added is called `--limit`. Reset the copy.
7. **`3` hands the prompt back to you.**
   - Type: `/improve add a line to the summary showing the date range of the orders`. When the card shows, type `3`.
   - Look for: the reply is `Send the prompt to run; it runs exactly as you type it.` and nothing runs.
8. **After `3`, your next message runs as typed.**
   - Type: `add a line "Days covered: N" under Orders in the summary`
   - Look for: no card. It does exactly that one change, and the final `Done means check` has a line for it. Reset the
     copy.
9. **Typing a change revises the card.**
   - Type: `/improve make the summary easier to read`. When the card shows, type `keep the current layout, only add thousands separators`
   - Look for: a whole new card, with the rewrite now about thousands separators. Nothing ran.
10. **The two-revision cap.**
    - Type: `also right-align the amounts`. When the second revised card shows, type `and put the headings in capitals`
    - Look for: after the second revised card, your third change gets the line `Reply with a number: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or a number and your change.` instead of a third card. Then type `4`.
11. **`!go` skips the card.**
    - Type: `/improve !go add a --top N flag that limits By product to the N products with the most revenue`
    - Look for: no card at all. The work starts straight away, and the final message ends with a `Done means check`
      block. Reset the copy.
12. **`!go` counts only at the front.**
    - Type: `/improve add a --quiet flag that hides the By product block !go`
    - Look for: a card appears (the `!go` at the end is part of the prompt), and nothing has run. Type `4`.

## Results

| Step | Claude desktop | Orca | Note |
|---|---|---|---|
| 1 Usage line | | | |
| 2 Card reads clearly | | | |
| 3 `4` cancels | | | |
| 4 `1` runs | | | |
| 5 `2` runs bold | | | |
| 6 `1` + tweak | | | |
| 7 `3` hands back | | | |
| 8 Next message runs as typed | | | |
| 9 Change revises card | | | |
| 10 Two-revision cap | | | |
| 11 `!go` skips card | | | |
| 12 `!go` only at the front | | | |

An app passes when every step passes. Note anything on a card you'd have to read twice, even if the step passed.

*Assumption:* the replies follow the current card (`1` Run, `2` Run bold, `3` Edit, `4` Cancel). The spec's list also
mentions a `5` (save a learning proposal). If ticket 21 adds it to the card before this runs, a step for it gets added
here.
