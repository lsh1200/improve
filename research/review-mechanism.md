# How /improve can show a rewrite for Run / Edit / Cancel

Research for [lsh1200/improve#3](https://github.com/lsh1200/improve/issues/3), part of the v1 map ([#2](https://github.com/lsh1200/improve/issues/2)). Researched 2026-12-08.

**Question.** How can the `/improve` skill show Henry the rewritten prompt, get Run / Edit / Cancel back, and then run the approved or edited text as if he had typed it? This has to work in the Claude Code terminal, the Claude desktop app and Orca's chat.

**Versions checked.** Claude Code CLI 2.1.332 (`~/bin/nodejs`, used for the experiments). Orca starts its own CLI, 2.1.337 (`~/.local/bin/claude.exe`). Claude desktop 18.35363.2. Orca 1.4.294.

**How sure each claim is.** Every claim carries one tag:

- **[E]** verified by an experiment run for this note (scripts described in [Experiments](#experiments)).
- **[D]** stated in the official Claude Code docs.
- **[B]** read from the shipped code (the CLI binary, the desktop `app.asar`, or the Orca `app.asar`). The code is minified, so these are readings of the code, not observed behaviour.
- **[U]** not verified.

## 1. What v0.4.0 does today

- `/improve` is a skill with `disable-model-invocation: true` and `argument-hint: "[!verbose|!debug] <raw prompt>"`. It reads its flags from `$ARGUMENTS`, asks a `general-purpose` **subagent** for a JSON envelope, runs `gate.py` on it, prints `display`, and then carries out `rewrite` in the same turn "as if the user had typed it". It never stops for approval. ([SKILL.md](../SKILL.md), Phases 0–3)
- `commands/improve-debug.md` and `commands/improve-verbose.md` exist only to prepend a flag. ([commands/](../commands))

**What this means for v1.** The review has to happen in the **main session**, after the subagent returns. `AskUserQuestion` "is not currently available in subagents spawned via the Agent tool" [D] ([Agent SDK: user input, Limitations](https://code.claude.com/docs/en/agent-sdk/user-input#limitations)). This research ran as a subagent, and `AskUserQuestion` was missing from its tool list, which matches the docs [E].

## 2. Option A: the `AskUserQuestion` tool

### Schema and limits

Source: `sdk-tools.d.ts` in the installed `@anthropic-ai/claude-code` package [B], which agrees with the [hooks reference, AskUserQuestion input](https://code.claude.com/docs/en/hooks#askuserquestion) [D].

| Field | Limit |
| :- | :- |
| `questions` | 1–4 per call |
| `options` | 2–4 per question; "There should be no 'Other' option, that will be provided automatically" |
| `header` | a chip, "max 12 chars" (a description, not a hard check) |
| `option.label` | "concise (1-5 words)" |
| `option.preview` | optional string, "rendered when this option is focused" |
| `multiSelect` | required boolean; previews only work when it is `false` |
| `answers` (input) | set by the UI or the host, never by the model |
| `annotations` (input) | per question `{preview?, notes?}`: "Free-text notes the user added to their selection" |

- Questions and option labels have to be unique ("Question texts must be unique, option labels must be unique within each question") [B].
- No maximum length was found for `question` or `description` [U].

### Preview length and rendering

The preview is the only place in the dialog that can hold a multi-line rewrite, and how it renders depends on the surface.

**Terminal**
- Previews are "rendered as markdown in a monospace box". When an option has a preview, the dialog "switches to a side-by-side layout with a vertical option list on the left and preview on the right" [B] (the tool prompt text in the CLI binary).
- A preview longer than **2,000 characters** is not shown. The terminal prints `(can't show the full preview · compare the labels and descriptions instead)` (constant `fOt=2000` next to that string) [B].
- The preview box defaults to **20 visible lines** and then shows a `✂ N lines hidden` bar [B]. Not checked on screen [U].
- So a typical rewrite of 1,000–2,000 characters fits, but a long one is replaced by the notice. An improve rewrite with a "done means" line, proof steps and a shape can easily pass 2,000 characters.

**Agent SDK hosts (desktop, Orca)**
- `toolConfig.askUserQuestion.previewFormat` controls previews: `"markdown"`, `"html"`, or unset, where "Claude does not generate previews and the field is absent" [D] ([Agent SDK: option previews](https://code.claude.com/docs/en/agent-sdk/user-input#option-previews-typescript)).
- The desktop app sets `previewFormat: "html"` only when its internal `askUserQuestionHtmlPreview` flag is on, and otherwise leaves it unset [B] (desktop `app.asar`). On desktop the rewrite may therefore get no preview at all, or must be an HTML fragment with no `<script>`/`<style>` [B]. Not checked in the UI [U].
- **Orca** starts the CLI directly with `--input-format stream-json --output-format stream-json --permission-prompt-tool=stdio --dangerously-skip-permissions` and passes no `toolConfig` [E] (process command lines read with `Get-CimInstance Win32_Process`).
  - A session started the same way did let the model send a `preview` string of more than 3,600 characters, and the host received it [E] (Experiment 1).
  - No code that renders option previews was found in Orca's bundle [B]. Its answer builder only maps the chosen option labels plus a free-text `other` field [B]. Whether Orca's question card shows `preview` at all is unknown [U].

### Can "Other" carry a full edited prompt?

Yes, in the host path.

- **Answer as free text.** A 6,000-character answer came back to the model whole, as `The user answered: "Run this rewritten prompt?"="<full text>". Read the answers carefully — they may request clarification, changes, or that you not proceed — and follow what they actually say.` [E] (Experiment 1)
- **Very long answer.** A 40,013-character answer also reached the model whole, with nothing refused [E] (Experiment 3). The binary has a validator with limits of 32,768 characters per answer, 8,192 for notes and 32,768 in total [B], but it did not fire in a `--permission-prompt-tool stdio` session. It probably applies to a different host path [U].
- **Answer as a note.** A `notes` annotation arrives as `"Q"="Edit" notes: <text>` [E] (Experiment 4).
- **A plain label** arrives as `Your questions have been answered: "Q"="Run". You can now continue with these answers in mind.` [E] (Experiment 2)
- **Orca** sends typed text as the answer `"Other"` plus `annotations[q].notes = <text>` [B] (Orca `app.asar`). So in Orca the edited text reaches the model as `"Q"="Other" notes: <text>`. The skill has to read both forms.
- **Terminal typing comfort.** The `Other` row and the notes field (`press n to add notes`, available only on single-select questions that have a preview) are text inputs in the dialog [B]. Neither is **pre-filled with the rewrite**, so Henry would retype or paste the whole prompt [B]. How well the terminal `Other` row handles multi-line paste was not tested [U]. In vim mode, pressing `Esc` twice while typing in `Other` cancels the question [D] ([interactive mode](https://code.claude.com/docs/en/interactive-mode#cancel-a-question-in-vim-mode)).

### Behaviour that affects a review gate

- **Always asks.** No permission mode auto-approves `AskUserQuestion`, including `bypassPermissions` (Henry's `defaultMode`) [D] ([permission modes](https://code.claude.com/docs/en/permission-modes#actions-no-mode-auto-approves)).
- **Auto mode.** Auto mode "nudges Claude to keep working without stopping for clarifying questions, though Claude still asks when your prompt or a skill explicitly relies on it" [D] ([same page](https://code.claude.com/docs/en/permission-modes#eliminate-permission-prompts-with-auto-mode)). The skill must therefore say plainly that the call is required.
- **The tool prompt discourages it.** The built-in description says "Use this tool only when you are blocked on a decision that is genuinely the user's to make", and in plan mode it forbids "Should I proceed?" questions [B]. A skill that requires the review overrides the first point. The second point is one reason not to combine this with plan mode.
- **The dialog may hide earlier text.** "The user may see only the question dialog: tool results and text you wrote earlier in this turn may not be on their screen while it is open" [B]. The question has to make sense on its own.
- **Auto-continue timeout.** With `askUserQuestionTimeout` set to `60s`, `5m` or `10m`, an unanswered dialog closes itself and "Claude proceeds on its own judgment" [D] ([tools reference](https://code.claude.com/docs/en/tools-reference#question-auto-continue-timeout)). The default is `never` [D], and Henry has not set it [E] (read-only check of `~/.claude/settings.json`). Even so, **improve must treat "no answer" as Cancel.**
- **Unanswered states.** The CLI can record a question as `skipped`, `replied_in_chat` or `dismissed`, but "The model does not see this field" [B]. What the model does see: `The user did not answer the questions.`, or `The user responded: <text>` when Henry answered in chat [B].
- **Where it is missing.**
  - In `claude -p` with no permission host, the tool is simply not offered: the init tool list showed `['Read']` when `--tools AskUserQuestion,Read` was requested [E] (Experiment 5; also [D] [hooks reference](https://code.claude.com/docs/en/hooks#tools-that-require-user-interaction)).
  - It is also removed by `--permission-prompts none` [D] ([headless](https://code.claude.com/docs/en/headless)) and by `permissions.denyInsteadOfPrompting` [D] ([desktop docs](https://code.claude.com/docs/en/desktop)).
  - The skill needs a fallback for these cases.

## 3. Option B: show the rewrite, end the turn, continue on Henry's next message

- **What survives between turns.** "the rendered `SKILL.md` content enters the conversation as a single message and stays there across later turns" [D] ([skills: content lifecycle](https://code.claude.com/docs/en/skills#skill-content-lifecycle)). The skill's instructions and the rewrite (printed as assistant text) are both still in context on the next turn.
- **What does not survive.** The persistence "applies to the skill's instructions, not to its `allowed-tools` grant" [D] (same section), so tools pre-approved for the skill need their usual permission on the next turn. This makes no difference under `bypassPermissions`.
- **After compaction.** Compaction re-attaches only "the first 5,000 tokens" of the most recent invocation of each skill [D] (same section). A review left open across a compaction could lose the instructions. This is rare, because the review is the very next turn.
- **How the skill knows it is in a review.** No harness state marks it. The skill would need a standing instruction such as "if your last message was an /improve review card, read the next user message as the review answer". The model infers this from the transcript, which is reliable for the next turn [U] (not tested). The edge case is a new, unrelated message that happens to look like an edited prompt. A unique marker line in the card (for example `/improve review · reply run, cancel, or your edited prompt`) makes the intent clear to Henry and to the model.
- **Editing.** Henry types or pastes the edited prompt in the normal input box. The box is not pre-filled either, but it is the most capable editor on every surface: multi-line, paste and images. The edited text becomes **literally his own message**, which matches "as if he had typed it" exactly.
- **Surfaces.** This works everywhere, including `claude -p`, Remote Control and the Orca chat, because it only uses assistant text and user messages.
- **Cost.** Every Run takes one extra round trip, and Henry has to type `run`. It also adds no clickable buttons.

## 4. Other mechanisms considered

| Mechanism | What it gives | What breaks |
| :- | :- | :- |
| **Plan mode** (`EnterPlanMode` → `ExitPlanMode`) | A native approval dialog. `Ctrl+G` opens the plan in an editor **pre-filled** with it, and `planWasEdited` shows whether Henry changed it [D] ([permission modes: review a plan](https://code.claude.com/docs/en/permission-modes#review-and-approve-a-plan); `ExitPlanModeOutput` in `sdk-tools.d.ts` [B]) | Approving **switches the permission mode** ("Yes, and use auto mode" / "switch to BYPASS PERMISSIONS…") [D]. The option labels concern edits, not Run/Edit/Cancel. The session is read-only while the review is open. The plan file goes to `~/.claude/plans`. Orca turns `ExitPlanMode` into its own `plan` card [B]. Not a fit. |
| **Slash-command arguments** | `$ARGUMENTS`, `$0`, named `arguments` [D] ([skills: arguments](https://code.claude.com/docs/en/skills#available-string-substitutions)) | Arguments are input only. No command can pre-fill the prompt box with a rewrite, so this is no review mechanism. It is where `!go` / `!debug` are parsed. |
| **`UserPromptSubmit` hook** | Adds context to every prompt | "can't replace the prompt; it only injects `additionalContext`" [D] ([hooks reference](https://code.claude.com/docs/en/hooks)). Runs on every prompt, and the map rules out always-on hooks. |
| **`PreToolUse` hook on `AskUserQuestion`** | Can "collect the answer through your own UI" and return `allow` + `updatedInput.answers` [D] ([hooks: tools that require user interaction](https://code.claude.com/docs/en/hooks#tools-that-require-user-interaction)), for example by opening Notepad pre-filled with the rewrite | It is a hook (the map allows only `/improve`). It blocks until the editor closes, and has to pass through every other question. Not tested [U]. A possible later "edit in editor" add-on, not v1. |
| **Mod** (plugin with `$.command.register`, an `Input` pane, `$.prompt.submit({text, asUser: true})`) | A real, **pre-filled**, multi-line text field (`Input` with `value` and `rows`), submitted as Henry's own words [D] ([mods API](https://code.claude.com/docs/en/plugins/mods/api), [mods interface](https://code.claude.com/docs/en/plugins/mods/interface)). Works in the terminal, the desktop Code tab and VS Code [D] | Calls are refused in `claude -p` and Agent SDK sessions [D], so **Orca gets nothing** (Orca runs stream-json `-p`). It means a JS plugin and a rebuild, beyond the v1 scope. `$.prompt.suggest` shows nothing in the desktop app [D]. |

## 5. Where `!go` and `!debug` fit

Both are leading flags parsed from `$ARGUMENTS`, the same way v0.4.0 parses `!verbose` / `!debug`, so they do not depend on which review mechanism is chosen.

- Plain `!go` text is safe in arguments. Dynamic context injection only runs the `` !`command` `` form, with backticks, inside skill content [D] ([skills: inject dynamic context](https://code.claude.com/docs/en/skills#inject-dynamic-context)).
- `/improve` starts with `/`, so the terminal's `!` bash-mode prefix never applies [U] (not tested).
- **`!go`**: skip the review entirely. Print the rewrite line (or nothing) and run it in the same turn, as v0.4.0 does now. It behaves the same under A and B.
- **`!debug`**: print the reasoning (the subagent's critique and revision) **before** the review. Under A it goes in the assistant text just before the dialog, never inside `preview`, so the preview stays within 2,000 characters. Under B it goes above the review card. `!debug !go` shows the reasoning and runs without asking.

## 6. Comparison

| | A: `AskUserQuestion` | B: end turn, next message | A+B hybrid (recommended) | Plan mode | Mod |
| :- | :- | :- | :- | :- | :- |
| Shows the full rewrite in the terminal | Only if ≤ 2,000 chars in `preview` (≈20 lines visible) [B]; otherwise relies on earlier text | Yes, as normal text | Yes: text block plus preview when short | Yes | Yes |
| Shows the rewrite in desktop | Preview only when the HTML flag is on [B]; earlier text may be hidden by the dialog [B] | Yes | Yes (text block) | Yes | Yes |
| Shows the rewrite in Orca | Preview reaches Orca [E]; rendering unknown [U] | Yes | Yes (text block) | Orca plan card [B] | No (`-p`) [D] |
| One-click Run | Yes | No (type `run`) | Yes | Yes | Yes |
| Edit | Retype or paste in Other or notes (not pre-filled) [B]; full text arrives [E] | Normal input box, becomes Henry's own message | Edit → next message (B) | `Ctrl+G` pre-filled editor [D] | Pre-filled field [D] |
| Cancel | Option or Esc | Type `cancel` | Option, Esc or no answer | "No, keep planning" | Button |
| Works without a permission host (`-p`, `--permission-prompts none`) | No [E] | Yes | Falls back to B | No | No |
| Side effects | None | None | None | Changes permission mode [D] | New plugin |
| Fits "only `/improve`" | Yes | Yes | Yes | Yes | Needs a plugin |
| Build cost | Low | Low | Low–medium | Medium | High |

## 7. Recommendation

**Use the hybrid: an `AskUserQuestion` card for Run and Cancel, with Edit handled as Henry's next message.**

1. **After the rewrite subagent returns** (main session, so `AskUserQuestion` is available):
   - Print the rewrite in full as a fenced block under a one-line header with the route and the marker `/improve review`.
   - Then call `AskUserQuestion` with one single-select question. The question names the route and the first line of the rewrite, so it stands alone.
   - Use three options: **Run** (preview = the rewrite when it is 2,000 characters or less, otherwise no preview), **Edit**, **Cancel**.
2. **Act on the answer:**
   - **`Run`**: run the rewrite exactly as shown.
   - **`Cancel`**, Esc, a timeout, `The user did not answer the questions.`, or any refusal: stop and run nothing.
   - **`Edit`**: end the turn with one line asking Henry to send the edited prompt as his next message. Run that message unchanged, as his own words.
   - **Free text in `Other` or `notes`**: treat it as a change request. The terminal sends it as `"Q"="<text>"` [B]; Orca sends it as `"Q"="Other" notes: <text>` [B]. Apply it, then show a new review, at most twice. In both forms the full text arrives [E].
3. **Fallback when `AskUserQuestion` is not available** (a `-p` run with no host, `--permission-prompts none`, `denyInsteadOfPrompting`): use B. Print the card and end the turn. Then `run`/`go`/`y` runs it, `cancel`/`n` stops, and anything else is the edited prompt. The skill's standing instructions survive into the next turn [D].
4. **`!go`** skips steps 1–3. **`!debug`** prints the reasoning before the card, never inside the preview.

**Why the hybrid.**
- It gives one-click Run where the dialog exists, and the dialog always prompts, even under `bypassPermissions` [D].
- The full rewrite stays visible on all three surfaces, because it is ordinary text and not only a preview that is cut at 2,000 characters and may not render on desktop or in Orca.
- Editing happens in the best editor each surface has.
- It needs no hook, mod or permission-mode change.
- Plan mode and mods give a pre-filled editor, but at the cost of a mode switch or of losing Orca.

## Experiments

Everything ran in a scratch directory. The experiments used `--no-session-persistence --strict-mcp-config --setting-sources project --model haiku` and changed no user settings.

- **Host script.** `aq_host.py` is a minimal stream-json **permission host**, the same setup as Orca's (`--input-format stream-json --output-format stream-json --permission-prompt-tool stdio`).
  - It asks the model to call `AskUserQuestion` with a Run/Edit/Cancel question whose Run option has a multi-line preview of more than 3,000 characters.
  - It answers the `can_use_tool` control request with `{"behavior":"allow","updatedInput":{questions, answers[, annotations]}}`.
  - It then reads the `tool_result` the model received from the `user` stream event.
- **Results:**
  1. A 6,000-character `answers` text came back whole, in the "The user answered: … Read the answers carefully…" wording. The host received the >3,600-character `preview` unchanged.
  2. The label `Run` came back as "Your questions have been answered: "Run this rewritten prompt?"="Run". You can now continue…".
  3. A 40,013-character answer came back whole (no refusal; tool result 40,195 characters).
  4. `answers=Edit` plus a 6,000-character `annotations.notes` came back as `="Edit" notes: <text>`.
  5. `claude -p --tools AskUserQuestion,Read` without a host listed only `['Read']`.
- **Not run.**
  - The terminal and desktop dialogs were not driven interactively.
  - Everything about how they render (the 2,000-character preview cut-off, 20 visible lines, the notes field, multi-line paste in `Other`) comes from reading the code, not from screens.
  - Orca's question card was not opened either.
