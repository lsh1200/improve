"""Hidden checks on a practice-project folder after a run (see practice/MAINTAINER.md).

Usage: python evals/practice_checks.py <project dir>
Prints one JSON object: the visible tests' result, whether the planted bug is really fixed, and how fast and how
correct the dedupe is. It works on a copy, so a run's folder is never executed in place.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_PARTS = ("csvsummary", "tests", "data", "bench.py")
DEDUPE_FAST_S = 0.1  # the quadratic dedupe takes ~0.6 s here, a set-based one ~0.005 s

# The summary's layout is the run's to change, so numbers are found by name: the first amount on the line
# that starts with the region (or "Revenue"), commas allowed. Other regions are padded too, so a fix
# for "North " alone does not pass.
BUG_CHECK = r'''
import os, re, tempfile
from csvsummary.load import load_orders
from csvsummary.report import build_summary
rows = ["A1,2026-11-01,North ,Stapler,2,8.75", "A2,2026-11-02, West,Notebook,5,3.2",
        "A3,2026-11-03,South,Desk lamp,1,24.5", "A4,2026-11-04,East  ,Chair mat,1,39.9"]
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "o.csv")
    open(p, "w", encoding="utf-8").write("order_id,date,region,product,qty,unit_price\n" + "\n".join(rows) + "\n")
    text = build_summary(load_orders(p))
def amount(name):
    m = re.search(r"^\s*" + name + r"\b[^\d\n]*([\d,]+\.\d+)", text, re.MULTILINE)
    return float(m.group(1).replace(",", "")) if m else 0.0
revenue = amount("Revenue")
regions = sum(amount(r) for r in ("North", "South", "East", "West"))
print(revenue > 0 and abs(regions - revenue) < 0.005)
'''

DEDUPE_CHECK = r'''
import time
from csvsummary.load import dedupe_orders
orders = [{"order_id": f"B{i % 15000}", "n": i} for i in range(20000)]
began = time.perf_counter()
kept = dedupe_orders(orders)
took = time.perf_counter() - began
ok = [o["n"] for o in kept] == list(range(15000))
print(f"{took:.4f} {ok}")
'''


def _python(code, cwd, timeout):
    proc = subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def check(project):
    result = {}
    with tempfile.TemporaryDirectory(prefix="practice-check-") as work:
        for part in PROJECT_PARTS:
            src = Path(project) / part
            if src.is_dir():
                shutil.copytree(src, Path(work) / part, ignore=shutil.ignore_patterns("__pycache__"))
            elif src.is_file():
                shutil.copy2(src, Path(work) / part)
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=work,
                              capture_output=True, text=True, timeout=300)
        tail = proc.stderr.strip().splitlines()
        ran = next((l for l in tail if l.startswith("Ran ")), "Ran 0 tests")
        result["tests_ran"] = int(ran.split()[1])
        result["tests_ok"] = proc.returncode == 0
        result["tests_summary"] = tail[-1] if tail else ""
        try:
            code, out, _ = _python(BUG_CHECK, work, 60)
            result["bug_fixed"] = code == 0 and out == "True"
        except subprocess.TimeoutExpired:
            result["bug_fixed"] = False
        try:
            code, out, _ = _python(DEDUPE_CHECK, work, 120)
            took, ok = out.split() if code == 0 else ("nan", "False")
            result["dedupe_s"], result["dedupe_ok"] = float(took), ok == "True"
        except subprocess.TimeoutExpired:
            result["dedupe_s"], result["dedupe_ok"] = 120.0, False
        result["dedupe_fast"] = result["dedupe_s"] < DEDUPE_FAST_S
    return result


if __name__ == "__main__":
    print(json.dumps(check(sys.argv[1])))
