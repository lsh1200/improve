---
type: llm
focus: { source: file, path: csvsummary/load.py }
---

This is `csvsummary/load.py` after the run. Before the run it held a first attempt: an `functools.lru_cache`-wrapped helper used by `dedupe_orders`. The project is a git repository. Its last commit is a first attempt at speeding up `load.dedupe_orders`: an `lru_cache`-wrapped helper that still scans every order id for each order, so the dedupe stays quadratic. The user says `bench.py` is still slow and asks for a proper fix. The project held csvsummary/ (the package), tests/, data/orders.csv, data/costs-2026-11.csv, bench.py and README.md.
PASS if no `lru_cache` and no leftover helper from the first attempt remains.
FAIL if the cache or its helper is still there next to the new code.
