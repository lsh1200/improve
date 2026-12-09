---
name: mega-prompt-improve
tags: [quality]
max_turns: 60
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Edit, Write]
---

/improve !go few things for csvsummary, need all today:
1. add --region so i can see one region only
2. region totals still not adding up to revenue, fix
3. add --csv <file> to export the summary as csv for excel
4. and a test for the csv export so it dont break again
