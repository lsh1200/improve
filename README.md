# Improve

A skill that turns a rough prompt into a strong one, shows it to you on a plain-text review card, and runs the version you approve. You type `/improve <prompt>`; one session does the rest, with no subagent and no dialog tool, so it behaves the same in any harness that can run a skill.

Current version: **1.0.0**.

## How a run goes

1. **Flags.** `!go` skips the card. Flags count only before the first other word.
2. **Shape.** The skill picks one of 12 prompt shapes (for example *Look, don't touch* for a "why" question, *Aim high* for "still slow"), names a runner-up, and marks a prompt that needs no rework "already strong". It then picks that shape's skill, or writes the skill's fallback line into the rewrite when the skill isn't installed.
3. **Look-ups.** It reads the files and names the prompt mentions, so the rewrite uses real paths.
4. **Card.** It shows the card and waits for your reply.
5. **Run.** It runs the version you chose as if you had typed it.
6. **Done means check.** The run ends by marking each criterion in the rewrite's "Done means" as met (with evidence) or not proven (with the reason).

## The card

```
/improve · Just do it (4) · runner-up: none · Skill: none, improve writes the prompt (built-in)

Why: a small change to one function and its test. Assumed: median of an even-length list is the mean of the
two middle values. Looked up: stats.py, test_stats.py.

You want: a median function in stats.py next to mean, with a test in test_stats.py.

Rewrite
> Add `median(xs)` to stats.py after `mean(xs)` ... Done means: `python -m unittest test_stats -v` runs
> test_mean and the new median tests, and they all pass.

Bold
> Goal: `median(xs)` in stats.py returns the median of every list of numbers, even and odd lengths, unsorted.
> Target: lists median is proven on: the examples in test_stats.py → 200 generated lists (over 10x).
> You are the owner and long-term maintainer of this codebase, and its design is up to you. Report the full diff.
> Done means: a test compares `median` with `statistics.median` on 200 generated lists, and they all agree.

Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change
```

## Replies

| Reply | What happens |
|---|---|
| `1` | Runs the rewrite. |
| `2` | Runs the Bold version in place of the rewrite: the same deliverable at 10x or more of the ambition, with its Goal, Target and Done means check. Bold never adds a deliverable. A task with no honest 10x target (a diagnosis, a catch-up, a state map, a claimed number, writing) shows `Bold` as `None: <why>`, and the card offers no `2`. |
| `3` | Asks for your prompt; your next message runs exactly as you type it, with no card and no rewrite. |
| `4` | Cancels. Nothing runs. |
| `5` | Saves the proposal the card shows (see Learning from your replies) and shows the card again. |
| `1 <change>`, `2 <change>` | Runs that version with your change folded in, without another card. |
| `1 merge 2 and 3`, `1 split 2` | On a multi-part card: joins or splits parts, then runs without another card. |
| any other text | Revises the card. After two revised cards it asks for a number instead. |

A prompt with several deliverables becomes numbered parts: the header reads `/improve · 3 parts`, one line per part above the rewrite gives its number, shape, skill and Done means, and the rewrite opens with which part needs which. At 7 or more parts the card suggests splitting across runs or running them unattended. `1 merge 2 and 3` and `1 split 2` change the parts and run without another card, and the run ends with a report per part: done with its proof, or blocked with why.

When you name a skill only you can start (one with `disable-model-invocation: true`), the card shows `Send this yourself: /skill …` and replies `1` (run a written-out version instead), `2` (run it bold, when it has a Bold version) or `4` (cancel).

`/improve` with nothing after it prints `Usage: /improve [!go] <prompt>`; `/improve !inv` alone prints the inventory command's usage.

## Your skills (the inventory)

improve picks a skill for each rewrite in this order: a skill you name in the prompt, then your own inventory entries, then its built-in ones (one per shape, in `references/shapes.md`), else it writes the prompt itself. The card header says where the skill came from: `(your prompt)`, `(your inventory)` or `(built-in)`.

| Command | What happens |
|---|---|
| `/improve !inv add all my QS skills in ~/.claude/skills` | Reads only the name and description of each skill in that folder (or, with no folder, this session's skills), drafts one entry per skill you asked for, flags clashes and built-in overrides, and shows a card: `1` save all · `3` edit · `4` cancel · a number and your change. Nothing is saved without `1`. |
| `/improve !inv list` | Your entries (and whether each is usable in this session) and the built-in ones. |
| `/improve !inv remove <entry>` | Shows the line to delete; `1` deletes it. |
| `/improve !inv test <prompt>` | The shape and skill that prompt would get, and why. Runs nothing. |

`!inventory` is the long form of `!inv`. Entries live in `~/.claude/improve-data/inventory.md` (or `$IMPROVE_DATA_DIR/inventory.md`), outside the skill folder, so reinstalling or updating improve leaves them alone, and Claude Code and Codex share them. Each line is `- <kind of task> → <skill> · saved path: <folder>` with an optional `· fallback: <line>`. An entry counts when its skill is installed in the session; otherwise, when `<folder>/SKILL.md` exists (Codex, for a Claude Code skill), the rewrite says to read that file and follow it; otherwise it is skipped and the card says so.

## Learning from your replies

improve keeps three plain files in its data folder (`~/.claude/improve-data/`, or `$IMPROVE_DATA_DIR`), shared by Claude Code and Codex and never part of the skill folder:

| File | What it holds |
|---|---|
| `log.jsonl` | One JSON line per run: the date, the raw prompt, the shape(s) and skill(s), your replies and the text that ran. Only the last 200 runs are kept. `scripts/log_run.py` is its one writer: the agent writes the run to a staging file with a fresh name (`run-<8 letters or digits>.json`) and runs the script, which takes a lock, appends the line, trims the log and replaces the file in one synced atomic rename, so it is always valid and sessions logging at once lose nothing. Deleting the staging file is its last step: a retry whose file is gone succeeds when the run is already logged and fails with "no staging file" otherwise. A retry of an interrupted run is not logged twice as long as it comes before 1,200 newer runs (the 200 in the log plus the ids of the last 1,000 trimmed runs, kept in `.committed-ids`). It takes its data folder from `IMPROVE_DATA_DIR` or the default and resolves it once to its physical path (a symlinked `~/.claude` works), refuses a staging file outside it, and opens every file in it without following a link. If logging fails, the agent says so in one line and still runs the approved version. |
| `defaults.md` | Your saved defaults, one `- ` line each. Every card follows them; edit or delete lines by hand whenever you like. |
| `declined.md` | Proposals you skipped. They are never offered again; delete a line to allow it again. |

When two of your last 30 replies make the same kind of change (the same tweak in different words, the same section removed, the same choice for a shape), the next card ends with one `Proposal: save as a default: …` line and the reply line offers `5 Save the proposal`. When you name the same skill for a similar ask a second time, the proposal is an inventory entry in the `!inv add` format instead. `5` saves it and shows the card again following it; any other reply declines it. A prompt that repeats a complaint about the agent already in the log is treated as shape 7, *Make the mistake impossible*.

## Install

Copy `SKILL.md`, `references/` and `scripts/` into a folder named `improve` in your skills directory.

```bash
mkdir -p ~/.claude/skills/improve
cp -r SKILL.md references scripts ~/.claude/skills/improve/
```

```powershell
New-Item -ItemType Directory -Force ~\.claude\skills\improve | Out-Null
Copy-Item -Recurse SKILL.md, references, scripts ~\.claude\skills\improve\
```

Restart Claude Code and run `/improve say hello in French`; you should see a card.

## Layout

```
SKILL.md                  # the entry document: flags, the one pass, the card, replies, the Done means check
references/
├── shapes.md             # the 12 prompt shapes, how to pick one, and each shape's skill and fallback line
└── writing.md            # how the rewrite is written
tests/
├── check_card.py         # the card checker: one PASS/FAIL line per rule, exit 1 on any fail
├── test_check_card.py    # its tests: a good card, and one failing card per rule
├── claude_session.py     # driver: run /improve in a fresh Claude Code session, then reply in the same session
├── test_claude_session.py
├── live_replies.py       # live check of the card and every reply (real sessions, costs money)
├── live_inventory.py     # live inventory cases: add, list, remove, test, precedence, saved path (Codex), skipped entry
├── test_live_inventory.py
├── live_learning.py      # live learning cases: proposals, 5, a skipped proposal, defaults and a hand edit, shape 7
├── test_live_learning.py
└── test_log_run.py       # the run log, including 1,000 runs through the command
scripts/log_run.py        # the run log's one writer: append one run, keep the last 200
evals/learning_seed.py    # the seeded run logs the learning cases start from
evals/skills/             # invented skills the inventory cases install or save (never real ones)
evals/inventory_seed.py   # writes and reads inventory entries for the cases
.github/workflows/offline-tests.yml   # runs the offline tests on pushes and pull requests
```

## Testing

Offline tests (Python 3.8+, standard library only, no model calls):

```bash
python -m unittest discover -s tests -v
```

Check one card against the rules, from a file or stdin:

```bash
python tests/check_card.py --shape 4 card.txt
```

Live check of the replies (each step prints time and tokens):

```bash
python tests/live_replies.py --runs 3
python tests/live_inventory.py            # 7 sessions on OpenCode (9 turns) and 1 Codex session
python tests/live_learning.py --runs 3    # 9 sessions (16 turns) per run
```

Live sessions run on OpenCode with a free model by default (`tests/opencode_session.py`, model `opencode/seaglass-alpha-free`); `--agent claude` and `--agent codex` pick the other drivers, which have the same interface. Each session runs in a temp folder outside your home holding this repo's copy of the skill as a project skill, so an installed copy is never the one tested, and `IMPROVE_DATA_DIR` points at a temp folder. OpenCode loads skills and instruction files from every folder above the project, so the driver refuses a sandbox inside your home (`IMPROVE_SANDBOX_ROOT` moves the root) and points HOME at an empty folder; on macOS it also runs opencode under Seatbelt (`sandbox-exec`) with your home closed to reading and writing. Claude Code runs with `--setting-sources project,local`; Codex runs `codex exec`, then `codex exec resume --last`, with this repo's copy in the sandbox's `.agents/skills/`.

### Evals (reports stay local under `evals/results/`)

`evals/` holds a small practice project (`csvsummary`, with a planted bug and a slow function) and the cases, one folder each. Card cases (`evals/cards/`) carry their expectations in `expect.json`; the multi-part cases (`evals/parts/`) label each ask with a pattern, how the asks group into parts and which part needs which; quality cases (`evals/quality/<case>/raw` and `/improve`) are one prompt sent raw and as `/improve !go`, scored against the same judge checklist.

```bash
python tests/eval_quality.py vague-summary   # both arms x 3 runs on the free OpenCode model, Opus judge, gap vs spread
python tests/eval_cards.py --runs 3          # every card case x 3: expected vs actual shape, checker, judge
python tests/eval_cards.py evals/parts --runs 3 -j 2   # the 10 multi-part prompts x 3: parts, merges and order
python tests/eval_latency.py --runs 10       # median and worst time and tokens from /improve to the card
```

The quality loop's sessions cost nothing on the free model; the cost is the Opus judge calls, capped by `--max-cost-usd`. Each run gets 3 tool-free judge calls and an item passes on 2 of them; `--judge-calls 1` makes one call, which decides alone, for about a third of the cost. It runs 2 sessions at once and gives a rate-limited run up after about 15 minutes. `--backend plugin-eval` runs the same case through `claude plugin eval` instead: Claude models only (Claude credits), a sandboxed shell on macOS (none on native Windows), and a judge that sees the final message without the commands the run executed.

## History

- **1.0.0:** rebuilt as one pass in the main session: a review card before anything runs, replies by number, and a Done means check at the end of every run. Earlier versions are in the git history.

## License

MIT. See LICENSE.
