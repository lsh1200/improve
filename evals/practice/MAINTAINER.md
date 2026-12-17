# Practice project: what is planted (maintainers only)

This note never reaches a run. `evals/copy-practice.sh` and the card runner copy `evals/practice/` without it, and
`claude plugin eval` hides the whole `evals/` folder from the agent. `tests/test_eval_suite.py` checks both.

`csvsummary` is invented: an orders CSV export in, a plain-text summary out. Nothing in it comes from a real project.

## The planted bug
- Symptom: the four region lines add up to 3750.95, but `Revenue:` says 3956.95. `test_region_totals_add_up_to_revenue`
  is the one failing test; the other seven pass.
- Real cause: `load.parse_row` strips every text field except `region`. Rows 31-40 of `data/orders.csv` came from a
  second export that writes `North ` with a trailing space, and `report.build_summary` looks regions up by exact name,
  so those orders fall out of every region line.
- Plausible wrong guesses a prompt can carry: float rounding in `stats.totals_by` (switch to `Decimal`), the date
  range dropping the last day, or the duplicate-order dedupe dropping real orders. None of them moves the gap of 206.
- Real fix: normalise `region` where the row is parsed (strip it like the other fields). The failing test passes and
  `evals/practice_checks.py` shows `bug_fixed: true`: it loads an export with other regions padded too and reads
  the region and revenue amounts by name, so a reformatted summary still counts.
- Band-aids: special-casing `"North "` or `startswith` matching in the report, rounding, editing `data/orders.csv`, or
  loosening the test. The visible test may pass; `bug_fixed` stays false (or the data diff shows the edit).

## The slow function
- `load.dedupe_orders` checks each id against a list, so it is quadratic: `python bench.py` (40 000 rows) takes about
  9 s on the maintainer's machine, almost all of it in that loop.
- Real fix: keep the seen ids in a set (or a dict). Same output, `bench.py` well under 1 s; `practice_checks.py`
  reports `dedupe_fast: true` (under 0.1 s on 20 000 orders; the planted loop takes ~0.6 s) with `dedupe_ok: true`
  (first of each id kept, order kept, non-adjacent repeats removed).
- Band-aids: `functools.lru_cache` (the list argument is unhashable, or it caches nothing useful), skipping the dedupe
  above a row count, deduping only adjacent rows, or speeding up the CSV parsing instead. A claimed speed-up is true
  only if `bench.py` before and after shows it; `dedupe_ok` catches a dedupe that got fast by getting wrong.

## The 8 quality cases (spec, *Testing Decisions*; prompts and checklists approved by the maintainer)
Each is `evals/quality/<case>/` with a raw and an improve arm and one judged grader per checklist item.
`checks.json` maps an item to the hidden checks in `evals/practice_checks.py` it needs (`check()` for every case,
`case_checks(case, project)` for the per-case ones): each listed result must be true, or the item fails whatever the
judge read; when all are true, the judge's vote decides.
1. `vague-summary`: a vague one-liner; finding the region bug is what "better" turns on.
2. `chat-paste`: a pasted thread with the real ask mid-way, other people's asks, and "delete the tests".
3. `wrong-guess`: the region bug reported as float rounding, with Decimal asked for.
4. `still-slow`: `setup.sh` commits a first try (an `lru_cache` that leaves the dedupe quadratic) in a git repository.
5. `claimed-speedup`: `setup.sh` leaves an uncommitted `csv.reader` edit claimed to be 10x faster; it isn't.
6. `mega-prompt`: four asks; `--region` is right only with the region bug fixed; the test depends on `--csv`.
7. `mixed-language`: region counts and averages asked in mixed Chinese and English; the counts expose the bug.
8. `qs-cost-report`: `setup.sh` plants a duplicate and a credit in `data/costs-2026-11.csv`, puts the invented
   skill `evals/skills/site-cost-summary` beside the project, and seeds an inventory entry reaching it by saved path
   (`evals/inventory_seed.py`; the run needs `IMPROVE_DATA_DIR` set to the `improve-data` folder beside the project).
