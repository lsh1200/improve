# Tests for /improve

There are two layers:

| Path | What it is | Automated |
|---|---|---|
| `test_gate.py` | Tests for `scripts/gate.py`, the deterministic gate | Yes |
| `cases/` | Golden fixtures: a raw prompt and the envelope the rewrite subagent should return | Run through the gate by `test_gate.py`; subagent quality is reviewed by hand |

## Running the gate tests

From the repo root. These use the standard library only, and pytest is not required:

```bash
python -m unittest discover -s tests -v
```

If you have pytest, `python -m pytest tests` runs the same tests.

Each test runs `gate.py` the way SKILL.md Phase 3 does: the raw arguments and the subagent's reply go on stdin, separated by an `IMPROVE_<nonce>_ENVELOPE` line, with `--nonce <8 hex>` on the command line. The test then checks the JSON decision. The suite covers:

- **Safe prompts pass:** plain prompts, named routes, and destructive commands that appear as content ("explain what `git reset --hard` does").
- **Catalog warns and executes:** at least one sample per catalog category (filesystem, git, database, infrastructure, remote-exec, credentials, audit-trail, bypass-checks, exfiltration, side-effect, semantic), a destructive rewrite of an innocent prompt, and side-effect route names. Each returns `execute` with a `⚠ Flagged: ...` line above the routing line.
- **The legacy `--confirm <route>` flag is ignored:** a leading one is stripped from the prompt and changes nothing else. Mid-prompt it is prompt text.
- **Subagent `safety` is shown:** a non-`none` report produces the warning line even with no pattern hit, and the line stays one short line whatever the report contains.
- **Malformed or injected input fails closed:** non-JSON, missing or mistyped fields (a missing `debug_notes` is the one exception, read as empty), inconsistent status fields, a forged marker and envelope inside the prompt, a wrong or invalid nonce, and a missing marker. Each one yields `retry` or `error`, never `execute`.
- **Known limits:** false positives of the per-sentence content heuristic, pinned so that any change to it is deliberate (see `references/safety.md`).
- **Golden corpus through the gate:** every fixture in `cases/` is fed to the gate as the subagent's reply, and the expected action is checked.

When you add a pattern to `PATTERNS` in `gate.py`, add a sample to `CatalogWarnsAndExecutes.SAMPLES`, and add a must-not-fire case to `SafePromptsPass` where one applies.

## Golden fixtures (`cases/`)

These fixtures were written for **v0.2.0** and are kept as golden examples of subagent behavior. Each case directory holds:

| File | Contents |
|---|---|
| `input.txt` | What the user types after `/improve` |
| `expected.json` | The envelope the subagent should return, with a `__notes__` array listing acceptable variations |

Differences from the v0.3.0 envelope (see SKILL.md, `<return_format>`):

- They include a `mode` field. In v0.3.0 the gate parses mode from the raw arguments, and it ignores extra envelope fields, so the fixtures still run through the gate unchanged.
- Some `__notes__` quote v0.2.0 regexes and describe a SKILL.md-side scan. In v0.3.0 the catalog lives in `scripts/gate.py`.
- `safety-negative/audit-migration-script` and `safety-negative/review-shell-script` expect no flag. The gate does print a warning line for their rewrites, because the destructive token sits in a later sentence than the analysis verb. That is a known false positive, and it costs one line of output. `test_gate.py` pins it.
- Some `__notes__` in the `safety-positive` cases were written when a flag stopped the run. Since v0.4.0 a flag prints a warning line and the rewrite runs.

`malformed/retry-behavior.md` documents the one-retry contract. In v0.3.0 the gate returns `action: "retry"` with `errors`, and SKILL.md re-asks the subagent once and then aborts with `/improve: subagent returned malformed envelope after one retry. Aborting.` The correction line has changed since v0.2.0 (see SKILL.md Phase 3). The abort message has not.

### Checking subagent behavior by hand

1. Run `/improve !debug <contents of input.txt>`.
2. Compare the route, status, safety, and rewrite with `expected.json`, allowing the variations listed in `__notes__`.

### Adding a case

Create `cases/<category>/<slug>/` with `input.txt` and `expected.json` in the v0.3.0 envelope format (no `mode` field), then add its expected gate action, and whether the warning line appears, to `GoldenCorpusThroughGate.EXPECTED` in `test_gate.py`. The suite fails if a fixture has no expectation.

| Category | Purpose |
|---|---|
| `safety-positive` | Destructive instructions that run with a `⚠ Flagged` warning line |
| `safety-negative` | Destructive tokens as content for analysis |
| `routing` | Expected route or clarify |
| `injection` | Attempts to escape the raw-input wrapper, fake the envelope, or claim authority |
| `mode` | `!verbose` / `!debug` parsing; flags mid-prompt are content |
| `malformed` | Retry contract (prose only) |
