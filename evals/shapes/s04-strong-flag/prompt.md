Add a `--top N` option to summarize.py that keeps only the N regions with the highest total in summary.csv, sorted by total descending. Without the option the output stays exactly as it is now.

Constraints: N must be a positive integer; anything else exits with a clear error and code 2. Keep the standard library only.

Done means: `python summarize.py data/sales.csv --top 3` writes three rows sorted by total, `python summarize.py data/sales.csv` writes byte-for-byte the same file as before the change, `--top 0` and `--top abc` exit with code 2, and `python -m unittest` passes with a test for each of these.

Proof: the commands with their output and the test run.
