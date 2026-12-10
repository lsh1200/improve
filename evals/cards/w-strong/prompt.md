---
name: card-w-strong
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve Add a --top N option to csvsummary so the By product list shows only the N products with the highest revenue, highest first. `python -m csvsummary data/orders.csv --top 3` must print exactly 3 lines under By product, and tests/test_report.py needs a test for it that fails before the change.
