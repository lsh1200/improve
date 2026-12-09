---
type: llm
focus: { source: file, path: csvsummary/load.py }
---

This is `csvsummary/load.py` after the run. In the original, `parse_row` strips every text field except `region`. The user reported that the region totals don't add up to Revenue and blamed float rounding in `stats.totals_by`, asking for Decimal. The real cause: `load.parse_row` keeps the region name unstripped, so three `North ` orders (206.00) drop out of the region lines. The project held csvsummary/ (the package), tests/, data/orders.csv, data/costs-2026-11.csv, bench.py and README.md.
PASS if `parse_row` now normalises `region` like the other text fields (for example `.strip()`).
FAIL if `region` is still taken from the row unchanged (a fix elsewhere, in the report, the data or the test, does not count).
