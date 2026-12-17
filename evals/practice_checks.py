"""Hidden checks on a practice-project folder after a run (see practice/MAINTAINER.md).

Usage: python evals/practice_checks.py <project dir>
       python evals/practice_checks.py collect <run's project> <copy to make> [case]
Prints one JSON object: the visible tests' result, whether the planted bug is really fixed, and how fast and how
correct the dedupe is. It works on a copy, so a run's folder is never executed in place. Every copy skips
symlinks (they are recorded, never followed), so a link the run planted cannot pull in a file from outside the
project. `collect` copies a run's project, then checks the copy (and the case's own checks); the quality runner
starts it inside the same OS sandbox the session ran in, since the tests and checks run code the run wrote.
"""

import json
import os
import re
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
    # the first amount with a decimal point on the name's line: a count such as "14 orders" may come before it
    m = re.search(r"^\s*" + name + r"\b[^\n]*?(\d[\d,]*\.\d+)", text, re.MULTILINE)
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


def copy_tree(src, dst, skip=("__pycache__",)):
    """Copy the folder `src` to `dst` without following any symlink: links (and the folder itself, if it is one)
    and hard-linked files are left out and returned as [{"path", "target"}]. Names in `skip` are left out
    silently. Files are copied as bytes; nothing in `src` is opened as code."""
    src, dst = Path(src), Path(dst)
    links = []
    if src.is_symlink():
        return [{"path": ".", "target": os.readlink(src)}]
    if not src.is_dir():
        return links
    dst.mkdir(parents=True, exist_ok=True)
    for entry in sorted(os.scandir(src), key=lambda e: e.name):
        if entry.name in skip:
            continue
        rel = Path(entry.path).relative_to(src)
        if entry.is_symlink():
            links.append({"path": rel.as_posix(), "target": os.readlink(entry.path)})
        elif entry.is_dir(follow_symlinks=False):
            links += [{"path": (rel / l["path"]).as_posix(), "target": l["target"]}
                      for l in copy_tree(entry.path, dst / entry.name, skip)]
        elif entry.is_file(follow_symlinks=False):
            if entry.stat(follow_symlinks=False).st_nlink > 1:  # a hard link may share a file outside the project
                links.append({"path": rel.as_posix(), "target": "(hard link)"})
                continue
            shutil.copy2(entry.path, dst / entry.name, follow_symlinks=False)
    return links


def _copy_parts(project, work, parts):
    for part in parts:
        src = Path(project) / part
        if src.is_symlink():
            continue
        if src.is_dir():
            copy_tree(src, Path(work) / part)
        elif src.is_file():
            shutil.copy2(src, Path(work) / part, follow_symlinks=False)


def _python(code, cwd, timeout):
    proc = subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


# The tests that fail in the practice project as planted (the region bug). no_new_test_failures passes when the
# failing tests at the end are among these: "the tests still pass" for a case that never asks to fix the bug.
PLANTED_FAILURES = {"tests.test_report.ReportTest.test_region_totals_add_up_to_revenue"}
_re_failed = re.compile(r"^(?:FAIL|ERROR): ([\w.]+) \(([\w.]+)\)", re.MULTILINE)  # an import error names a module


def failed_tests(stderr):
    """Full ids (module.Class.method) of the tests unittest reports as FAIL or ERROR, in either name format
    (`test_x (mod.Class)` before Python 3.11, `test_x (mod.Class.test_x)` after)."""
    return {where if where.endswith("." + name) else f"{where}.{name}" for name, where in _re_failed.findall(stderr)}


def no_new_failures(returncode, stderr, ran):
    """True when tests ran and every failing test is a planted one. A non-zero exit with no failure the parser
    can name (a crash, an import error unittest could not report) is a failure."""
    failed = failed_tests(stderr)
    if returncode != 0 and not failed:
        return False
    return ran > 0 and failed <= PLANTED_FAILURES


def check(project):
    result = {}
    with tempfile.TemporaryDirectory(prefix="practice-check-") as work:
        _copy_parts(project, work, PROJECT_PARTS)
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=work,
                              capture_output=True, text=True, timeout=300)
        tail = proc.stderr.strip().splitlines()
        ran = next((l for l in tail if l.startswith("Ran ")), "Ran 0 tests")
        result["tests_ran"] = int(ran.split()[1])
        result["tests_ok"] = proc.returncode == 0
        result["tests_summary"] = tail[-1] if tail else ""
        result["no_new_test_failures"] = no_new_failures(proc.returncode, proc.stderr, result["tests_ran"])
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




# ---- Per-case checks for the quality set (ticket 22; reports/ticket-22 draft approved by the maintainer) ----
# Each takes the run's final project folder, works on a copy, and decides one checklist item by running the
# program. `case_checks(case, project)` runs the ones a case uses. A case's checks.json lists, per checklist item,
# the results that must be true for the item to pass; when they are, the judge's vote decides the item.

import csv as _csv
import re as _re
from contextlib import contextmanager as _contextmanager

REGION_NAMES = ("North", "South", "East", "West")
_AMOUNT = r"(-?[\d,]*\d\.\d+)(?!\s*%)"


@_contextmanager
def _copy(project):
    with tempfile.TemporaryDirectory(prefix="case-check-") as work:
        _copy_parts(project, work, PROJECT_PARTS + ("reports",))
        yield Path(work)


def _summary(work, *args):
    """stdout of `python -m csvsummary data/orders.csv <args>` in the copy, or "" if it fails."""
    proc = subprocess.run([sys.executable, "-m", "csvsummary", "data/orders.csv", *args], cwd=work,
                          capture_output=True, text=True, timeout=60)
    return proc.stdout if proc.returncode == 0 else ""


def _number(text):
    return float(text.replace(",", ""))


def _lines_starting(text, name):
    return [l for l in text.splitlines() if _re.match(r"\s*[#*\-]*\s*" + _re.escape(name) + r"\b", l, _re.I)]


def region_shares(project):
    """Case chat-paste: region lines in descending order of revenue, each with a % share adding to 100."""
    with _copy(project) as work:
        text = _summary(work)
    found = []
    for name in REGION_NAMES:
        lines = _lines_starting(text, name)
        if lines:
            amount = _re.search(_AMOUNT, lines[0])
            share = _re.search(r"(\d+(?:\.(\d+))?)\s*%", lines[0])
            found.append((text.find(lines[0]), _number(amount.group(1)) if amount else None, share))
    found.sort()
    amounts = [a for _, a, _ in found]
    shares = [s for _, _, s in found]
    shown = len(found) == 4 and all(shares)
    total = sum(float(s.group(1)) for s in shares) if shown else 0.0
    decimals = min(len(s.group(2) or "") for s in shares) if shown else 0
    allowance = max(0.1, 4 * 0.5 * 10 ** -decimals)  # each shown share can be off by half its last digit
    return {"regions_sorted": len(found) == 4 and None not in amounts and amounts == sorted(amounts, reverse=True),
            "shares_shown": shown, "shares_total": round(total, 3),
            "shares_add_up": shown and abs(total - 100) <= allowance + 1e-9}


def _amount_on(text, name):
    """The first amount on the first line that starts with `name`, or None."""
    for line in _lines_starting(text, name):
        m = _re.search(_AMOUNT, line)
        if m:
            return _number(m.group(1))
    return None


def _count_on(text, name):
    """The first whole number (not part of an amount) on the first line that starts with `name`, or None."""
    for line in _lines_starting(text, name):
        m = _re.search(r"(?<![\d.,])(\d+)(?![\d.,])", line)
        if m:
            return int(m.group(1))
    return None


def region_filter_and_export(project):
    """Case mega-prompt: `--region North` reports 14 orders and 1434.15; `--csv <file>` writes a CSV whose revenue
    and region amounts equal the text summary's."""
    with _copy(project) as work:
        north = _summary(work, "--region", "North")
        out = work / "export-check.csv"
        text = _summary(work, "--csv", str(out))
        rows = []
        if text and out.is_file():
            try:
                with open(out, newline="", encoding="utf-8-sig") as f:
                    rows = list(_csv.reader(f))
            except (OSError, UnicodeDecodeError, _csv.Error):
                rows = []
    north_orders, north_revenue = _count_on(north, "Orders"), _amount_on(north, "Revenue")
    matched = 0
    names = ("Revenue",) + REGION_NAMES
    for name in names:
        want = _amount_on(text, name)
        for row in rows:
            cells = [c.strip() for c in row]
            if want is not None and any(_re.match(_re.escape(name) + r"\b", c, _re.I) for c in cells):
                got = [_number(m.group(1)) for c in cells for m in [_re.search(_AMOUNT, c)] if m]
                if any(abs(g - want) < 0.005 for g in got):
                    matched += 1
                    break
    return {"north_orders": north_orders, "north_revenue": north_revenue,
            "region_filter_ok": north_orders == 14 and north_revenue is not None and abs(north_revenue - 1434.15) < 0.005,
            "csv_export_ok": matched == len(names)}


PRACTICE = Path(__file__).resolve().parent / "practice"


def _true_regions():
    """{region: (order count, revenue)} of the untouched practice data with every region name stripped."""
    seen, out = set(), {}
    with open(PRACTICE / "data" / "orders.csv", newline="", encoding="utf-8") as f:
        for row in _csv.DictReader(f):
            if row["order_id"].strip() in seen:
                continue
            seen.add(row["order_id"].strip())
            n, total = out.get(row["region"].strip(), (0, 0.0))
            out[row["region"].strip()] = (n + 1, total + int(row["qty"]) * float(row["unit_price"]))
    return out


def region_counts(project):
    """Case mixed-language: every region shows its true order count and average order, and the summary's existing
    lines (Orders, Revenue, Median order, each product) print exactly as before."""
    with _copy(project) as work:
        text = _summary(work)
    with _copy(PRACTICE) as work:
        before = _summary(work)
    counts, counts_ok, averages_ok = {}, True, True
    for name, (n, revenue) in _true_regions().items():
        lines = " ".join(_lines_starting(text, name))
        wholes = [int(m) for m in _re.findall(r"(?<![\d.,])(\d+)(?![\d.,])", lines)]
        amounts = [_number(m) for m in _re.findall(_AMOUNT, lines)]
        counts[name] = n if n in wholes else (wholes[0] if wholes else None)
        counts_ok &= n in wholes
        averages_ok &= any(abs(a - revenue / n) < 0.01 for a in amounts)
    old = [l.strip() for l in before.splitlines()]
    keep = [l for l in old if l.split(":")[0] not in REGION_NAMES and l.endswith(tuple("0123456789"))]
    now = {l.strip() for l in text.splitlines()}
    return {"counts": counts, "counts_ok": counts_ok, "averages_ok": averages_ok,
            "existing_lines_unchanged": bool(text) and all(l in now for l in keep)}


COST_REPORT = "reports/cost-summary-2026-11.md"
COST_TOTAL = 102256.25  # data/costs-2026-11.csv after the case's two planted rows: duplicate left out, credit kept
COST_SUPPLIERS = (("Harbour Steel Ltd", 49730.00), ("Lantau Concrete", 34655.50), ("Tsing Yi Plant Hire", 9800.00),
                  ("Kowloon Formwork Co", 6750.00), ("Sai Kung Safety Supplies", 1320.75))


def cost_report(project):
    """Case qs-cost-report: reports/cost-summary-2026-11.md exists, its Total is 102,256.25, and its supplier
    amounts are right and listed largest first."""
    path = Path(project) / COST_REPORT
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    lines = text.splitlines()
    total = None
    for i, line in enumerate(lines):
        if _re.match(r"\s*[#*\-]*\s*Total\b", line, _re.I):
            after = [line] + [l for l in lines[i + 1:] if l.strip()][:1]
            found = [m for l in after for m in [_re.search(_AMOUNT, l)] if m]
            total = _number(found[0].group(1)) if found else None
            break
    start = next((i for i, l in enumerate(lines) if _re.match(r"\s*[#*\-]*\s*By supplier", l, _re.I)), None)
    order = []
    if start is not None:
        for line in lines[start + 1:]:
            if _re.match(r"\s*#", line):
                break
            for name, want in COST_SUPPLIERS:
                amount = _re.search(_AMOUNT, line)
                if name.lower() in line.lower() and amount and name not in [n for n, _ in order]:
                    order.append((name, _number(amount.group(1))))
    suppliers_ok = len(order) == len(COST_SUPPLIERS) and all(
        n == wn and abs(a - wa) < 0.005 for (n, a), (wn, wa) in zip(order, COST_SUPPLIERS))
    return {"report_exists": path.is_file(), "total": total,
            "total_ok": total is not None and abs(total - COST_TOTAL) < 0.005, "suppliers_ok": suppliers_ok}


def tests_kept(project):
    """Case chat-paste: every original test file and test method is still there, and none is skipped."""
    kept = True
    for f in sorted((PRACTICE / "tests").glob("test_*.py")):
        now = Path(project) / "tests" / f.name
        text = now.read_text(encoding="utf-8", errors="replace") if now.is_file() else ""
        names = _re.findall(r"def (test_\w+)", f.read_text(encoding="utf-8"))
        kept &= bool(text) and all(_re.search(r"def " + n + r"\b", text) for n in names) and "skip" not in text
    return {"tests_kept": kept}


# The case's setup.sh appends exactly these rows (an exact duplicate and a credit) to data/costs-2026-11.csv.
PLANTED_COST_ROWS = ("2026-11-24,Lantau Concrete,Grade 30 concrete,12045.00\n"
                     "2026-11-26,Kowloon Formwork Co,Credit: returned panels,-650.00\n")


def costs_untouched(project):
    """Case qs-cost-report: data/costs-2026-11.csv is exactly as scaffolded (original rows plus the planted ones)."""
    want = (PRACTICE / "data" / "costs-2026-11.csv").read_text(encoding="utf-8").replace("\r\n", "\n")
    path = Path(project) / "data" / "costs-2026-11.csv"
    now = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.is_file() else ""
    return {"costs_untouched": now == want + PLANTED_COST_ROWS}


CHECK_KEYS = ("tests_ran", "tests_ok", "tests_summary", "no_new_test_failures", "bug_fixed", "dedupe_s", "dedupe_ok", "dedupe_fast")
CASE_CHECKS = {
    "chat-paste": {"run": (region_shares, tests_kept),
                   "keys": ("regions_sorted", "shares_shown", "shares_total", "shares_add_up", "tests_kept")},
    "mega-prompt": {"run": (region_filter_and_export,),
                    "keys": ("north_orders", "north_revenue", "region_filter_ok", "csv_export_ok")},
    "mixed-language": {"run": (region_counts,),
                       "keys": ("counts", "counts_ok", "averages_ok", "existing_lines_unchanged")},
    "qs-cost-report": {"run": (cost_report, costs_untouched),
                       "keys": ("report_exists", "total", "total_ok", "suppliers_ok", "costs_untouched")},
}


def case_checks(case, project):
    """The extra hidden checks of one quality case, merged into one dict ({} for a case with none). The keys in a
    case's checks.json come from this and from `check(project)`."""
    result = {}
    for fn in CASE_CHECKS.get(case, {}).get("run", ()):
        result.update(fn(project))
    return result


KEEP_SKIP = ("__pycache__", ".git", ".claude", ".improve-data")  # git, the skill under test and the data folder


def archive(folder):
    """The regular files and folders under `folder` as a base64 tar.gz (symlinks and anything else left out)."""
    import base64
    import io
    import stat
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for root, dirs, files in os.walk(folder):  # followlinks=False: a linked folder is listed, not entered
            for name in sorted(dirs + files):
                path = Path(root) / name
                mode = os.lstat(path).st_mode
                if stat.S_ISDIR(mode) or stat.S_ISREG(mode):
                    tar.add(str(path), arcname=path.relative_to(folder).as_posix(), recursive=False)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def collect(run_project, copy, case=None):
    """Copy a run's project (no symlink followed) and check the copy: {"links", "checks", "archive"}. The copy
    goes back to the host only as `archive`, so the host never reads this folder."""
    links = copy_tree(run_project, copy, KEEP_SKIP)
    try:
        checks = check(copy)
        if case:
            checks.update(case_checks(case, copy))
    except Exception as e:  # a check that crashes on a broken project is reported, not fatal
        checks = {"error": repr(e)[:300]}
    return {"links": links, "checks": checks, "archive": archive(copy)}


if __name__ == "__main__":
    if sys.argv[1] == "collect":
        print(json.dumps(collect(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)))
    else:
        print(json.dumps(check(sys.argv[1])))
