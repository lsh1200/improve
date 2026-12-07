---
description: Run /improve with !debug — prints the rewrite and the subagent's critique-and-revision notes before executing.
argument-hint: <raw prompt>
---

Invoke the `improve` skill via the Skill tool. Pass these arguments exactly, with `!debug` prepended so the gate prints the rewrite and the subagent's `debug_notes` before it runs:

!debug $ARGUMENTS
