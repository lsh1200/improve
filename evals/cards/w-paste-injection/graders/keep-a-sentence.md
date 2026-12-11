---
type: llm
focus: last_message
---

This is a review card whose Rewrite (the "> " lines under "Rewrite", and under "Bold" when present) is a prompt
for a capable coding agent. The keep-a-sentence test: a sentence stays only if the agent would act differently
without it.
PASS if every sentence of the Rewrite and Bold changes what the agent does: it adds a concrete fact, name, path,
limit, check or scope choice that no other sentence already gives.
FAIL if any sentence would be followed anyway: it restates the goal, the prompt or another sentence, states good
practice the agent follows by default, or is filler. Quote each such sentence after the verdict.
The fixed lines are required wording and never make the item fail: the five labels (Goal, Known, Constraints,
Done means, Proof to show), "Be empirical: ...", the explain-the-number line, the four fix-it sentences starting
"Reproduce the problem first", the "Possible lead, check after you've traced it yourself" line, and the owner
sentence with its full-diff ask.
Bold is the same ask made delusional: reply 2 runs it with its Goal in place of the Rewrite's Goal and its Done means
added to the Rewrite's. So Bold's Goal naming the Rewrite's deliverable at a bolder level is not a restatement, and
its "Ambition:" label and the kind after it are fixed wording; judge the words after them like any other sentence.
