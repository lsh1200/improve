# PROTOTYPE: improve v1 review card (throwaway, never merged)

Answers: [What should the review screen look like?](https://github.com/lsh1200/improve/issues/6).
Settled contents and buttons: [How should improve's stages fit together?](https://github.com/lsh1200/improve/issues/5).
These are hand-written mock cards. No improve logic runs. Pressing a button does nothing real.

## Layout under test

1. Header line: shape · runner-up · route
2. **Why**: reasoning, assumptions, look-ups (always shown)
3. **You want**: the restate
4. **Rewrite**: the faithful version, in a quote block
5. **Bold**: only when the shape suits it
6. **Words**: only when the prompt lacks the field's terms
7. Dialog: Run / Run bold / Edit / Cancel (the option previews repeat each rewrite, to test whether they render)

---

## Case A: vague one-liner

Raw: `make the budget update faster`

**/improve** · Speed-up (shape 5) · runner-up: Standard task (4) · via `pstack:poteto-mode` (Perf playbook)

**Why:** "faster" with no target is an improvement ask, so the bold version is offered. **Assumed:** "budget update" means your monthly `/budget-update` run, and "faster" means total wall-clock time for one month. **Looked up:** `~/.claude/skills/budget-update/SKILL.md` (copies Kelly's Cost Income Schedule into each project's Form 1 Expenses sheet through Excel COM). No timing data was found.

**You want:** the monthly budget update to take less of your time, with every Form 1 coming out exactly as it does now.

**Rewrite**
> Use `pstack:poteto-mode` (Perf playbook) on the `/budget-update` skill in `~/.claude/skills/budget-update`. Be empirical: time one full run on last month's files first, step by step, and find where the time actually goes before changing anything. Then cut that cost at its source. Done means: every project's Form 1 Expenses sheet is cell-for-cell identical to the current output for the same month, and you show a before/after timing table from real runs (3 runs each, same files).

**Bold**
> Same as above, but the target is a full monthly run in under 60 seconds, or at least 10× faster. Treat Excel COM round-trips, repeated workbook opens and the per-row category lookup as suspects, and compare two runnable approaches on real timings before choosing one.

**Words:** *wall-clock time* (total time you wait) · *hot path* (the few steps where most time goes) · *COM round-trip* (each call from Python into Excel, slow when done per cell) · *batch write* (write a whole range in one call)

---

## Case B: long messy paste

Raw: `/improve` followed by about 40 lines of a pasted WhatsApp chat with a site engineer arguing about strut quantities, ending "sort this out and update the measurement".

**/improve** · Messy context (shape 2) · runner-up: Investigate (3) · via improve itself (no skill fits restate-then-ask)

**Why:** a long paste plus a vague "sort this out" is the misreading risk shape 2 is for. **Assumed:** "the measurement" is the current ERSS strut takeoff. **Looked up:** `fill-measurement-template-from-bluebeam-annotation` skill. 3 gaps couldn't be filled.

**You want:** the strut quantities in the measurement to match what you and the site engineer agreed in the chat, with the disputed rows settled.

**Rewrite**
> Read the chat below. Before changing anything, ask me these three questions together, then wait: (1) Which file is the current measurement? (2) For the levels where you two disagree, whose figure stands? (3) Should the Bluebeam PDF be re-annotated, or only the Excel? Then update only the agreed rows with `fill-measurement-template-from-bluebeam-annotation`. Done means: a before/after table of every changed row, with the chat line that justifies each change. <chat>…pasted chat…</chat>

(No bold version: it doesn't suit shape 2. No words: the prompt already uses the field's terms.)

---

## Case C: already good

Raw: `In ~/.claude/skills/improve, run python -m pytest tests and fix any failing test at its cause; show me the passing output.`

**/improve** · Standard task (shape 4) · already strong

**Why:** it already has a target, an action and proof. I only added the "fix where it went wrong" lines. **Looked up:** nothing.

**Rewrite**
> In `~/.claude/skills/improve`, run `python -m pytest tests`. Fix each failure where it first went wrong, not where it showed up, and don't special-case a test to make it pass. Done means: show the full passing pytest output.
