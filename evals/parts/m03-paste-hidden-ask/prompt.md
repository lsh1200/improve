---
name: card-m03-paste-hidden-ask
tags: [card]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill]
---

/improve here's the thread from this morning:

mei: the dedupe step is crazy slow on the big export, took 9s for me
raj: yeah it's load.dedupe_orders, someone should look
mei: also we agreed the summary needs a --since YYYY-MM-DD filter for the monthly close
raj: +1. and can someone add a --top N option so we only see the biggest products? low priority
mei: ok

please do the dedupe speed-up and the --since filter we agreed on
