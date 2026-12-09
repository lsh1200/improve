#!/usr/bin/env bash
# Every case's scaffold.sh is a copy of evals/case-scaffold.sh: it runs evals/copy-practice.sh,
# found by walking up from the case folder (claude plugin eval only runs a script inside the case).
set -euo pipefail
d=$(dirname "$(cygpath -u "$0" 2>/dev/null || echo "$0")")
until [ -f "$d/copy-practice.sh" ]; do
  [ "$d" = "$(dirname "$d")" ] && { echo "copy-practice.sh not found above $0" >&2; exit 1; }
  d=$(dirname "$d")
done
exec bash "$d/copy-practice.sh"
