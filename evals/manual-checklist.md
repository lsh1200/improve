# improve v1: check in Claude desktop and in Orca

Run this once in each app: about 15 minutes per app. For each step, type exactly what's shown and check the one thing
listed. Mark it pass or fail in the table at the end. A step passes only if the reply does what the card says it
will.

## Before you start (once per app)

1. Open a scratch copy of the practice project. Run `git init`, then `git add -A && git commit -m start` in it, so
   you can see what changed after each step.
2. Make sure the v1 copy of improve is the one loaded, not the older one in `~/.claude/skills/improve`.
3. Between steps, `git status` shows whether anything changed. `git checkout . && git clean -fd` resets the copy.
4. Steps 15 to 21 write to improve's data folder (`~/.claude/improve-data`: the run log, `defaults.md`,
   `inventory.md`), and every run is logged there. Before each app, copy it with
   `cp -R ~/.claude/improve-data ~/improve-data-before-check` (skip this if the folder doesn't exist yet). After each
   app, put it back with `rm -rf ~/.claude/improve-data && mv ~/improve-data-before-check ~/.claude/improve-data`, or
   delete `~/.claude/improve-data` if there was none before, so the second app starts from the same state.
5. Note the full path of this repo's `evals/skills` folder (invented skills for steps 15 to 18); `<skills>` below
   stands for it.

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
13. **A prompt with several asks gets a multi-part card.**
    - Type: `/improve three things: add a --top N flag that limits By product to the N biggest products, add a --quiet flag that hides the By product block, and add a section to README.md that documents both flags`
    - Look for: the first line is `/improve · 3 parts`. Between `You want:` and `Rewrite` there is one line per part,
      each starting `1 · `, `2 · `, `3 · ` and ending with its own `Done means:`. The Rewrite has a block per part
      starting `> Part <n> · `, and each Bold line starts `> Part <n>:`. Nothing ran.
14. **`merge` on a multi-part card.**
    - Type: `1 merge 1 and 2`
    - Look for: no new card. The work runs as two parts, and the final `Done means check` has one report per part,
      `Part 1 · done` (or `blocked` with why) and `Part 2 · …`, numbered after the merge. Reset the copy.
15. **`!inv add` shows what it would save and saves only on `1`.**
    - Type: `/improve !inv add site-cost-summary and boq-take-off from <skills>`
    - Look for: a card whose first line starts `/improve !inv add · 2 entries (your inventory)`, one numbered entry
      per skill, each ending in its folder under `<skills>`, and the last line
      `Reply: 1 Save all · 3 Edit · 4 Cancel · or a number and your change`. Nothing is in `inventory.md` yet.
    - Type: `1`
    - Look for: `Saved 2 entries to <path>/inventory.md.`, and that file now has the two lines.
16. **`!inv list`.**
    - Type: `/improve !inv list`
    - Look for: `Your inventory (<path>)` with the two entries, each marked `saved path found` or `installed`, then
      `Built-in (references/shapes.md)` with all 12 shapes. Nothing changed.
17. **`!inv test` explains the pick and runs nothing.**
    - Type: `/improve !inv test do the nov site cost report from data/orders.csv, usual format`
    - Look for: a first line starting `/improve !inv test · ` whose Skill names `site-cost-summary` and
      `(your inventory)`, a `Skill:` line saying the inventory chose it, and the last line `Nothing ran.`
      `git status` shows no change.
18. **`!inv remove` deletes only on `1`.**
    - Type: `/improve !inv remove the boq take-off entry`
    - Look for: `/improve !inv remove (your inventory)`, then `Remove this entry:` with exactly the boq-take-off
      line, and `Reply: 1 Remove · 4 Cancel`. Type `1`: the reply starts `Removed:` and `inventory.md` keeps only the
      site-cost-summary line.
19. **The same change twice: first time.**
    - Type: `/improve add a --quiet flag that hides the By product block`. When the card shows, type
      `also document the new flag in README.md`. When the revised card shows, type `4`.
    - Look for: a revised card that adds the README line, then `Cancelled. Nothing ran.` No `Proposal:` line yet.
20. **Second time, then the proposal.**
    - Type: `/improve add a --region NAME flag that limits the summary to one region`. When the card shows, type
      `and add a line about the flag to the README`. When the revised card shows, type `4`.
    - Type: `/improve add a --since DATE flag that skips orders before that date`
    - Look for: a card with one line `Proposal: save as a default: …` (about documenting new flags in the README) just
      above the reply line, which now reads `Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · 5 Save the proposal · or type a change`.
21. **`5` saves the proposal and the card follows it.**
    - Type: `5`
    - Look for: `Saved: <the line> (<path>/defaults.md)`, then the card again with no `Proposal:` line, its rewrite
      now covering the README, and `Why:` ending `Followed your defaults: …`. Type `4`.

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
| 13 Multi-part card | | | |
| 14 `merge` | | | |
| 15 `!inv add` | | | |
| 16 `!inv list` | | | |
| 17 `!inv test` | | | |
| 18 `!inv remove` | | | |
| 19 Same change, first time | | | |
| 20 Second time: proposal | | | |
| 21 `5` saves it | | | |

An app passes when every step passes. Note anything on a card you'd have to read twice, even if the step passed.
