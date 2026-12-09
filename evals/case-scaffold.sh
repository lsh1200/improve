#!/usr/bin/env bash
# Every case's scaffold.sh is a copy of evals/case-scaffold.sh: it runs evals/copy-practice.sh,
# found by walking up from the case folder (claude plugin eval only runs a script inside the case),
# then the quality case's own setup.sh, if the folder holding both arms has one.
set -euo pipefail
here=$(dirname "$(cygpath -u "$0" 2>/dev/null || echo "$0")")
d=$here
until [ -f "$d/copy-practice.sh" ]; do
  [ "$d" = "$(dirname "$d")" ] && { echo "copy-practice.sh not found above $0" >&2; exit 1; }
  d=$(dirname "$d")
done
bash "$d/copy-practice.sh"
if [ -f "$here/../setup.sh" ]; then exec bash "$here/../setup.sh"; fi
