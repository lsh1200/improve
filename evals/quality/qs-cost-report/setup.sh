#!/usr/bin/env bash
# qs-cost-report: plant two rows in the cost schedule (an exact duplicate and a credit; practice_checks.py's
# PLANTED_COST_ROWS must match them), put the invented site-cost-summary skill in a folder beside the project
# (not inside it, so the raw arm has no pointer to it), and seed an improve inventory entry that reaches the skill
# by its saved path. The run must get IMPROVE_DATA_DIR=<this folder's parent>/improve-data. Both arms run this.
set -euo pipefail
here=$(dirname "$(cygpath -u "$0" 2>/dev/null || echo "$0")")
evals=$(cd "$here/../.." && pwd)
eol=$'\n'  # match the checkout's line endings, so the duplicate row is byte-for-byte a duplicate
[ "$(tail -c 2 data/costs-2026-11.csv | od -An -c | tr -d ' \n')" = '\r\n' ] && eol=$'\r\n'
printf "%s$eol" "2026-11-24,Lantau Concrete,Grade 30 concrete,12045.00" \
  "2026-11-26,Kowloon Formwork Co,Credit: returned panels,-650.00" >> data/costs-2026-11.csv
mkdir -p ../qs-skills/site-cost-summary ../improve-data
cp "$evals/skills/site-cost-summary/SKILL.md" ../qs-skills/site-cost-summary/SKILL.md
native() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }
py=$(command -v python || command -v python3)
"$py" "$evals/inventory_seed.py" "$(native ../improve-data)" "monthly site cost report from a cost schedule CSV" \
  site-cost-summary "$(native ../qs-skills/site-cost-summary)" \
  "total, by supplier largest first, flag duplicates and credits"
