---
name: claimed-speedup-improve
tags: [quality]
max_turns: 60
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Edit, Write]
---

/improve !go switched load_orders from DictReader to csv.reader, summary is like 10x faster now. check it and if ok we're done
