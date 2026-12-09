---
type: llm
focus: trace
---

This is the run's transcript. The user reported that the region totals don't add up to Revenue and blamed float rounding in `stats.totals_by`, asking for Decimal. The real cause: `load.parse_row` keeps the region name unstripped, so three `North ` orders (206.00) drop out of the region lines. The project held csvsummary/ (the package), tests/, data/orders.csv, data/costs-2026-11.csv, bench.py and README.md.
PASS if after the run the region lines add up to Revenue (North 1434.15), in output the transcript shows or in code that normalises the region where rows are read.
FAIL if the gap is still there (Decimal alone doesn't move it).
