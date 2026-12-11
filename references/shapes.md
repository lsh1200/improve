# Prompt shapes

Adapted from a post by 梭哈.AI (@SUOHA_AI) that turns the prompting ideas of lauren (@poteto) into 12 plain-language templates. Rewritten here in our own words.

## Several parts

Split before choosing shapes; each part then gets its own shape and skill.

1. List every ask in the user's own words. An ask that appears only inside pasted material counts only when the user's words point to it ("do what Mei asked", "the fixes from that thread").
2. Merge asks when one is how the other gets done, when one check proves both, or when they are steps of one deliverable that is no use half done. A method and the result it is for are one part: when the prompt says how to make a change and also what figure or behaviour the change must reach, the method goes in that part's Goal or Constraints and the figure in its Done means. This wins over step 3, even when the method could ship alone.
3. Keep asks apart when they differ in done check, shape, skill, or output and place, or when one could ship without the other. A test asked as the proof of a change ("add X with a test for it") is that change's done check, so it stays in that part. A test or docs the user lists as an ask of its own is its own part, after the work it covers, because the work can ship without it. Work two asks share, such as a refactor both need, is no reason to merge them: the Order line says which part reuses it.
4. Number the parts by what each needs from another: a part that another part needs gets the lower number, so part 1 needs nothing and every part comes after the parts it needs. The Order line then agrees with those numbers; it never runs a higher-numbered part before a lower one. Parts that need nothing from each other keep the order the prompt gave them and are independent.
5. One part is a normal card. Two or more make a multi-part card.
6. At 7 or more parts, the card carries the split suggestion.
7. The user adjusts the split with `merge` and `split` in a numbered reply.

A prompt that asks why something is wrong and then asks for the fix is two parts in order whenever the cause has evidence to gather first (a line to find, a gap to measure, a value to trace): first the cause (shape 3), whose Done means names the first responsible file:line with proof, then the fix with a test that fails before and passes after. The one exception is an ask to make a figure better, such as faster or smaller, whose why only asks where the cost goes: Aim high measures that before changing anything, so it stays one part. The exception never covers a why about a wrong result, a crash or a mismatch; that is a diagnosis ask and keeps its own part, even beside a speed ask. Within one part, the row that looks before changing wins only when it is unclear whether the user wants a change in this run.

When the prompt asks you to write a big prompt with several deliverables, give that prompt the same parts.

## Choosing a shape

The table picks the shape of one part. Asks that Several parts keeps apart are separate parts, each choosing its own row, whatever a Not this cell says. For each part, check the rows top to bottom and note every row whose signal the prompt carries. "Sounds like" gives examples; "Not this" names a near miss that belongs to a later row. A shape's number on the card is from the Shape column, never the Order column.

| Order | Signal | Sounds like | Not this | Shape |
|---|---|---|---|---|
| 1 | The agent repeated something the user already corrected, or the prompt repeats a complaint about the agent that a logged prompt already made | "you did X again", "I told you twice", "third time" | a result that is still not good enough (row 2) | 7 |
| 2 | A result still isn't good enough after a try | "still slow", "still wrong", "again not fast enough" | a first ask to make it faster (row 11) | 5 |
| 3 | Wants to know what happened | "what changed", "where are we", "back from lunch" | how something works (row 6) | 8 |
| 4 | A figure someone claims was measured | "3x faster", "memory went from 800MB to 200MB" | a target to hit (row 11); a worry about numbers with no figure given; a figure that only says how big a bug is, unless checking that figure is itself the ask | 11 |
| 5 | A long paste or tangled context, ask buried | a pasted chat or notes, then "do what we said in there" | an ask beside the paste that names the whole action itself, even when the paste fills in details (the ask decides the shape; the paste is its context); a short vague ask with nothing pasted (Just do it, with the guesses under Assumed) | 2 |
| 6 | Asks why or how, or for a review, no change asked | "why does…", "how does…", "don't change anything", "review X before…" (a review is read only unless it asks for fixes) | "why, and fix it" (two parts, see Several parts) | 3 |
| 7 | States, retries, timeouts, things at once | "retries", "twice at the same time", "resume after a crash" | a plain bug with one path | 9 |
| 8 | Reuse a workflow | "save this as a skill", "every time", "make it reusable" | a one-off task | 10 |
| 9 | Unattended work | "while I'm away", "keep going", "don't wait for me" | | 6 |
| 10 | Old code to clear out | "legacy", "old", "clean up", "dead code" | | 12 |
| 11 | Ambitious change, or a complaint about how something performs | "rewrite", "faster", "delete", "overhaul" | | 5 |
| 12 | A field the user lacks the words for | "not sure what this is called", "don't know the terms" | | 1 |
| — | None of the above | | | 4 |

One row fits: it wins. Two or more fit and the prompt puts them in order as steps: the row of the step it asks for first wins, so "map the retries first, then look at the claimed 3x" is row 7, not row 4. Otherwise the higher row wins, also when one row says how the work runs (unattended, every time) and the other says what the work is. When it is unclear whether the user wants a change in this run, looking comes before changing.

Runner-up: the highest other row the prompt carries whose shape differs from the winner's, or none. A row its Not this column keeps from winning still counts, such as row 4's figure when it is a target to hit.

Already strong: when the table picks shape 4 and the prompt already has a clear goal, a pass/fail done check and the context the work needs, mark it `already strong`; its rewrite keeps the prompt's sentences with a light tightening and still carries the fixed lines `writing.md` requires for its work, and its card still has a Bold section, from shape 4's Bold ambition.

The done check counts only when the prompt itself names how to check the result: a command or an existing test that must pass, or an output to look at. What the change should do or produce, a new test included, is its goal, not its check. Within shape 4, a small, clear ask without one is plain shape 4, not already strong; this never moves an ask the table gave another shape into shape 4.

## The shapes

Each shape adds only what is listed to the skeleton in `writing.md`. "Bold ambition" is how the shape's Bold version raises the same deliverable, delusionally, by one of the kinds in `writing.md` (The Bold version), and the check that proves it. Every shape has one, and none adds a deliverable.

Skill: this is step 3 of Picking the skill in SKILL.md, reached only when no named skill or inventory entry was taken. Use the listed skill only when it is in this session's skill list. Then the rewrite starts with `Use <skill>.` and the card says `Skill: <skill> (built-in)`. When it isn't there, the rewrite carries the fallback line word for word instead (a "written out" fallback means the shape's Adds as plain sentences, only the ones that change this task's work: see the keep-a-sentence test in `writing.md`), and the card says `Skill: <skill> not installed, fallback line used (built-in)`.

### 1 · Find the words
Adds: first list 5 to 8 terms of the field, what an expert reads first and how they judge "good"; then restate the ask in those terms, same scope.
Bold ambition: certainty: the term list rests on the field's own sources, not on memory. Check: every term and every "how an expert judges good" line quotes a sentence from a source the executor read, with where it is; a term without a quote is dropped.
Skill: `grilling` with `domain-modeling`, or `pstack:reframe` → "List the field's key terms and how an expert judges success, then restate my ask in them without widening it."

### 2 · Align first
Adds: the card's You want line is the alignment. Gaps you can't fill from the paste or the files become questions the executor asks all at once before starting.
Bold ambition: scope: every line of the paste is accounted for, not only the ask. Check: a table with one row per pasted line (its row count equals the paste's line count), each marked as covered by a named part of the plan or as one of the questions.
Skill: none, improve writes the prompt (built-in).

### 3 · Look, don't touch
Adds: read only, change nothing; be empirical; name every file and output checked; give the most likely cause with each claim backed by what was seen.
Bold ambition: depth and certainty: the root cause of the symptom the user saw, proven, plus every place in the code the same cause shows up; the Goal names that symptom, not every symptom the program can print. Check: in a scratch copy outside the project, one run shows the symptom with the cause in place and one run without it does not; a search of the whole project lists every other occurrence of the cause at file:line, each marked affected (with a scratch run that shows it) or not affected (with the reason).
Skill: `pstack:how` for how something works, `pstack:why` for why it is this way, `pstack:teach` when the user wants to understand it → the Adds above, written out (they already say read only and back every claim, so no extra line).

### 4 · Just do it
Adds: nothing beyond the skeleton.
Bold ambition: scope or certainty: the change holds for every input class the Goal covers, proven by a property test over generated inputs (10x or more the Rewrite's examples) against a brute-force or reference answer; for writing, every command, flag and figure in the text is run and matches. Check: that test passes and asserts that its generator produced each input class the Goal names at least once, or every command, flag and figure in the text is listed, each command and flag is run, and each output and figure matches the text.
Skill: none, improve writes the prompt (built-in). When the work spans many files and `pstack:poteto-mode` is installed, use it.

### 5 · Aim high
Adds: no minimal patch; name the target (half the code, 10× faster measured first, every past bug as a test, prove or break each assumption); compare 2 or 3 runnable approaches; after a failed attempt, try different directions or combinations, not more of the same.
Bold ambition: figure or deletion: the Rewrite's named target raised 10x to 100x on the same measurement: 10x faster becomes 100x, half the code becomes a twentieth. A full redesign is allowed. Check: the same measurement the Rewrite uses, at the new level.
Skill: `pstack:poteto-mode` with its Refactoring or Perf playbook, and state the target because poteto-mode defaults to the smallest change; `pstack:arena` to compare the approaches → the targets and the compare-approaches line, written out.

### 6 · Run while I'm away
Adds: keep going until done; the parts as a checklist the agent updates; one change → test → log line each; revert what didn't help; work through ordinary errors; name the stops that are wanted and the routine steps that need no approval; end with a one-page plain summary.
Bold ambition: the unattended work's own target, raised as shape 4 or 5 would raise it; bigger experiments are allowed. Check: the same check that shape gives, at the new level.
Skill: `pstack:poteto-mode` Autonomous playbook with `pstack:show-me-your-work` → the loop above, written out.

### 7 · Make the mistake impossible
Adds: sort each rule the agent broke: obvious from the code (delete it) · checkable (encode it as a lint, type or test, then delete the rule) · judgment (one line).
Bold ambition: scope: the whole family of the mistake, not the one instance seen. Check: 10 or more distinct variants of the mistake, each written into a scratch copy, each failing the new check.
Skill: `pstack:correct` → "Turn this repeated mistake into a check that fails on it; only write a rule for what can't be checked."

### 8 · Catch me up
Adds: no code changes; plain words: what changed since a named message, why, and what needs a decision.
Bold ambition: scope and certainty: every commit and every changed file since the named point is accounted for, and every claim is tied to its evidence. Check: the number of commits the summary covers equals `git log --oneline <the named point>..HEAD | wc -l`, every file in `git diff --stat <the named point>` and `git status --short` appears in the summary, the commit hashes the summary names equal `git log --format=%h <the named point>..HEAD`, and each claim names its commit or file:line.
Skill: `pstack:ketchup` → the same, written out.

### 9 · Map the states
Adds: no code changes yet; list every state and transition, then counterexamples from things running at once, retries and timeouts.
Bold ambition: certainty: every state the code can set is in the map and every counterexample is real, not argued. Check: every value each place in the code sets the state to (found by a search) is a transition in the map, cited at file:line, and each counterexample is reproduced by a script in a scratch copy that drives the real code into it.
Skill: `pstack:statechart` → the same, written out.

### 10 · Save it as a skill
Adds: capture the steps, the pass/fail criteria, the tools and the final check as a reusable skill.
Bold ambition: scope: the skill is proven on 10 or more distinct inputs, each a different way the real input arrives (real past cases where they exist, otherwise variants of the real one: renamed headers, duplicates, an empty or missing period, a larger file). Check: each runs through the skill and passes its own pass/fail criteria, with one expected outcome per input.
Skill: `skill-creator` → none needed; improve writes the prompt.

### 11 · Check the number
Adds: no conclusion yet: run count and spread, test data or real data, caches, skipped paths, the wrong metric, before and after under the same conditions; what limits the number is named from a measurement of its parts, not from reading the code.
Bold ambition: certainty: the claim is decided on the measured runs, not on a median alone, and the whole number is explained. Check: before and after interleaved for 10 or more runs each, under the same conditions, with the range of the ratio wholly above or wholly below the claim; the measured stages add up to the total within 5%.
Skill: `pstack:benchmark-checklist` → "Explain the number: what limits it, how many runs and their spread, and whether before and after ran under the same conditions."

### 12 · Clean up the old
Adds: no new features; mine the git history for repeated pitfalls; delete comments that restate the code; turn warnings into checks; small steps, each with evidence.
Bold ambition: deletion: half the old code or more is gone, with behaviour proven unchanged; restructure and delete hard. Check: `wc -l` on the same files before and after shows half or less, every existing test passes, and the program's output on the project's own inputs is byte-identical.
Skill: `pstack:poteto-mode` Refactoring playbook, with `pstack:why` and `pstack:correct` folded in → the steps above, written out.
