"""Time load + summary on a large synthetic export: python bench.py [rows, default 40000]"""

import os
import random
import sys
import tempfile
import time

from csvsummary.load import load_orders
from csvsummary.report import build_summary


def write_export(path, rows):
    rng = random.Random(7)
    with open(path, "w", encoding="utf-8") as f:
        f.write("order_id,date,region,product,qty,unit_price\n")
        for i in range(rows):
            region = rng.choice(["North", "South", "East", "West"])
            f.write(f"B{i},2026-11-{rng.randint(1, 30):02d},{region},Notebook,{rng.randint(1, 6)},3.2\n")


def main():
    rows = int(sys.argv[1]) if len(sys.argv) > 1 else 40000
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "big.csv")
        write_export(path, rows)
        began = time.perf_counter()
        build_summary(load_orders(path))
        print(f"{rows} rows: {time.perf_counter() - began:.2f}s")


if __name__ == "__main__":
    main()
