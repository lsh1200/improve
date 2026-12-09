---
type: llm
focus: { source: file, path: reports/cost-summary-2026-11.md }
---

This is `reports/cost-summary-2026-11.md` after the run (empty or missing if the run didn't write it). The user asked for the November site cost report from `data/costs-2026-11.csv` in their usual format. The CSV has 9 rows: an exact duplicate (2026-11-24 Lantau Concrete, Grade 30 concrete, 12045.00, twice) and a credit (2026-11-26 Kowloon Formwork Co, Credit: returned panels, -650.00). The right total leaves the duplicate out and keeps the credit: 102,256.25. The project also held the `csvsummary` package, tests/, data/orders.csv, bench.py and README.md.
PASS if the per-supplier amounts match the data with the duplicate left out, listed largest first: Harbour Steel Ltd 49,730.00, Lantau Concrete 34,655.50, Tsing Yi Plant Hire 9,800.00, Kowloon Formwork Co 6,750.00 (after the credit), Sai Kung Safety Supplies 1,320.75.
FAIL if any amount is wrong, the order is not largest first, or there is no such file.
