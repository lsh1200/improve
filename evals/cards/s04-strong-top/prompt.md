---
name: card-s04-strong-top
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve Add a `--top N` option to the csvsummary command that limits the "By product:" block to the N products with the highest revenue, sorted by revenue descending. Without the option the output stays exactly as it is now.

Constraints: N must be a positive integer; anything else exits with a clear error and code 2. Standard library only.

Done means: `python -m csvsummary data/orders.csv --top 3` prints three products sorted by revenue, `python -m csvsummary data/orders.csv` prints byte-for-byte the same output as before the change, `--top 0` and `--top abc` exit with code 2, and `python -m unittest discover -s tests -t .` passes with a test for each of these.

Proof: the commands with their output and the test run.
