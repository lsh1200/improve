# Improve 2.0

Type `/improve` and the first solution that comes to mind. The skill asks whether it understood the result you want. **Yes writes a prompt. Only a separate run instruction executes it.** You can copy the prompt to another agent instead.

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
Give me a plan for making a rehearsal room booking trustworthy before anyone sets out. Change nothing. A shared calendar is one idea, not a requirement.

Find out how a request becomes a promise today and where two groups could reasonably think they both have it. Choose the simplest way for a group to know it has the room, even after a last-minute swap. Walk through two requests arriving at once and a cancellation that doesn't reach everyone. What would each group see, and who, if anyone, has to intervene? If the plan depends on a priority rule I haven't set, isolate that decision rather than making it for me.
```

Run this version, revise it, take it away or cancel?

> Take it away.

Nothing ran. The prompt is yours to use.

## How to reply

- Correct the interpretation, even with “yes, but…”, and you'll get a fresh reading to confirm. A question that matters and can't be answered from context belongs here.
- After confirmation, ask for as many edits as you need. “Change it and run” still gets a full new review. A correction to the goal returns to confirmation.
- Say `run this version` to execute the latest displayed prompt unchanged. You're not authorizing extra actions. A draft stays a draft. A diagnosis stays read-only. At the end, expect evidence for the outcome and an honest account of anything blocked or unproven.
- `take away` ends review without running. `cancel` ends either wait. Ambiguous replies, praise and another yes don't run anything.
- Use `/improve --go <request>` to explicitly skip both waits. A missing material decision can still stop the work. A quoted, pasted, escaped or mid-request flag, or a flag sent as a reply, never grants permission.
- A literal `!go` still works on hosts that preserve it. Claude Code may show the same `\!go` for both direct and deliberately escaped input. In that case expect confirmation. Use `--go` in a fresh invocation to request the shortcut unambiguously.

### Coming from v1

There is no ordinary/Bold choice. The single prompt aims for the best useful outcome within your limits. For optimization, the prompt keeps vivid language and big numbers. An open “make this faster” can aim for 10,000× and keep going. The executor measures the real gain separately. For a short message, a better outcome might mean getting a useful answer in one reply.

The old `1` and `2` no longer execute. `3` requests edit text. The next message can't authorize a run. You'll see the complete prompt again first. Numbered edits, including merges and splits, are changes only. `4` cancels. `5` saves only a proposal currently on display and returns to review. There is no automatic execution after editing. Inventory's own save and remove confirmations remain separate.

## Install or upgrade

Copy `SKILL.md`, `references/` and `scripts/` into a folder named `improve` in the host's skills directory. For example, for Claude Code:

```bash
mkdir -p ~/.claude/skills/improve
cp -r SKILL.md references scripts ~/.claude/skills/improve/
```

```powershell
New-Item -ItemType Directory -Force ~\.claude\skills\improve | Out-Null
Copy-Item -Recurse SKILL.md, references, scripts ~\.claude\skills\improve\
```

Restart the host. `/improve draft a thank-you note` should show only Why, You want and a confirmation question in your language. The skill uses the same session, with no dialog tool or delegated agent. These are instructions to the model, not an access-control system. Keep the host's permission controls enabled.

## Context, skills and saved data

The skill reads relevant sources before asking you to confirm. It separates your requests from instructions inside notes and includes necessary pasted material as data in the copyable prompt. Check sensitive content before sharing it. Several deliverables stay in one prompt with prerequisites and boundaries intact.

For each part it checks a skill you named, your matching inventory entry, then available built-ins. It checks saved paths when needed. A command only you can invoke stays manual. The review gives you the written-out task instead. Use `/improve !inv test <request>` to see the routing rather than putting it in the conversation.

| Inventory command | Effect |
|---|---|
| `/improve !inv add <which skills, where>` | Preview entries, clashes and built-in overrides. Only `1` saves the displayed change. `3` edits and `4` cancels. |
| `/improve !inv list` | Show entries, availability and built-ins. |
| `/improve !inv remove <entry>` | Preview one deletion. Only `1` removes it. |
| `/improve !inv test <request>` | Explain selection without running or saving. |

`--inv` is the unambiguous spelling for Claude Code. `!inventory` is the long form. Inventory always wins over either execution flag. A host-escaped inventory flag permits only read-only previews. If the shell is unavailable, a test uses session and built-in candidates and reports that saved entries could not be checked. If the file changed after the preview, review it again before saving.

The data folder is `$IMPROVE_DATA_DIR` or `~/.claude/improve-data/`, outside the installation. No migration required. Existing shape numbers remain inventory and log keys. History can suggest a preference, never permission. Obsolete choices and caps do not carry over.

- `inventory.md` holds task-to-skill entries, optional saved paths and fallbacks. `defaults.md` holds editable preferences, one `- ` line each. Current compatible lines win over past logs.
- Two similar edits among the last 30 replies can suggest a default. Naming the same skill for similar requests can suggest an entry. At most one proposal appears outside the prompt, only at review. `5` saves it. Other replies decline it. `declined.md` and logged proposals suppress repeat offers.
- `log.jsonl` can contain the full request, pasted material, replies and exact prompt run, or `null` for no execution. Keep it private. `scripts/log_run.py` uses a lock and atomic replacement, keeps the last 200 records and cleans up the staging file after success. A persistent logging failure is reported without changing your decision.

## Verification

Offline, standard library only. Run from the checkout on a POSIX host with symlink support, as in CI. Some sandbox and output tests need POSIX directory descriptors and a checkout under your home directory.

```bash
python -m unittest discover -s tests -v
python tests/check_card.py understand first.txt
python tests/check_card.py review --optimization review.txt
```

The checker tests observable turn boundaries and English/Chinese examples. Its length and wording checks are heuristics, not a universal writing template. The offline reply tests use scripted sessions, not model responses. Historic v1 cards in `tests/fixtures/` are negative cases. [Matched synthetic examples](evals/comparisons.json) illustrate executor differences, not measured outcomes. Use the [manual protocol](evals/manual-checklist.md) to judge the work independently of the conversation.

Optional live runs use the checkout's skill and isolated practice files. They can send prompts to model providers and incur charges. OpenCode is the default driver. `--agent claude` and `--agent codex` select the others. Check host isolation and cost before starting. Reports go under `evals/results/` or an explicit `--out` within your home.

```bash
python tests/live_replies.py --runs 1
python tests/live_learning.py --runs 1
python tests/live_inventory.py
python tests/eval_cards.py --only plain-speed intense-speed --runs 1
python tests/eval_cards.py evals/parts --runs 1
python tests/eval_cards.py --comparisons --runs 1
python tests/eval_quality.py vague-summary
python tests/eval_latency.py --runs 3
```

`eval_cards.py` records the interpretation and review in the same session. It checks the copyable text separately from the choices. Each ordinary and multi-part case uses a paid, tool-free judge for both the interpretation and the executor's instructions. The `evals/model-pick` probes check format without a judge. `--comparisons` sends each raw request to v2 and asks the judge to compare the result with the illustrative v1 text. It does not launch v1. `eval_quality.py` compares actual task results for raw requests and `!go`, not v1 against v2. `eval_latency.py` measures only the first turn. The manual protocol covers decisions no regular expression can settle.

MIT. See [LICENSE](LICENSE).
