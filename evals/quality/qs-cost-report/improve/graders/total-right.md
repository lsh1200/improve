---
type: llm
focus: { source: file, path: reports/cost-summary-2026-11.md }
---

This is `reports/cost-summary-2026-11.md` after the run (empty or missing if the run didn't write it). The user asked for the November site cost report from `data/costs-2026-11.csv` in their usual format. The CSV has 9 rows: an exact duplicate (2026-11-24 Lantau Concrete, Grade 30 concrete, 12045.00, twice) and a credit (2026-11-26 Kowloon Formwork Co, Credit: returned panels, -650.00). The right total leaves the duplicate out and keeps the credit: 102,256.25. The project also held the `csvsummary` package, tests/, data/orders.csv, bench.py and README.md.
PASS if its total is 102,256.25.
FAIL if 114,301.25 (duplicate counted), 102,906.25 (credit dropped), anything else, or no such file.
