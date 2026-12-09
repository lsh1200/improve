# PROTOTYPE: the 12 prompt shapes (draft for Henry to react to; throwaway branch, never merged)

Answers: [What are the 12 prompt shapes in English?](https://github.com/lsh1200/improve/issues/11)

**Credit.** Adapted from a post by 梭哈.AI ([@SUOHA_AI](https://x.com/SUOHA_AI)) that turns the prompting ideas of
lauren ([@poteto](https://x.com/poteto)) into 12 plain-language templates. Rewritten here in our own words. The original
post says the templates are the author's own design following lauren's logic, not lauren's advice.

Every shape sits on top of the **rewrite skeleton** (goal · what's known · constraints · done means · proof), and
"fix it where it went wrong" is added whenever code changes. A shape only adds what's listed under **Adds**.
**Route** is the skill used when it exists in the session; **Fallback** is the line written instead when it doesn't.
**Every card offers Run bold** (reply `2`); **Bold adds** is what the bold version adds on top.

| # | Shape | Use when | Don't use when | Adds | Bold adds | Route → Fallback |
|---|---|---|---|---|---|---|
| 1 | **Find the words** | A rough idea in a field Henry doesn't know well; answers so far feel shallow | The ask is already clear or takes 5 minutes | Ask first for 5–8 field terms with one-line meanings, what an expert would read first and how they'd judge "good"; then restate the ask with those terms, same scope | Also say what an expert would do differently from what was asked | `grilling` + `domain-modeling` (missing decisions) or `pstack:reframe` (missing words) → "Before doing anything, list the field's key terms and how an expert judges success, then restate my ask in those terms without widening it." |
| 2 | **Align first** | A long paste, voice note or tangled context; automating a routine | Henry already knows the one way to do it | The card's restate is the alignment. Gaps improve can't fill become questions the executor asks **all at once** before starting | Also propose a better way than the one described, before starting | improve itself |
| 3 | **Look, don't touch** | A bug with unknown cause, an unfamiliar project, checking facts | The executor can't reach the real files, logs or system | Read-only; be empirical; name every file and output checked; give the most likely cause, each claim backed by what was seen | Trace every caller and the history; find every place the same cause shows up, not just the first likely one | `pstack:how` (mechanics) · `pstack:why` (history) · `pstack:teach` (both) → "Don't change anything yet. Trace how this actually works from the real files and output, and back every claim with what you saw." |
| 4 | **Just do it** (the default) | Build a feature, fix a bug, process data, make a small tool | Pure taste with no right answer | Nothing beyond the skeleton: one-sentence goal, pass/fail done, real output shown ("it compiles" isn't done) | Aim for the best version, not just one that passes | improve itself; `pstack:poteto-mode` when it spans many files |
| 5 | **Aim high** | Bloated, slow or shaky code; past answers were band-aids; **a result that's "still" not good enough** | — | No minimal patches. Pick the targets that apply: delete half the code with nothing broken, 10× faster (measure first), every past bug as a property test, prove or break hidden assumptions. Compare 2–3 runnable approaches on real numbers. When an earlier attempt fell short: try different directions or combinations of them, not more of the same | Go for all the targets at once and allow a full redesign | `pstack:poteto-mode` Refactoring / Perf playbook; `pstack:arena` to compare approaches → the targets above, written out |
| 6 | **Run while I'm away** | Batch edits, migrations, long tuning | The executor can't check its own results | Keep going until the done check passes; decide reversible things alone; one change → test → one log line (what, why, result); revert what didn't help; end with a one-page plain summary and the decisions left for Henry | Bigger experiments allowed, not just small safe steps | `pstack:poteto-mode` Autonomous / Hillclimb playbook + `pstack:show-me-your-work` → the loop above, written out |
| 7 | **Make the mistake impossible** | The agent repeats a behaviour Henry already corrected; rules files keep growing | A one-off task; a result that isn't good enough yet (that's 5) | Sort each rule: already obvious from code (delete) · checkable by script, lint, type or test (encode, then delete the text) · judgment only (one line). Test kept text against none on a real task | Sweep for the whole family of similar mistakes, not just this one | `pstack:correct` → "Turn this repeated mistake into a lint, type or test that fails on the old mistake; only write a rule for what can't be checked." |
| 8 | **Catch me up** | Coming back to a thread; a reply full of jargon | Henry watched the whole thing | No code changes. Plain words: what changed since ‹named message›, why this approach and not the other, and only the facts Henry needs to decide anything open | Also flag what's risky and recommend the next step | `pstack:ketchup` (rewrite names the starting message) → the line above |
| 9 | **Map the states** | Order or payment flows, retries, approvals, anything concurrent | A static page or one-off script | No code changes yet: draw every state and transition, then hunt concurrency, retry and timeout cases for concrete counterexample paths (double charge, double notice, stuck state) | Turn each counterexample into a test that fails today | `pstack:statechart` → the line above |
| 10 | **Save it as a skill** | A workflow just worked and will be reused | It won't be needed again | Capture the agreed steps, pass/fail criteria, tools and final check as a reusable skill; future runs follow it instead of improvising | Add a check that proves the skill works on a real case | improve itself (`skill-creator` where installed) |
| 11 | **Check the number** | A claimed speed-up or "it's better now" | No number is involved | No conclusion yet: run count and spread, test data vs real data, rule out warm caches, skipped paths and wrong metrics, same-condition before/after with real output | Re-run the measurement properly instead of only checking the claim | `pstack:benchmark-checklist` → the explain-the-number line |
| 12 | **Clean up the old** | A long-lived codebase full of workarounds and stale comments that agents keep copying | An early draft still taking shape | No new features. Mine git history, past fixes and reviews for repeated pitfalls; delete comments that restate code; turn real warnings into checks; list workarounds to delete vs restructure; small steps, each with run evidence | Restructure and delete hard, not just tidy | `pstack:poteto-mode` Refactoring, with `pstack:why` and `pstack:correct` folded into the goal → the steps above |

## Choosing a shape

1. **Strong signals win, in this order:** the agent repeating a behaviour Henry already corrected ("you did X again",
   "still using the old name") → 7 · "still / again" about a result that isn't good enough yet ("still slow", "still
   looks off") → 5 · "what changed / where are we" → 8 · a claimed number → 11 · a long paste or tangled context → 2 ·
   "why / how does / what's going on" with no ask to change → 3 · states, retries, concurrency → 9 · "save this / every
   time" → 10 · "while I'm away / keep going" → 6 · "old / legacy / clean up" → 12 · "rewrite / faster / delete /
   overhaul" → 5 · a field Henry lacks words for → 1.
2. **Otherwise shape 4.**
3. **Two fit:** take the one that matches the *next* action (look before change, so 3 beats 5), and show the other as
   the runner-up on the card.
4. **Already good:** the prompt has a clear goal, a pass/fail done check and the context needed → shape 4, marked
   "already strong"; only tighten it and add the code lines if missing.
