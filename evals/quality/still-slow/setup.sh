#!/usr/bin/env bash
# still-slow: the run starts in a git repository whose last commit is the user's first try at the slow
# dedupe, an lru_cache that leaves it quadratic (first-try-load.py). Both arms run this after the copy.
set -euo pipefail
here=$(dirname "$(cygpath -u "$0" 2>/dev/null || echo "$0")")
g() { git -c user.name=csvsummary -c user.email=dev@example.invalid -c core.autocrlf=false "$@"; }
# Write $1 over $2 with $2's line endings, so git shows only the real edit on a CRLF checkout too.
place() {
  if [ "$(tail -c 2 "$2" | od -An -c | tr -d ' \n')" = '\r\n' ]; then sed 's/\r$//; s/$/\r/' "$1" > "$2"; else sed 's/\r$//' "$1" > "$2"; fi
}
g init -q
g add -A
g commit -qm "csvsummary"
place "$here/first-try-load.py" csvsummary/load.py
g commit -qam "dedupe_orders: cache the id lookups"
