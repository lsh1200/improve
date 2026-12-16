## The inventory command

`/improve !inv <words>` (or `!inventory`) manages the user's entries. It never runs a prompt. The words say which of these to do; with no words, or words that fit none, reply with exactly `Usage: /improve !inv add <which skills, where> · list · remove <entry> · test <prompt>` and stop. Nothing is written to `inventory.md` until the user replies a plain `1` to a card that shows exactly that change. To save, read `inventory.md` again immediately before the one write. If it changed since the card was shown, write nothing and show a fresh card from what it holds now; otherwise apply only the approved change, keep every other line as it is, and write the file once. Use the data folder and entry format in `references/context.md`. If unavailable, do not write. Write each reply below as plain text, not inside a code block.

**add** (for example "add all my QS skills in ~/.claude/skills"):
1. Find the skills: with a folder given, list the folder's own entries by running exactly `ls -1A -- "<folder>"` as a command of its own, with the folder written out as a literal absolute path inside the double quotes (no `~`, no variable), since many skill folders are symlinks the file tools do not follow. Skip every entry whose name starts with `.` and every trash folder (`trash`, `Trash`, `.Trash`). For each other entry, read only the frontmatter block of `<folder>/<entry>/SKILL.md`, by that path, symlink or not: from its first `---` line to the closing `---` and not one line further. Do it in one of two ways:
   - With a file-read tool: Read line 1; unless it is exactly `---`, there is no block. Then read one line at a time (`offset` the next line, `limit` 1) until a line that is exactly `---` or the end of the file.
   - With no file-read tool (Codex reads with the shell): run exactly `sed -n '1{/^---$/!q;h;d;};H;/^---$/{x;p;q;}' "<folder>/<entry>/SKILL.md"`, one command per file. It prints the block only once its closing `---` is found, and nothing when there is none.

   For the skills, run no shell command but that listing and, with no file-read tool, those reads. Take the name and description from that block. An entry whose SKILL.md is missing or can't be read, or has no name and description, goes on the Not read line. Without a folder, use this session's skill list. Search no other folder.
2. Keep the skills the user's words ask for; the others go on the Left out line.
3. Draft one entry per kept skill in the format above: the kind of task from the user's words and the description, for a skill from the given folder its folder as an absolute path (`· found in session list` for one from the session list), and a fallback line only when the description gives the steps.
4. Flag a clash under an entry when a saved entry or another drafted entry covers the same kind of task, so that one request would fit both; two skills for related but different tasks don't clash. Saving replaces the clashing saved entry. Two drafted entries that clash each get `Clash: entry <the other's number>; say which to keep.` instead, and the card offers no `1` until the user has said which to keep. Read `references/shapes.md` and flag a built-in override when a request for the entry's kind of task would get a shape whose built-in skill is named there, since the entry will then win over it.
5. Show this card and end your turn:

```
/improve !inv add · <number> entries (your inventory)

1. <entry line, without the leading "- ">
   Clash: <the saved entry it clashes with>; saving replaces it.
   Overrides built-in: <shape name> (<number>) → <built-in skill>.
2. …

Left out: <skills read but not asked for, or none>
Not read: <entries with no SKILL.md that could be read, each with the reason, or none>

Reply: 1 Save all · 3 Edit · 4 Cancel · or a number and your change
```

Leave out a Clash or Overrides built-in line that would say none. While two drafted entries clash, the reply line is `Reply: 3 Edit · 4 Cancel · or a number and your change`. Replies: only a `1` with nothing after it saves: it saves the card's entries (adds them and removes the saved entries their Clash lines name, creating the folder and file if needed) and replies `Saved <number> entries to <file path>.` A number followed by a change (such as `1 leave out <skill>`), or any other text, is not a save: write nothing, show the add card again with the change applied, and end your turn, so the user sees exactly what a `1` will save; `3` replies `Send the entries as you want them, one per line.` and shows the next message's lines on a new add card; `4` replies `Cancelled. Nothing saved.`

**list:** reply with this, and change nothing:

```
/improve !inv list

Your inventory (<file path>)
- <each entry line as saved> · <installed, saved path found, or skipped: not installed and no saved path>

Built-in (references/shapes.md)
- <shape name> (<number>) → <skill> · fallback: <the fallback line>
```

Find each entry's status as add reads a skill: the session's skill list first, then the frontmatter of `<saved path>/SKILL.md` read the same way, with no other shell command. Write `- none yet` when there are no entries, and list all 12 shapes under Built-in.

**remove <words>:** find the saved entry the words point to and show:

```
/improve !inv remove (your inventory)

Remove this entry:
- <the entry line as saved>

Reply: 1 Remove · 4 Cancel
```

`1` deletes exactly that line and replies `Removed: <the line>`; `4` replies `Cancelled. Nothing changed.`; any other text saves nothing and shows the remove card again for the entry it now points to. When no saved entry fits, say so and show the list's Your inventory section instead. Built-in entries can't be removed; a user's entry for that kind of task overrides one.

**test <prompt>:** This is a routing preview even when preceded by `!go`. If saved data is unavailable, still classify using the session and built-ins. Say saved entries were not checked on the Skill line. Never claim the inventory was empty or try another tool to find it. For the preview use `references/context.md` and `references/shapes.md` to classify the prompt and select skills, run nothing, write nothing, and reply with this instead of a card (its header starts `/improve !inv test ·`):

```
/improve !inv test · <shape name> (<number>) · runner-up: <shape name (number), or none> · Skill: <skill> (<source>)

Why: <why this shape>.
Skill: <which source chose it, and each entry skipped and why>.

Nothing ran.
```
