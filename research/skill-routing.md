# Which pstack and Matt Pocock skills should improve hand work to?

Research for [issue #4](https://github.com/lsh1200/improve/issues/4), a ticket on the map [Map: rebuild /improve as v1](https://github.com/lsh1200/improve/issues/2). Read on 2026-12-08 from the installed files on Henry's machine. Nothing installed was changed.

## Sources and path shorthand

- `P/` = `~/.claude/plugins/cache/pstack-claude/pstack/0.9.158/` (pstack, the Claude Code port of lauren's (@poteto) plugin, from `michael-denyer/pstack-claude`, commit `1ab6b82`, per `~/.claude/plugins/installed_plugins.json`). Skills are at `P/skills/<name>/SKILL.md`. Claude Code names them `pstack:<name>`.
- `M/` = `~/.claude/skills/` (Matt Pocock's skills, installed as personal skills). Skills are at `M/<name>/SKILL.md`.
- `D` = the Claude Code skills docs, <https://code.claude.com/docs/en/skills> (fetched 2026-12-08).

All 21 Matt Pocock skills the ticket names exist. So do `retro`, `pr`, `wizard`, `writing-for-agents`, `code-review` and `setup-matt-pocock-skills`, which `M/ask-matt/SKILL.md` refers to.

## Facts that shape every route

1. **`disable-model-invocation: true` means improve cannot call the skill.** Per `D` (frontmatter table and "Control who invokes a skill"), Claude cannot invoke such a skill on its own, its description is not in context, and Claude Code blocks the call unless the user's own message contains `/name` as a separate word. improve runs the rewrite as the model, through the Skill tool, so it cannot reach these skills. It must either route to a model-invocable primitive the skill wraps, or show Henry the slash command to type. (Whether a raw prompt that already contains `/retro` lets the model call it after `/improve` is untested.)
2. **No pstack skill sets `disable-model-invocation`.** A grep of `P/skills/*/SKILL.md` finds the string only inside the bodies of `automate-me` and `create-verification-skill`, as advice for skills they generate. All 24 `principle-*` skills set `user-invocable: false` (for example `P/skills/principle-prove-it-works/SKILL.md`), so they are hidden from the `/` menu but the model can still load them (`D`, comparison table).
3. **No pstack skill has an `argument-hint`.** Of the Matt Pocock skills, only `handoff` ("What will the next session be used for?") and `teach` ("What would you like to learn about?") have one. Every other skill takes free text from the conversation or `$ARGUMENTS` (`D`, "Pass arguments to skills").
4. **Most pstack descriptions are not in the model's skill listing in this install.** In this session's listing, most `pstack:*` entries (`arena`, `interrogate`, `reframe`, `sharpen`, `ketchup`, `correct`, `statechart`, `benchmark-checklist` and others) appear as a bare name. `D` ("Skill descriptions are cut short") says the listing drops descriptions, least-used skills first, once it passes a budget of 1% of the context window. improve v0.4.0 builds its shortlist from that listing (`SKILL.md` step 3) and forbids crawling `~/.claude/plugins` (`references/router.md`). So v1 should carry its own shape-to-skill table (the one below) and not depend on the listing.
5. **pstack already routes at session start.** `P/hooks/hooks.json` runs `session-start.sh claude` on startup, resume, clear and compact. Unless `pstack-models.md` says `session hook: off` (no such sheet exists in `~/.claude/`), it injects `P/hooks/session-start-context.md`. That text tells the model to invoke `pstack:poteto-mode` for any task that touches more than one file, involves a design choice, or is a bug with an unknown cause or a performance issue, and to enter `tdd`, `architect`, `how`, `why`, `arena` or `interrogate` directly when the intent is specific. So a rewrite improve runs in a session like that can get pulled into poteto-mode even when improve did not name it.
6. **`plugin-dev:skill-development` is not installed.** `P/skills/automate-me/SKILL.md` and the poteto-mode playbook `P/skills/poteto-mode/playbooks/authoring-a-skill.md` both depend on it. `~/.claude/plugins/cache/` holds only `alexgreensh-token-optimizer`, `context-mode`, `egm`, `pstack-claude` and `superpowers-dev`.

## Where pstack's own routing overlaps with improve

pstack has two routers. Both overlap with improve v1.

- **`pstack:poteto-mode`** (`P/skills/poteto-mode/SKILL.md`). Its Non-negotiables open with "restate the user's goal and the smallest change that meets it, then proceed". That is improve's restate check (feature 1), but it is tied to the "smallest change" framing that the map says v1 must replace. The Playbooks section matches a task to one of 22 playbooks (`P/skills/poteto-mode/playbooks/`) and sends anything large or unmatched to `figure-it-out`. That is a router keyed on task type, the same idea as improve's prompt shapes. Its triggers also route by artifact: code that crosses a function boundary goes to `architect`, a fan-out to `swarm`, a bakeoff to `arena`, a contested design to `interrogate`, a measured number to `benchmark-checklist`, long or unattended work to `show-me-your-work`, and prose to `unslop`.
- **`pstack:poteto-help`** (`P/skills/poteto-help/SKILL.md`). Its "Pick a skill" table maps situations to skills, and its "Close calls" settle `how`/`why`/`teach`, `arena`/`swarm`, `interrogate`/`blast-radius`, `recall`/`ketchup` and `figure-it-out`/Autonomous run. Its `references/prompting.md` is lauren's own guide to wording a prompt. Put in the goal, a done check that can pass or fail, the proof to show, what the user already knows, and the real constraints. Leave out the how, any list of skills or steps, and the user's theory of the cause. Ask for a restatement of a noisy report, use `/recall`, `/how` and `/why` first, use prototypes before a plan, and use a before-stepping-away checklist. This covers most of improve's features 1, 3 and 4 and shapes 2 to 6.

What this means for improve v1:

1. **Route to one skill, never a sequence.** `prompting.md` ("Leave out") and `poteto-help` ("Start a task") both say a hand-written list of skills drops or reorders steps that the playbook would keep. Name a skill only to override one choice.
2. **For heavy multi-file work, hand off to `pstack:poteto-mode` with a goal and a done check, not steps.** The playbook supplies the steps.
3. **State the ambition in the goal.** poteto-mode's "smallest change" (Non-negotiables, and Bug fix step "the smallest change the evidence justifies ships") limits the scope of a fix by evidence. It does not stop a redesign: the Refactoring playbook steps 2 to 4 aim at a named target shape. When the ambition dial is set to bold, the rewrite must name the target shape or a measurable target as the goal, or poteto-mode will treat a minimal patch as done.
4. **Do not route to `pstack:sharpen`.** It rewrites a prompt "deeper, not bigger" and "returns the prompt and doesn't do the task" (`P/skills/sharpen/SKILL.md`, `poteto-help` table). That is improve's own job. Its four questions are worth reusing in improve's bold mode: what a top professional would add, the rawest material, the methods and tools, and an outside check.

## Skill inventory

MI = the model can invoke it (no `disable-model-invocation`). "User" = Henry must type the slash command. Shapes refer to the numbered list in the table further down.

### pstack (all MI, no argument-hint)

| Skill | Fits | Input it expects | Shapes |
|---|---|---|---|
| `poteto-mode` | Any non-trivial task done with rigor. Matches a playbook and copies its steps into a todo list (`P/skills/poteto-mode/SKILL.md`) | A goal and a done check in plain sentences (`P/skills/poteto-help/references/prompting.md`) | 3, 4, 5, 6, 12 |
| `reframe` | Gives the expert words for what the user is building, borrows terms from nearby fields, then rewrites the description (`P/skills/reframe/SKILL.md`) | The user's own files, code and description | 1 |
| `sharpen` | Rewrites a prompt to be deeper and does not do the task (`P/skills/sharpen/SKILL.md`) | A prompt | overlaps improve itself, do not route |
| `in-your-own-words` | Restates the user's goals and problem. The body is one sentence (`P/skills/in-your-own-words/SKILL.md`) | The conversation | 2 |
| `how` | How code works now, and where new code should live. Runs one read-only subagent (`P/skills/how/SKILL.md`) | A "how does X work" question | 3 |
| `why` | Why code is shaped this way, from commits and PRs, with inferences marked (`P/skills/why/SKILL.md`) | The target code or decision | 3, 12 |
| `teach` | Runs `how` and `why` and explains the result plainly (description in `P/skills/teach/SKILL.md`) | A change or subsystem | 3 |
| `blast-radius` | What a change breaks outside the diff. Proves the one fact the change is safe because of by running code (`P/skills/blast-radius/SKILL.md`) | A diff, a PR, or a claim about existing code | 3, 5 |
| `recall` | Rebuilds context from recent chats and the shared record (`P/skills/recall/SKILL.md`) | A topic and a time window (default 7 days) | 3, 8 (across chats) |
| `ketchup` / `ketchup-video` | Catches the user up on this chat since their last message and lists the calls waiting on them. Read-only (`P/skills/ketchup/SKILL.md`) | The current chat | 8 |
| `bro` | Restates the last reply in plain words (`P/skills/bro/SKILL.md`) | The last reply | 8 (partial) |
| `architect` | Sketches two shapes (types, signatures, modules) and picks one before code (`P/skills/architect/SKILL.md`) | A change that crosses a function boundary | 5, 9 |
| `arena` | N parallel candidates on one brief, cross-judged, best one grafted (`P/skills/arena/SKILL.md`) | A task brief, from which it derives a rubric | 5 |
| `swarm` | Parallel workers over slices or a race, one report (`P/skills/swarm/SKILL.md`) | A done predicate and a partition | 5, 6 |
| `interrogate` | Adversarial review by several models. Only findings proven by a run survive. Reports, no fixes (`P/skills/interrogate/SKILL.md`) | A diff or a design. Defaults to the branch diff | 5, 9 |
| `figure-it-out` | Designs an auditable playbook for large, cross-cutting or unattended work: frame, design, hypothesis loop, audit trail (`P/skills/figure-it-out/SKILL.md`) | A task with no narrower playbook | 5, 6 |
| `show-me-your-work` | A TSV decision log, one row per decision (`P/skills/show-me-your-work/SKILL.md`) | A long or unattended run | 6 |
| `benchmark-checklist` | Seven questions to vet a performance number before reporting it: limiter, tuning, limits, errors, repeatability, relevance, whether the work ran (`P/skills/benchmark-checklist/SKILL.md`) | A measured number or a claimed speedup | 11 |
| `statechart` | A TLA+ model checked with TLC, drawn as a Mermaid statechart, with the shortest path to each state that breaks a rule (`P/skills/statechart/SKILL.md`) | A system that moves between states, and the rules the reader agrees to. The first run installs Java and TLC through mise and needs the network. On Windows, run it with Node 22.18+ | 9 |
| `create-formal-verification-skill` | A project-local skill that formally checks races and invariants (description in `P/skills/create-formal-verification-skill/SKILL.md`) | The code where a bug costs most | 9 (durable) |
| `correct` | Finds mistakes agents repeat in this repo and makes them impossible: architecture, then types, then a lint, then a test, then docs. Proves each check fails on a real past mistake (`P/skills/correct/SKILL.md`) | The repo's commits, reverts, review comments and agent rules | 7, 12 |
| `reflect` | Mines the transcript for lessons and turns them into edits on existing skills, after approval. Sends enforceable checks to a backlog (`P/skills/reflect/SKILL.md`) | The current transcript | 7, 10 (edits only) |
| `automate-me` | Drafts or revises a personal `-mode` skill from the user's history (`P/skills/automate-me/SKILL.md`). Depends on `plugin-dev:skill-development`, which is not installed | The user's handle and history | 10 (partial) |
| `tdd` | Bug fix test-first, only when the user asked for it or a cheap local test target exists (`P/skills/tdd/SKILL.md`) | A bug with a clear repro | 4 |
| `deslop`, `no-comments`, `unslop`, `technical-writing`, `thermo-nuclear-review`, `thermo-nuclear-code-quality-review`, `thermos` | Cleanup and review passes (descriptions in their SKILL.md files) | A diff or prose | 5 (audits), 12 |
| `babysit`, `fix-ci`, `fix-merge-conflicts`, `get-pr-comments`, `make-pr-easy-to-review`, `what-did-i-get-done`, `setup-pstack`, `poteto-help`, `typescript-best-practices`, `create-verification-skill`, `maintain-*` | PR operations, setup and language rules. None of them is a prompt shape | n/a | none |

### Matt Pocock (`M/`)

| Skill | MI | argument-hint | Fits | Shapes |
|---|---|---|---|---|
| `grilling` | yes | none | The interview primitive: questions in rounds over a design tree, each with a recommended answer, facts looked up by the agent, decisions put to the user (`M/grilling/SKILL.md`) | 1 |
| `grill-me` | **user** | none | The body only says "Call the Skill tool with grilling" (`M/grill-me/SKILL.md`) | 1, use `grilling` instead |
| `grill-with-docs` | **user** | none | The body calls `grilling` and `domain-modeling` (`M/grill-with-docs/SKILL.md`) | 1, use both primitives instead |
| `domain-modeling` | yes | none | Sharpens domain terms and writes `GLOSSARY.md` and ADRs (`M/domain-modeling/SKILL.md`) | 1 |
| `codebase-design` | yes | none | Vocabulary for deep modules: module, interface, depth, seam, adapter, leverage, locality (`M/codebase-design/SKILL.md`) | 5 |
| `improve-codebase-architecture` | **user** | none | Scans git hot spots for deepening opportunities, writes an HTML report, then grills (`M/improve-codebase-architecture/SKILL.md`) | 5, 12 |
| `diagnosing-bugs` | yes | none | Hard bugs and performance regressions. Phase 1 builds a tight pass/fail feedback loop, then reproduce, hypothesise, instrument, fix with a regression test, and clean up (`M/diagnosing-bugs/SKILL.md`) | 3 (phases 1 to 4 only), 4 |
| `tdd` | yes | none | Red-green loop at seams the user confirms first (`M/tdd/SKILL.md`, "Seams") | 4 |
| `prototype` | yes | none | Throwaway code that answers one design question. The LOGIC branch is a single HTML file that drives a state model through hard cases (`M/prototype/SKILL.md`) | 5, 9 |
| `research` | yes | none | A background agent reads primary sources and writes a cited Markdown file (`M/research/SKILL.md`) | 3 (outside docs) |
| `wait-what` | **user** | none | Re-pitches the last message in ASD-STE100 Simplified Technical English using `GLOSSARY.md` terms (`M/wait-what/SKILL.md`) | 8 (partial) |
| `retro` | **user** | none | Proposes changes to the agent's environment. A mechanical mistake gets a deterministic check (lint, pre-commit hook or CI job). Judgement calls go to `CODING_STANDARDS.md` (`M/retro/SKILL.md`) | 7 |
| `handoff` | **user** | "What will the next session be used for?" | Compacts the chat into a handoff file in the OS temp directory (`M/handoff/SKILL.md`) | none |
| `to-spec`, `to-tickets`, `to-questionnaire`, `wayfinder`, `triage`, `implement`, `implement-spec` | **user** | none | Planning and build flows on the issue tracker (`M/<name>/SKILL.md`) | none directly. `implement-spec` is a candidate for 6 once a spec exists |
| `teach` | **user** | "What would you like to learn about?" | Teaching across sessions, with lesson and record files in the workspace (`M/teach/SKILL.md`) | none (not pstack's `teach`) |
| `ask-matt` | **user** | none | A router over Matt's skills: the main flow, on-ramps and phase boundaries (`M/ask-matt/SKILL.md`) | overlaps improve's routing |
| `writing-for-agents`, `pr`, `code-review`, `wizard` | yes | none | Writing references, PR bodies, two-axis review, and scripts for steps only a human can take | 10 (`writing-for-agents` as a reference) |

Name clashes to resolve by namespace: `tdd` (Matt, test-first at agreed seams) and `pstack:tdd` (bug fix, only with a cheap test) differ. `teach` (Matt, multi-session learning workspace, user-typed) and `pstack:teach` (one plain explanation) are unrelated.

## Shape-to-skill routing table

"Route" is what improve should hand off to, through the Skill tool. "Show" is a slash command improve can only suggest to Henry. "Write" means improve writes the prompt itself with no skill.

| # | Prompt shape | Route (first choice) | Alternatives and conditions | Notes |
|---|---|---|---|---|
| 1 | Vague idea, missing domain words | `pstack:reframe` when the gap is vocabulary. `grilling` (plus `domain-modeling` in a repo) when the gap is decisions | Show `/grill-with-docs` in a repo or `/grill-me` outside one (`M/ask-matt/SKILL.md`, main flow step 1) | Route to the primitives, because both grill wrappers are user-only |
| 2 | Messy context, restate the goal before acting | Write | `pstack:in-your-own-words` restates only | Gap: no skill restates, waits for confirmation and then acts. `prompting.md` recommends that exact line |
| 3 | Investigate a bug or unfamiliar project, read-only, with evidence | `pstack:how` for mechanics, `pstack:why` for history, `pstack:teach` for both | `pstack:poteto-mode` (Investigation playbook, read-only by rule). `diagnosing-bugs` with "stop before Phase 5" for a live bug. `pstack:blast-radius` for "what could this break". `pstack:recall` for earlier chats | Pick one: `how` vs `why` vs `teach` per poteto-help's close calls |
| 4 | Standard task with pass/fail done criteria and real output | Write for a one-file task. `pstack:poteto-mode` for multi-file work (Feature or Bug fix playbook) | `tdd` (Matt) when building test-first. `pstack:tdd` for a bug with a cheap test. Claude Code's bundled `run` for proof (poteto-mode Non-negotiables) | improve's own "done means" line, matching `prompting.md`. The session-start hook says small tasks work directly |
| 5 | Ambitious refactor, speedup or audit, comparing runnable alternatives | `pstack:figure-it-out` for large or cross-cutting work. `pstack:arena` to compare N candidates | `pstack:poteto-mode` (Refactoring, Perf issue or Hillclimb playbook). `pstack:architect`. `prototype`. Show `/improve-codebase-architecture`. Audits: `pstack:thermos`, `pstack:interrogate` | The rewrite must state the target shape or a number, or poteto-mode's "smallest change" wins (see the overlap section) |
| 6 | Long unattended run with a one-change-test-log loop | `pstack:poteto-mode` with "I'm stepping away" (Autonomous run playbook, or Hillclimb for a metric) | `pstack:show-me-your-work` for the log. Claude Code `/loop` with a predicate (`prompting.md`, "Before stepping away"). Show `/implement-spec` when a spec and tickets exist | Hillclimb is the exact shape: "one change, one measurement, keep or revert" with a `decision.tsv` (`P/skills/poteto-mode/playbooks/hillclimb.md`) |
| 7 | Repeated corrections or bloated rules turned into code checks | `pstack:correct` | Show `/retro`. `pstack:reflect` for skill edits | `correct` is the exact fit. It overlaps improve feature 8, which should propose `pstack:correct` and not reimplement it |
| 8 | Catch me up in plain words since my last message | `pstack:ketchup` | `pstack:bro` to rephrase one reply. Show `/wait-what`. `pstack:recall` across chats | `ketchup` anchors on "the last message they wrote before /ketchup". Under `/improve` that is the `/improve` turn, so the rewrite must name the earlier message as the anchor |
| 9 | Tricky state flow or concurrency: diagram, then counterexamples | `pstack:statechart` | `prototype` (LOGIC branch) for a clickable state model. `pstack:create-formal-verification-skill` for a durable check. `pstack:interrogate` | `statechart` gives the diagram and the shortest path to each broken rule. It needs network, Java and TLC on first run |
| 10 | Save a just-aligned workflow as a reusable skill | `anthropic-skills:skill-creator` (outside both packs, installed here) | `pstack:poteto-mode` with "write a skill for <workflow>" (Authoring playbook, `poteto-help` "Make pstack my own"). `pstack:reflect` only edits existing skills. `pstack:automate-me` writes a personal `-mode` skill. `writing-for-agents` as a style reference | Gap: no Matt or pstack skill authors a new workflow skill directly, and pstack's path depends on the missing `plugin-dev:skill-development` |
| 11 | Distrust a claimed speedup or benchmark | `pstack:benchmark-checklist` | `pstack:poteto-mode` (Perf issue playbook). `diagnosing-bugs` for a confirmed regression | Exact fit |
| 12 | Legacy cleanup from git history and repeated pitfalls | `pstack:poteto-mode` (Refactoring playbook: pin the behavior, subtract, migrate callers and delete legacy) | `pstack:why` for the history. `pstack:correct` for repeated pitfalls. Show `/improve-codebase-architecture` (walks `git log` hot spots). `pstack:deslop` | Gap: no single skill mines git history and does the cleanup. improve writes a prompt that combines them and routes to poteto-mode |

## Gaps where improve writes the prompt itself

1. **Shape 2, restate and wait.** `pstack:in-your-own-words` is one sentence and does not pause. poteto-mode restates, then proceeds at once. improve's restate check has to be its own text.
2. **Shape 4, small tasks.** No skill adds a done-means line and real-output proof to a one-file task. pstack's own hook says to work directly on these. improve writes the done line itself.
3. **Shape 10, new workflow skills.** Neither pack has a model-invocable skill that saves a new workflow as a skill. The candidates are `anthropic-skills:skill-creator` or improve writing the authoring prompt.
4. **Shape 12, history plus cleanup.** This takes a composite prompt (`why` + `correct` + the Refactoring playbook) handed to poteto-mode as one goal.
5. **The ambition dial.** No skill takes "be bold" as input. poteto-mode's default is the smallest change. improve has to put the target in the goal.
6. **User-only skills.** improve cannot call `grill-me`, `grill-with-docs`, `to-spec`, `to-tickets`, `to-questionnaire`, `wayfinder`, `handoff`, `implement`, `implement-spec`, `triage`, Matt's `teach`, `wait-what`, `ask-matt`, `retro`, `improve-codebase-architecture` or `setup-matt-pocock-skills`. For each one, v1 must either route to the primitive it wraps (`grilling`, `domain-modeling`) or put the slash command in the Run/Edit/Cancel review for Henry to type.
7. **Shape 8 under `/improve`.** `ketchup` needs an explicit anchor message, because invoking it through improve moves its default anchor.

## Open questions for the map

- Should improve suggest a slash command for user-only skills in the review card, or always fall back to a primitive? This affects the review UI.
- Should v1 detect that pstack's session-start hook is active (no `session hook: off` in `pstack-models.md`) and expect poteto-mode to take over multi-file rewrites? Or should it name poteto-mode explicitly every time?
- Does the routing table live in improve's references, which is static and needs a refresh when pstack updates, or should it be checked against the installed `SKILL.md` frontmatter at run time? improve v0.4.0's router currently forbids reading under `~/.claude/plugins`.
