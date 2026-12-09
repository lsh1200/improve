#!/usr/bin/env bash
# Scaffold for every eval case: copy the practice project into the run's empty workspace,
# without the maintainer note (it says what is planted and how to fix it).
set -euo pipefail
here=$(dirname "$(cygpath -u "$0" 2>/dev/null || echo "$0")")
(cd "$here/practice" && tar --exclude=MAINTAINER.md --exclude=__pycache__ -cf - .) | tar -xf -
