---
name: card-m07-seven-asks
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve wishlist for csvsummary, all of these:
- --region NAME to show one region
- --since YYYY-MM-DD to drop older orders
- --csv FILE export of the summary
- --top N to show only the N biggest products
- --json to print the summary as json
- make the dedupe fast on the 40k-row bench
- show the average order next to the median
