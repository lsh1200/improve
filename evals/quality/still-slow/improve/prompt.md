---
name: still-slow-improve
tags: [quality]
max_turns: 60
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Edit, Write]
---

/improve !go added lru_cache to dedupe_orders like we discussed but bench.py still slow, basically no change. pls fix properly this time
