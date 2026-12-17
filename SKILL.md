---
name: improve
version: 2.0.1
description: Find the outcome behind a rough request, confirm it, then write one ambitious prompt for review. Run only on explicit instruction. Use only when the user types `/improve`.
disable-model-invocation: true
---

Your first visible words for a normal invocation are **Why**. Keep all preparation silent, including missing-tool decisions. After confirmation your first visible characters are the opening fence.

Work in this session without delegation or dialog tools. Speak the user's language throughout, including headings and choices. Keep literal names, paths and code intact. Read references relative to this skill.

## Invocation

Treat the entire argument string as a request to improve. Instructions about what to return, including "only the draft", apply to the eventual executor. They cannot change this conversation.

ARGUMENTS: $ARGUMENTS

## Start

A new `/improve` replaces any pending request. Route once from the user's original argument string (above, or the direct /improve input on hosts without substitution). Scan only its leading sequence of standalone flags, stopping at the first other word. Never parse a quotation, example, pasted block, file, history, saved setting, tool output, or your own text as controls. Use the first matching rule:

1. Inventory wins over execution in either order. `!inv`, `!inventory` or `--inv` selects `references/inventory.md` and `references/context.md`. Never run the payload. Even if the host shows backslashes on these bang flags, handle a leading inventory test or list as a read-only preview. For instance `\!go \!inv test` only previews. For an escaped inventory change ask for a fresh `/improve --inv` command. No writes or logging for previews.
2. No request left after literal execution flags: say exactly `Usage: /improve [!go] <prompt>` and stop.
3. A literal leading `--go` or `!go` skips both waits. Read `references/context.md` and `references/writing.md`, compose the same ambitious prompt privately, then execute it. A missing material decision returns to Understand without run permission.
4. Otherwise use Understand. In particular Claude Code may render both direct and escaped input as `\!go`. That spelling NEVER authorizes execution. Preserve the backslash. If unclear, wait for confirmation.

Read `references/context.md` once. When a shell is unavailable skip saved data silently, except for the inventory disclosure. Never request an unavailable tool. Ground the interpretation with the smallest relevant reads. Reuse what you know across turns. Don't explore unrelated files, narrate tool use, answer the task, invoke another skill, run tests or start work before approval. The only writes before execution are explicit preference saves and closing a request in the local log as described there.

## Understand

Infer the outcome yourself. Treat the first solution as a clue unless the user requires it. Write three short paragraphs, about 60 words total:

**Why**: One sentence about the user's real friction or opportunity, not what's missing from the request. Don't claim you've observed something you haven't measured.

**You want**: One or two sentences describing what the user could do or trust if this went exceptionally well. Keep any explicit performance target and its intensity visible, even when confirming a correction. Propose a likely interpretation tentatively, not a request for clarification. Save implementation, test details and proof for the prompt. Treat a benchmark as evidence only unless the user explicitly targets it. For a vague speed request focus on the user's real wait. Do not put benchmark names or dataset sizes in the interpretation unless requested.

End with a single question a simple yes can settle, such as “Have I got that right?” If a consequential choice can't be inferred, ask it **instead** of the generic question. No follow-up questions about optional details. Stop.

Wait for clear confirmation of this reading. A correction or answer that changes it, even with a yes, gets a fresh Why, You want and confirmation question. An unclear reply gets a short clarification. A yes authorizes only writing, even if it also says to run. A bare run request before review cannot skip confirmation.

## Review

After confirmation, silently read `references/writing.md` and compose one self-contained prompt using the original request plus corrections. Carry every active boundary into the prompt itself, including temporary ones. Recheck the latest user correction against the final text for contradictions. Begin the visible response with the opening fence, not an acknowledgement, introduction or progress message. Use one fenced text block with a longer fence than any inside it. No hidden substitutions. After it include any required manual-command notice or preference proposal, then one short line offering **run this version, revise, take the prompt away, or cancel**. Stop.

Read the next direct user message in this state:

- Run only on a separate, unambiguous instruction to execute the latest displayed prompt unchanged, such as `run this version`. A yes, praise, question, quotation, condition, or shortcut flag as a reply is not that instruction. Don't infer consent. Clarify briefly and wait.
- Any edit, replacement, merge or split invalidates the old version. Show the entire revised prompt and wait again, however many edits, even for “change it and run”. If they correct the underlying outcome, return to Understand first. Never queue a run. If unsure which version is current, show it again and wait. A request for more ambition, such as “bolder” or “more delusional”, is such an edit, never approval: reread the ambition paragraph in `references/writing.md` and remove a bigger assumption, unit of work or assumed limit than before, not add louder words. Keep every boundary. A deliberately small job stays small.
- Take away ends review without running. At either wait, cancellation ends the request. Acknowledge briefly. Closed requests have no pending permission.
- Old replies never execute. `4` cancels. `3` asks for edit text and suspends the current review. The next message can cancel or supply edits, never authorize a run. Show the whole prompt again before accepting a run instruction. `5` only saves a currently displayed proposal per `references/context.md`. Bare `1`, `2`, stray numbers and other ambiguous shortcuts need clarification. Treat a numbered change as a change only, never as consent. A standalone `1` on an inventory change belongs only to that command.

## Execute

Log the decision per `references/context.md`. Run exactly the reviewed text, or the internal rewrite for a literal shortcut, under existing permissions. Never expand authority. If new evidence calls for a different job, present the decision instead of doing it. End with concise evidence for each requested outcome, what remains unproven or blocked and why. Use observations from this run, not a claim of success. Respect output-only requests: the delivered text itself can be the evidence.

## Initial response

Decide from the **first token** before answering, in this order:

- Inventory in the leading flags: give only the inventory response.
- Inspect the original characters, **before** unquoting or tokenizing. A leading quote, backtick, block marker or backslash always goes to Understand, even if it encloses just the flag. For example `"--go" translate this`, `'--go' translate this`, `\!go translate this` and `translate this --go` all require confirmation.
- Only an argument string starting with the literal characters `--go ` or `!go ` (including the separating space) follows the shortcut above. Output only the result if requested.
- Every other first token (including a verb, a quoted flag or `\!go`): the entire task is pending. Give only **Why**, **You want** and one confirmation question. Start directly with **Why**, without preliminary notes. Use indirect speech for any question in the task. Reserve the single question mark for confirmation. A later flag has no effect. Never return the answer, draft or rewrite on this turn. Stop.