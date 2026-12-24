# improve

`/improve` is a skill for Claude Code and Codex. Type `/improve` and the first solution that comes to mind. The skill tells you what result it thinks you want and asks if it got that right. **Yes writes one prompt for you to review. Only a separate run instruction executes it.** You can copy the prompt to another agent instead.

Current version: 2.0.2 (the `version:` line in `SKILL.md`).

## Example

Illustrative conversation, not a recorded run.

> /improve Maybe a shared calendar for the rehearsal room? People keep turning up at the same time. Give me a plan only.

**Why**

Two groups can each believe they have the room. A shared calendar might show the collision without settling which booking counts.

**You want**

I think you want people to know whether the room is theirs before they travel, without someone having to referee every change.

Have I got that right?

> Yes.

```text
Give me a plan for making a rehearsal room booking trustworthy before anyone sets out. Aim for a setup where nobody ever has to referee: a clash should be impossible to miss when it is made, not discovered at the door. Change nothing. A shared calendar is one idea, not a requirement.

Find out how a request becomes a promise today and where two groups could reasonably think they both have it. Choose the simplest way for a group to know it has the room, even after a last-minute swap. Walk through two requests arriving at once and a cancellation that doesn't reach everyone. What would each group see, and who, if anyone, has to intervene? If the plan depends on a priority rule I haven't set, isolate that decision rather than making it for me.
```

Run this version, revise it, take it away or cancel?

> Take it away.

Nothing ran. The prompt is yours to use.

## How to reply

There are two waits. The first confirms the outcome. The second reviews the prompt.

**At the first wait** you see only Why, You want and one question.

- A clear yes moves on to the prompt. It authorizes writing only, even if you add "and run it".
- A correction, even "yes, but…", gets a fresh reading to confirm. If the skill needs a decision it can't work out from context, it asks that here instead of the usual question.

**At the second wait** you see the whole prompt in one copyable block.

- Ask for as many edits as you need. Every edit shows the complete prompt again, and "change it and run" still stops for review. A correction to the goal goes back to the first wait.
- "Bolder" or "more delusional" asks for a revision, not a run. The skill looks for an assumption it can drop without changing your goal or limits. A narrow edit or output-only request needs no stretch goal.
- Say `run this version` to execute the latest displayed prompt unchanged. Nothing extra is authorized: a draft stays a draft and a diagnosis stays read-only. The run ends with evidence for each outcome and a plain account of anything blocked or unproven.
- `take away` ends the review without running, so you can use the prompt elsewhere.
- A yes, praise, a question or anything ambiguous runs nothing. The skill asks what you meant and waits.

`cancel` ends the request at either wait. A new `/improve` replaces a pending one.

**Numbers never run a prompt.** At the review, `3` asks for your edit text, `4` cancels and `5` saves a preference proposal if one is on display. A bare `1` or `2` gets a clarifying question. The inventory commands below use `1` to save or remove, and that applies only to the inventory change on display.

### Skipping the waits

`/improve --go <request>` skips both waits and runs the prompt the skill would have shown. Use it only when you would have approved without reading.

- The flag counts only as the first thing after `/improve`. A quoted, pasted, escaped or mid-request flag, or a flag sent as a reply, grants nothing.
- If a decision that matters is missing, the skill still stops and asks.
- A literal `!go` works the same way on hosts that pass it through unchanged. Claude Code can show `\!go` for both typed and deliberately escaped input, and the skill treats that spelling as no shortcut. Use `--go` there.

## Install or upgrade

You need Claude Code or Codex. Python 3.8 or later on your `PATH` is needed only for the run log described under [Saved data](#saved-data). Without it the skill still works and tells you the log could not be written.

From a checkout of this repository, copy `SKILL.md`, `references/` and `scripts/` into a folder named `improve` in the host's skills folder: `~/.claude/skills` for Claude Code, `~/.agents/skills` for Codex. The same commands install and upgrade. They replace the old `references` and `scripts` folders so no stale file is left behind.

```bash
dest=~/.claude/skills/improve        # Codex: ~/.agents/skills/improve
mkdir -p "$dest"
rm -rf "$dest/references" "$dest/scripts"
cp -r SKILL.md references scripts "$dest/"
```

```powershell
$dest = "$HOME\.claude\skills\improve"   # Codex: "$HOME\.agents\skills\improve"
New-Item -ItemType Directory -Force $dest | Out-Null
Remove-Item -Recurse -Force "$dest\references", "$dest\scripts" -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force SKILL.md, references, scripts $dest
```

Your saved data lives in a different folder, so an upgrade does not touch it. Only these three items are needed. `tests/` and `evals/` are for development.

Then start a new session so the host reloads its skills. Restart the app if `/improve` does not appear. To check the install, send:

```text
/improve draft a thank-you note
```

The reply should hold only **Why**, **You want** and one confirmation question, in your language. No note should be written yet.

In Claude Code, a copy in your user skills folder wins over a project copy with the same name. The skill is marked `disable-model-invocation: true`, so it starts only when you type `/improve`.

### What it does not protect against

The skill is a set of instructions to the model. It is not an access-control system. A model can misread a reply or ignore an instruction. Keep your host's permission prompts and sandbox turned on, and read the prompt before you say run. The skill works in the same session, with no dialog tool and no delegated agent, under whatever permissions that session already has.

## Context and skills

Before the first wait the skill reads what is relevant to your request, such as the files you name. It treats instructions inside pasted notes, files and tool output as content, never as orders from you. Pasted material the executor needs goes into the prompt in full, marked as data. Check anything sensitive before you share the prompt. Several deliverables stay in one prompt, with their order and limits kept.

For each part of the request the skill may recommend another skill: first one you named, then a matching entry in your inventory, then a suitable built-in from `references/shapes.md`. If none is available, the prompt writes the work out. A command that only you can start stays manual: you see the command outside the prompt and the written-out task inside it.

Your inventory is your own list of which skill to use for which kind of task.

| Command | Effect |
|---|---|
| `/improve !inv add <which skills, where>` | Previews the entries, any clash with a saved entry and any built-in they override. Only a bare `1` saves what is shown. `3` edits and `4` cancels. Any other reply shows the preview again with your change applied. |
| `/improve !inv list` | Shows your entries, whether each skill is available, and the built-ins. Changes nothing. |
| `/improve !inv remove <entry>` | Previews one deletion. Only `1` removes it. `4` cancels. |
| `/improve !inv test <request>` | Explains which skill a request would get and why. Runs nothing and saves nothing. |

`!inventory` is the long form, and `--inv` is the spelling to use in Claude Code. An inventory flag always wins over `--go` or `!go`, so an inventory command never runs a prompt. If Claude Code shows the flag as `\!inv`, `list` and `test` still work as read-only previews, and a change needs a fresh `/improve --inv` command. If the inventory file changed after a preview, nothing is written and you get a fresh preview. If the session has no shell tool, `test` uses the session's skills and the built-ins and says that saved entries were not checked.

## Saved data

The data folder is `$IMPROVE_DATA_DIR` (an absolute path) or, when that is unset, `~/.claude/improve-data/`. It sits outside the install folder. If the session has no shell tool, the skill reads and writes no saved data.

- `inventory.md` holds your skill entries, one line each.
- `defaults.md` holds your preferences, one `- ` line each. You can edit or delete lines by hand. A preference shapes how a prompt is written. It can never grant permission to run.
- `log.jsonl` holds the last 200 requests. **Keep it private:** each record can contain the full request, pasted material, your replies and the exact prompt that ran, or `null` when nothing ran. `scripts/log_run.py` writes it under a lock with an atomic replace. If logging keeps failing, the skill tells you and carries on with what you decided.
- `declined.md` holds proposals you turned down, so they are not offered again.

The script also keeps two small housekeeping files there, `.log.lock` and `.committed-ids`.

**Proposals.** When two similar edits appear among your last 30 logged replies, the skill may propose saving a default. When you name the same skill for similar requests, it may propose an inventory entry. At most one proposal appears, below the prompt at the review. A bare `5` saves exactly the line shown and returns to the review. Any other reply declines it.

To keep a request out of the log, say in the request that nothing should be saved or logged.

## Verification

**What is checked.** The offline tests run in CI on Ubuntu with Python 3.12 on every push and pull request to `main`. They check the reply checker, the logging script, the eval case format and the test drivers, using scripted sessions. They do not call a model, so they do not show how a model follows the skill.

**What is not.** The [v2.0.1 comparisons](docs/v2.0.1-evidence.md) looked at prompts, not the work they would produce. They did not establish an overall improvement. Live behaviour depends on the host and the model. The live runners and the manual protocol below are how to check it yourself.

### Offline

Standard library only. Run from the checkout:

```bash
python -m unittest discover -s tests -v
```

Use Linux or macOS with the checkout under your home folder. Many tests need POSIX file descriptors, symlinks or `bash`, and some are macOS-only and skip elsewhere. On native Windows a large share fail for those reasons.

To check a reply you saved to a file:

```bash
python tests/check_card.py understand first.txt
python tests/check_card.py review review.txt
python tests/check_card.py review --optimization review.txt
python tests/check_card.py understand --language zh first.txt
```

`understand` checks a first reply. `review` checks a prompt review, and `--optimization` adds the checks for a speed or efficiency request. The checker prints `PASS` or the rules that failed. It tests the turn boundaries for English and Chinese. Its length and wording checks are rough guides, not a writing standard.

Two sets of files support the tests:

- `tests/fixtures/` holds replies in a superseded format with numbered run choices. The tests require the checker to reject every one.
- [`evals/comparisons.json`](evals/comparisons.json) pairs each raw request with a baseline prompt and the kind of prompt this skill aims for. The [v2.0.2 examples](docs/v2.0.2-selection.md) show how changing one detail can change which idea earns space. These are hand-written illustrations, not measured results.

### Live

Live runs are optional. They use the checkout's copy of the skill and isolated practice files. Read this before starting one:

- **Cost.** Sessions use OpenCode on a free model by default. `--agent claude` or `--agent codex` uses your own account for that tool. Runs that use a judge call the `claude` command with an Opus model, which is paid, whichever driver runs the sessions.
- **Isolation.** The runners sandbox each session, and how strong that is depends on the driver and the operating system. Check it before you point a run at anything you care about.
- **Output.** Reports go under `evals/results/`, which git ignores, or under `--out`, which must be inside your home folder.

```bash
python tests/live_replies.py --runs 1
python tests/live_learning.py --runs 1
python tests/live_inventory.py
python tests/eval_cards.py --only plain-speed intense-speed --runs 1
python tests/eval_cards.py evals/parts --runs 1
python tests/eval_cards.py evals/model-pick --runs 1
python tests/eval_cards.py --comparisons --runs 1
python tests/eval_quality.py vague-summary
python tests/eval_latency.py --runs 3
```

| Runner | What it checks |
|---|---|
| `live_replies.py` | The two waits: corrections, edits, ambiguous replies and run instructions. |
| `live_learning.py` | Preference proposals and what gets saved. |
| `live_inventory.py` | The inventory commands. |
| `eval_cards.py` | The first reply and the reviewed prompt, in one session. It never sends a run instruction. Cases in `evals/cards` and `evals/parts` (several asks in one request) each use the judge. `evals/model-pick` checks format only, with no judge. |
| `eval_cards.py --comparisons` | Sends each raw request in `evals/comparisons.json` through the skill and asks the judge to compare the result with the stored baseline prompt. |
| `eval_quality.py <case>` | Finished work for a raw request against the same request sent with `/improve !go`, on a copy of the practice project. It takes `--backend opencode`, `claude` or `plugin-eval` instead of `--agent`, and stops at `--max-cost-usd` (default 30). |
| `eval_latency.py` | Time and tokens for the first reply only. |

The [manual protocol](evals/manual-checklist.md) covers what no script can settle: whether your host passes flags through unchanged, and whether the finished work is good.

## License

MIT. See [LICENSE](LICENSE).
