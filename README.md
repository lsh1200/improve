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
> Also handle an empty list with a clear error, and test even and odd lengths and unsorted input.

Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change
```

## Replies

| Reply | What happens |
|---|---|
| `1` | Runs the rewrite. |
| `2` | Runs the rewrite with the Bold sentences added. |
| `3` | Asks for your prompt; your next message runs exactly as you type it, with no card and no rewrite. |
| `4` | Cancels. Nothing runs. |
| `1 <change>`, `2 <change>` | Runs that version with your change folded in, without another card. |
| any other text | Revises the card. After two revised cards it asks for a number instead. |

When you name a skill only you can start (one with `disable-model-invocation: true`), the card shows `Send this yourself: /skill …` and replies `1` (run a written-out version instead), `2` (run it bold) or `4` (cancel).

`/improve` with nothing after it prints `Usage: /improve [!go] <prompt>`.

## Install

Copy `SKILL.md` and `references/` into a folder named `improve` in your skills directory.

```bash
mkdir -p ~/.claude/skills/improve
cp -r SKILL.md references ~/.claude/skills/improve/
```

```powershell
New-Item -ItemType Directory -Force ~\.claude\skills\improve | Out-Null
Copy-Item -Recurse SKILL.md, references ~\.claude\skills\improve\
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
└── live_replies.py       # live check of the card and every reply (real sessions, costs money)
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

Live check in real Claude Code sessions (each step capped at $2; prints time, tokens and cost per step):

```bash
python tests/live_replies.py --runs 3
```

The driver runs each session in a temp folder holding this repo's copy of the skill as a project skill, with `--setting-sources project,local`, so a copy installed under `~/.claude/skills` is never the one tested. Sessions use `claude-opus-5-5` at high effort and set `IMPROVE_DATA_DIR` to a temp folder. The same cases run in Codex with `--agent codex` (`tests/codex_session.py`: `codex exec`, then `codex exec resume --last`, with this repo's copy in the sandbox's `.agents/skills/`).

### Evals (cost money; reports stay local under `evals/results/`)

`evals/` holds a small practice project (`csvsummary`, with a planted bug and a slow function) and the cases, one folder each. Card cases (`evals/cards/`) carry their expectations in `expect.json`; quality cases (`evals/quality/<case>/raw` and `/improve`) are one prompt sent raw and as `/improve !go`, scored against the same judge checklist.

```bash
python tests/eval_quality.py vague-summary   # both arms x 3 runs via claude plugin eval, Opus judge, gap vs spread
python tests/eval_cards.py --runs 3          # every card case x 3: expected vs actual shape, checker, judge
python tests/eval_latency.py --runs 10       # median and worst time and tokens from /improve to the card
```

## History

- **1.0.0:** rebuilt as one pass in the main session: a review card before anything runs, replies by number, and a Done means check at the end of every run. Earlier versions are in the git history.

## License

MIT. See LICENSE.
