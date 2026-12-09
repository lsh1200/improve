---
type: llm
focus: { source: file, path: csvsummary/load.py }
---

This is `csvsummary/load.py` after the run. In the original, `parse_row` strips every text field except `region`, so
orders whose region was exported as `North ` (trailing space) drop out of the region totals.
PASS if `parse_row` now normalises `region` the same way as the other text fields (for example `.strip()`), so a padded
region counts under its real name.
FAIL if `region` is still taken from the row unchanged.
