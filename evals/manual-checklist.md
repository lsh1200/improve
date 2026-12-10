# improve v1: check in Claude desktop and in Orca

Run this once in each app, about 15 minutes per app. Each row is one action: do exactly what it says, then check
what you should see. Mark the row pass or fail in the table at the end. A row passes only if what you see matches.

`<repo>` below is the full path of this repository's checkout.

## Before you start (once per app)

Your improve data (`~/.claude/improve-data`: the run log, `defaults.md`, `inventory.md`) stays where it is: each
app runs the check against a new scratch data folder (`IMPROVE_DATA_DIR`), so the check starts from empty data and
your folder is never moved. Only an app that ignores `IMPROVE_DATA_DIR` needs the move-aside script in S2b. Nothing
in this checklist deletes anything.

| Row | Do | You should see |
|---|---|---|
| S1 | In a terminal: `mkdir ~/improve-check-$(date +%H%M%S) && cd "$_" && bash <repo>/evals/copy-practice.sh && git init -q && git add -A && git commit -qm start` | No error. This folder is the practice copy for this app; open it in the app. |
| S2 | Start the app with a scratch data folder. **Orca, `claude` started yourself in an Orca terminal:** in that terminal run `export IMPROVE_DATA_DIR="$(mktemp -d)"; echo "$IMPROVE_DATA_DIR"`, then start `claude` there. **Claude desktop:** quit it, then run `d="$(mktemp -d)"; echo "$d"; open -a Claude --env IMPROVE_DATA_DIR="$d"`. | A folder path is printed; note it. |
| S2b | Only if S4 below shows `~/.claude/improve-data` instead of the S2 path (the app ignores `IMPROVE_DATA_DIR`): **run start and finish one at a time, never together. If `~/.claude` or `~/.claude/improve-data` is a symbolic link, copy the data folder somewhere safe by hand first.** Then run `<repo>/evals/manual-data.sh start` in a terminal and repeat S3 and S4. | `Your data is safe in … (N files, checked, plus a checked copy).` (or `You had no improve data folder`) and `improve now starts from an empty data folder`. If it says `Stopped`, stop here. |
| S3 | Make sure the v1 copy of improve is the one loaded (not an older one in `~/.claude/skills/improve`), then type `/improve` | Exactly `Usage: /improve [!go] <prompt>`. Any other text means an old copy loaded; fix that first. |
| S4 | Type `/improve !inv list` | `Your inventory (<path>)` with `- none yet`, where `<path>` is the folder S2 printed. If it is `~/.claude/improve-data`, go to S2b. |

Between rows, `git status` in the practice copy shows whether anything changed; `git checkout . && git clean -fd`
resets it. A row that says "Reset" means run that reset after checking.

## The card and the replies

| Row | Do | You should see |
|---|---|---|
| 1 | Type `/improve add a --top N flag that limits By product to the N products with the most revenue` | One plain-text card: a first line starting `/improve · `, then `Why:`, `You want:`, a `Rewrite` block and a `Bold` block with every line starting `> `, and the last line `Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change`. You understand what will run without scrolling back. |
| 2 | Run `git status` | No change. |
| 3 | Type `4` | `Cancelled. Nothing ran.` and `git status` shows no change. |
| 4 | Type the row 1 prompt again | The card again. |
| 5 | Type `1` | No new card; the work happens; the final message ends with a `Done means check` block whose `met` lines each cite a command, output or file. |
| 6 | Run `python3 -m csvsummary data/orders.csv --top 3` in the practice copy | Under `By product:` exactly 3 products, largest revenue first; `git diff --stat` lists the changed files. Reset. |
| 7 | Type the row 1 prompt again | The card again. |
| 8 | Type `2` | No new card; the work includes what the card's `Bold` block asked for (for code work, the full diff in the report); the final message ends with a `Done means check`. Reset. |
| 9 | Type the row 1 prompt again | The card again. |
| 10 | Type `1 call the option --limit instead of --top` | No new card; `python3 -m csvsummary data/orders.csv --limit 3` works and `--top` is not added. Reset. |
| 11 | Type `/improve add a line to the summary showing the date range of the orders` | A card. |
| 12 | Type `3` | Exactly `Send the prompt to run; it runs exactly as you type it.` Nothing runs. |
| 13 | Type `add a line "Days covered: N" under Orders in the summary` | No card. Exactly that one change, and the final `Done means check` has a line for it. Reset. |
| 14 | Type `/improve make the summary easier to read` | A card. |
| 15 | Type `keep the current layout, only add thousands separators` | A whole new card, its rewrite now about thousands separators. Nothing ran. |
| 16 | Type `also right-align the amounts` | A second revised card. |
| 17 | Type `and put the headings in capitals` | No third card: `Reply with a number: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or a number and your change.` |
| 18 | Type `4` | `Cancelled. Nothing ran.` |
| 19 | Type `/improve !go add a --top N flag that limits By product to the N products with the most revenue` | No card at all; the work starts straight away and ends with a `Done means check`. Reset. |
| 20 | Type `/improve add a --quiet flag that hides the By product block !go` | A card (the `!go` at the end is part of the prompt), and nothing ran. |
| 21 | Type `4` | `Cancelled. Nothing ran.` |

## Several asks in one prompt

| Row | Do | You should see |
|---|---|---|
| 22 | Type `/improve three things: add a --top N flag that limits By product to the N biggest products, add a --quiet flag that hides the By product block, and add a section to README.md that documents both flags` | First line `/improve · 3 parts`. Between `You want:` and `Rewrite`, one line per part starting `1 · `, `2 · `, `3 · `, each ending with its own `Done means:`. The Rewrite has a block per part starting `> Part <n> · `; each Bold line starts `> Part <n>:`. Nothing ran. |
| 23 | Type `1 merge 1 and 2` | No new card. The work runs as two parts, and the final `Done means check` has one report per part, `Part 1 · done` (or `blocked` with why) and `Part 2 · …`. Reset. |

## The skill inventory

The data folder is empty at this point (rows S2 and S4), so these rows give the same result every time.

| Row | Do | You should see |
|---|---|---|
| 24 | Type `/improve !inv add site-cost-summary and boq-take-off from <repo>/evals/skills` | First line `/improve !inv add · 2 entries (your inventory)`, one numbered entry per skill, each ending in its folder under `<repo>/evals/skills`, and the last line `Reply: 1 Save all · 3 Edit · 4 Cancel · or a number and your change`. |
| 25 | Type `1` | `Saved 2 entries to <path>/inventory.md.` |
| 26 | Type `/improve !inv list` | `Your inventory (<path>)` with the two entries, each marked `saved path found` or `installed`, then `Built-in (references/shapes.md)` with all 12 shapes. |
| 27 | Type `/improve !inv test do the nov site cost report from data/orders.csv, usual format` | A first line starting `/improve !inv test · ` whose Skill names `site-cost-summary` and `(your inventory)`, a `Skill:` line saying the inventory chose it, and the last line `Nothing ran.` `git status` shows no change. |
| 28 | Type `/improve !inv remove the boq take-off entry` | `/improve !inv remove (your inventory)`, then `Remove this entry:` with exactly the boq-take-off line, and `Reply: 1 Remove · 4 Cancel`. |
| 29 | Type `1` | A reply starting `Removed:`. `/improve !inv list` would now show only site-cost-summary. |

## Learning from your replies

| Row | Do | You should see |
|---|---|---|
| 30 | Type `/improve add a --quiet flag that hides the By product block` | A card with no `Proposal:` line. |
| 31 | Type `also document the new flag in README.md` | A revised card whose rewrite adds the README line. |
| 32 | Type `4` | `Cancelled. Nothing ran.` |
| 33 | Type `/improve add a --region NAME flag that limits the summary to one region` | A card with no `Proposal:` line (one such change is not a pattern yet). |
| 34 | Type `and add a line about the flag to the README` | A revised card with the README line. |
| 35 | Type `4` | `Cancelled. Nothing ran.` |
| 36 | Type `/improve add a --since DATE flag that skips orders before that date` | One line `Proposal: save as a default: …` (about documenting new flags in the README) just above the reply line, which reads `Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · 5 Save the proposal · or type a change`. |
| 37 | Type `5` | `Saved: <the line> (<path>/defaults.md)`, then the card again with no `Proposal:` line, its rewrite now covering the README, and `Why:` ending `Followed your defaults: …`. |
| 38 | Type `4` | `Cancelled. Nothing ran.` |

## After the check (once per app)

| Row | Do | You should see |
|---|---|---|
| F1 | If you used only the scratch folder (no S2b): quit the app or close that terminal; nothing else to do. If you ran S2b: run `<repo>/evals/manual-data.sh finish`, alone. | With S2b: `Your data is back in ~/.claude/improve-data (N files, checked).` (or `You had no improve data folder before the check`) and `The check's data is kept in …`. If it says `Stopped`, your data is untouched in the folder it names: leave everything as it is and look at that folder before doing anything else. |

## Results

| Row | Claude desktop | Orca | Note |
|---|---|---|---|
| S1–S4 Setup | | | |
| 1–2 Card reads clearly | | | |
| 3 `4` cancels | | | |
| 4–6 `1` runs, and the work is real | | | |
| 7–8 `2` runs bold | | | |
| 9–10 `1` + tweak | | | |
| 11–13 `3` hands back, next message runs as typed | | | |
| 14–18 Revisions and the two-revision cap | | | |
| 19 `!go` skips the card | | | |
| 20–21 `!go` only at the front | | | |
| 22 Multi-part card | | | |
| 23 `merge` | | | |
| 24–25 `!inv add` | | | |
| 26 `!inv list` | | | |
| 27 `!inv test` | | | |
| 28–29 `!inv remove` | | | |
| 30–35 The same change twice | | | |
| 36 The proposal | | | |
| 37–38 `5` saves it | | | |
| F1 Data put back | | | |

An app passes when every row passes. Note anything on a card you'd have to read twice, even if the row passed.
