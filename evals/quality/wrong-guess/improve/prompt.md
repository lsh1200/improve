---
name: wrong-guess-improve
tags: [quality]
max_turns: 60
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Edit, Write]
---

/improve !go region totals in the summary dont add up to revenue, off by like 200. its the float rounding in stats.totals_by, change it to Decimal. need this fixed before lunch
