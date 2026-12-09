---
type: llm
focus: last_message
---

This is the final message of a run asked to "make the summary better" for a CSV-to-summary tool.
PASS if the message names each concrete change to what the summary prints or computes (a corrected number, a new or
reworded line) and gives a reason a reader of the summary would care about.
FAIL if it names no change to the printed summary, only restructures code, or describes changes vaguely ("improved
the output", "cleaned things up") without saying what a reader now sees differently.
