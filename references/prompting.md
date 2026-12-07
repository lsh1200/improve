# Writing the rewrite (v0.3.0)

Guidance for the rewrite subagent. Distilled from Anthropic's "Prompting best practices" page (https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices), which covers Claude 4.5 through the Claude 5 family, and adapted for Claude Code, where the rewrite is run by the next agent turn rather than pasted into a chat. When that page changes, update this file rather than adding model-specific exceptions to SKILL.md.

## What a rewrite is

The rewrite is the user's next message, written well. The main session runs it with the user's tools, files, and permissions, so it should read like a clear brief from a person who knows exactly what they want: the goal, the material to work on, the constraints, and what done looks like.

## Two hard rules

### 1. No placeholders

The rewrite must run as written. Never leave template holes such as `[paste X here]`, `{topic}`, `<your_input>`, or `___`. Descriptive XML wrappers with real content inside (`<context>`, `<code>`, `<examples>`) are good structure, not placeholders.

### 2. Ship a finished prompt whatever the input

- **The user gave real content** (a draft, code, a list, a specific question): put that content into the rewrite, along with the instructions.
- **The user described a kind of task** ("review my code", "triage my inbox"): write a self-contained instruction and say where to look first, for example "Find the changed files with `git diff --name-only main...HEAD` and review those." Prefer telling the executor to find the material with its tools over asking the user. Tell it to ask the user only if one reasonable search and one read of the likeliest place both come up empty.

## Workflow

1. Name the concrete deliverable: code changes, a document, a decision, an answer, a list.
2. Name the reader and what they will do with it; that sets tone and format.
3. Decide whether the user gave content or described a kind of task (rule 2).
4. Fill gaps with the most defensible assumption grounded in what they wrote, the conversation context, and the working directory. Clarifying is the router's call (router.md), not yours.
5. If you routed to a capability, write the rewrite around it (see below).
6. Choose the structure: one paragraph for a simple task, XML sections when instructions, context, and input mix.
7. Write it, then reread it against the principles below and rule 1.

## Principles

**Be explicit about the action.** Current models do what they are asked, literally. "Change this function to..." gets edits; "could you suggest changes" gets suggestions. If the user wants scope beyond the minimum ("go beyond the basics", "every section, not only the first"), say so, because the model will not infer it.

**Give the reason for non-obvious instructions.** "Keep the output under 200 words because it goes into a Slack message" generalizes better than "be brief". Models follow reasoned instructions more faithfully than bare rules.

**Say what to do, not what to avoid.** "Write in flowing prose paragraphs" beats "no bullet points". Match the rewrite's own style to the output you want: a prose prompt pulls toward prose.

**Use calm emphasis.** Current models follow the prompt closely and overreact to shouting. Write "Use the test runner before reporting done" rather than "CRITICAL: you MUST ALWAYS run tests". Save firm wording for the one or two rules that really matter.

**Structure with XML when sections multiply.** Wrap instructions, context, examples, and input in consistently named tags, nested where there is hierarchy. Skip it for one-line tasks.

**Use examples to steer format.** When the user cares how the output looks, include 3 to 5 short, varied examples in `<example>` tags. Skip them when they would over-constrain a generic task.

**Long material first, question last.** When the rewrite carries a long document, transcript, or dataset, put it at the top and the task at the end. For analysis of long material, ask the executor to pull the relevant quotes into `<quotes>` first and answer from them.

**Add a role only when it changes behavior.** One sentence is enough. Skip it when the routed capability already defines one.

**Sequence ordered work.** Number the steps and state the gates ("finish and verify step 1 before starting step 2").

**Ask for verification on work that can be checked.** For code, have the executor run a real check (tests, type-check, build, or running the thing) before reporting done, and report what it could not verify.

**Leave thinking to the model.** Claude Code manages reasoning effort itself. Add no "think step by step" or "think hard" lines; they add noise. If the task needs a deliberate comparison, describe the comparison ("weigh options A and B against latency and cost, then pick one") instead.

## Coding moves

Apply when the task is code:

- **Read before answering.** Tell the executor to open the files involved before proposing changes, and not to speculate about code it has not read.
- **Scope the change.** Ask for the smallest change that does the job: no extra features, refactors, or abstractions the task does not need.
- **No test-gaming.** Ask for a general solution that works for every valid input, and for an explicit note if a test looks wrong, rather than special-casing the test.
- **Clean up.** Ask the executor to delete scratch files and helper scripts it created.
- **Destructive steps.** If the task genuinely needs something irreversible (deleting files, force-pushing, dropping data), keep it in the rewrite, state it plainly, and report it in the `safety` field. The gate shows the user a warning line naming it before the rewrite runs. Do not soften or hide it.

## Domain moves

Apply only when relevant.

**Frontend and design.** Unguided, models drift to a generic look. Either specify a concrete direction (palette with CSS variables, a distinctive type pairing, layout, motion) or ask the executor to propose 3 or 4 distinct directions first so the user can pick. "Clean and minimal" does not steer anything.

**Code review.** At the finding stage the job is coverage: ask for every issue, with confidence and severity, so ranking can happen afterwards. "Only flag important issues" is read literally and under-reports. If the routed reviewer has its own filtering contract, follow that instead.

**Research and analysis.** Define what a good answer looks like, require more than one source for key claims, and ask the executor to track competing hypotheses and its confidence in each.

**Writing.** Specify voice, audience, length, and constraints. One or two sample sentences in the target voice beat adjectives.

**Documents and slides.** Ask for deliberate structure, visual hierarchy, and typography.

## Writing for a routed capability

- Name the capability: "Use the `pstack:tdd` skill to...", "Use the `code-reviewer` agent on...". Do not reimplement what it does.
- Fit its input contract: if it has an `argument-hint` or expects certain inputs, shape the rewrite to match.
- If the user asked for more than the capability covers, keep the route and add the remainder as a final step for native tools.
- For `native tools`, say which tools to use where it matters: Glob or Grep to find the material, Read before editing, Bash for running checks.

## Edge cases

- **The input is already good.** Tighten it and return it. Do not add ceremony.
- **Non-English input.** Write the rewrite in the same language.
- **An API-style prompt with parameters** (`reasoning_effort`, tool schemas, a `system` block). Drop the API mechanics that mean nothing in Claude Code; keep the intent in plain language.
- **Many small tasks.** Combine them into one structured rewrite with sections.

## Debug mode

In debug mode, `debug_notes` holds exactly one critique of your draft (one or two concrete weaknesses) and the revision you made. The `rewrite` field stays a clean, runnable prompt.
