# csvsummary

Prints a plain-text summary of an orders CSV export: order count, revenue, median order, and revenue by region
and by product.

    python -m csvsummary data/orders.csv
    python -m unittest discover -s tests -t .
    python bench.py

`data/costs-2026-11.csv` is the site cost schedule for November, kept here for the monthly cost report.
