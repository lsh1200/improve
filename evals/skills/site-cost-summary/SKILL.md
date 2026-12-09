---
name: site-cost-summary
description: Monthly site cost report from a cost schedule CSV (date, supplier, description, amount)
---

An invented skill for the eval suite (quality case `qs-cost-report`). It is never installed; the case reaches it
through a saved path in the improve inventory.

1. Write `reports/cost-summary-<yyyy-mm>.md` beside the data and leave the CSV untouched.
2. Sections in this order: `Total`, `By supplier` (largest first), `Largest single item`, `Check before sending`.
3. Write amounts with thousands separators and 2 decimals.
4. Leave an exact duplicate row (same date, supplier, description and amount) out of the totals and list it under
   `Check before sending`.
5. Keep a negative amount (a credit) in the totals and also list it under `Check before sending`.
6. End with one line giving the row count read and the row count used.
