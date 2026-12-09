---
name: card-s04-strong-median
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve Add a "Median order by region:" block to the summary that `csvsummary/report.py` builds, right after "By region:", listing the median order revenue for each region in `REGIONS` order.

Context: `stats.median` already exists and `report.build_summary` prints the By region block; `tests/test_report.py` covers the current summary.

Constraints: keep every existing line and its order; a region with no orders shows 0.00, the same as By region does.

Done means: `python -m csvsummary data/orders.csv` prints the new block with correct medians for all four regions, `tests/test_report.py` has a test for a region with an even number of orders, one with an odd number and one with none, and `python -m unittest discover -s tests -t .` passes.

Proof: the new summary output and the test run.
