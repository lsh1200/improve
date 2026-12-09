# Writing the rewrite

The rewrite is plain sentences that cover these parts, in this order, leaving out any part with nothing to say:

- **Goal:** what should be true afterwards.
- **What's already known:** the symptom, repro, links, and the real paths and names from the look-ups.
- **Real constraints.**
- **Done means:** checks that pass or fail on something observable. Always present. "It compiles", "should work" and a time limit never count.
- **Proof to show:** the real output, the value, or a before/after for each check.

Say what must be true, not the steps for getting there.

- Where something can be run or read, add: "Be empirical: base each claim on something you ran or read, and show it."
- No placeholders such as `[...]`, `{...}` or `‹...›`: use the real name, or say what to find out.
- Calm wording, with no CAPS or MUST.
- No thinking instructions, no "show your reasoning", and no role line.

Refresh these lines from Anthropic's prompting guide when it changes, rather than adding model-specific exceptions: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
