---
name: card-m08-needs-the-other
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve add a --json option that prints the summary as json, then write compare.py that takes two of those json files and prints what changed per region. separately, stats.median should raise a clear error on an empty list instead of returning 0
