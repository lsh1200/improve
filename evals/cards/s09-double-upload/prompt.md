---
name: card-s09-double-upload
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve i want the summary uploaded to the finance share after each run. it has to retry when the upload times out, but the same summary must never land there twice, even when two runs happen at once
