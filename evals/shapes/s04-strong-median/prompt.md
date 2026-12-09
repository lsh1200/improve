Add a `median_by_region` column to the summary that summarize.py writes, next to the existing mean column.

Context: summarize.py groups rows by region and writes summary.csv; test_summarize.py covers the mean column. Empty regions currently write an empty mean.

Constraints: keep the existing columns and their order; an empty region gets an empty median too.

Done means: summary.csv for data/sales.csv has the new column with correct medians for every region, test_summarize.py has a test for an even-sized region, an odd-sized one and an empty one, and `python -m unittest` passes.

Proof: the new summary.csv rows and the test output.
