#!/usr/bin/env bash
# Set improve's data folder aside for the manual check, and put it back afterwards. Nothing is ever deleted.
#
#   evals/manual-data.sh start    move ~/.claude/improve-data to a new, uniquely named folder beside it, check that
#                                 every file arrived unchanged, then give improve a new empty data folder
#   evals/manual-data.sh finish   check the saved folder is still complete, move the check's data folder to a new
#                                 uniquely named folder (kept for you to look at or delete), and move yours back
#
# Every step checks before it moves anything, and stops without touching your data when a check fails.
set -euo pipefail

live="$HOME/.claude/improve-data"
state="$HOME/.claude/improve-data.check-state"

manifest() {  # one line per file: its checksum and its path inside the folder, sorted
  (cd "$1" && find . -type f -print0 | sort -z | xargs -0 shasum -a 256 2>/dev/null) || true
}

stamp() { date +%Y%m%d-%H%M%S; }

fresh_name() {  # a path beside the live folder that does not exist yet
  local base="$1" name
  name="$base-$(stamp)-$$"
  while [ -e "$name" ]; do name="$name-x"; done
  printf '%s\n' "$name"
}

start() {
  if [ -e "$state" ]; then
    echo "A check is already in progress ($state). Run: evals/manual-data.sh finish" >&2
    exit 1
  fi
  mkdir -p "$HOME/.claude"
  if [ -e "$live" ]; then
    local saved before after count
    saved="$(fresh_name "$HOME/.claude/improve-data.saved")"
    before="$(manifest "$live")"
    count="$(printf '%s' "$before" | grep -c . || true)"
    mv "$live" "$saved"
    after="$(manifest "$saved")"
    if [ "$before" != "$after" ]; then
      mv "$saved" "$live"
      echo "Stopped: the moved copy did not match, so your data was moved back to $live unchanged." >&2
      exit 1
    fi
    printf '%s\n' "$before" > "$saved.manifest"
    printf 'saved=%s\n' "$saved" > "$state"
    echo "Your data is safe in $saved ($count files, checked)."
  else
    printf 'saved=none\n' > "$state"
    echo "You had no improve data folder; nothing to set aside."
  fi
  mkdir "$live"
  echo "improve now starts from an empty data folder: $live"
}

finish() {
  if [ ! -e "$state" ]; then
    echo "No check in progress: nothing to put back." >&2
    exit 1
  fi
  local saved
  saved="$(sed -n 's/^saved=//p' "$state")"
  if [ "$saved" != "none" ]; then
    if [ ! -d "$saved" ] || [ ! -f "$saved.manifest" ]; then
      echo "Stopped: $saved or its manifest is missing. Nothing was moved; look at $HOME/.claude." >&2
      exit 1
    fi
    if [ "$(manifest "$saved")" != "$(cat "$saved.manifest")" ]; then
      echo "Stopped: $saved no longer matches what was saved. Nothing was moved; look at it before going on." >&2
      exit 1
    fi
  fi
  local kept=""
  if [ -e "$live" ]; then
    kept="$(fresh_name "$HOME/.claude/improve-data.check")"
    mv "$live" "$kept"
  fi
  if [ "$saved" != "none" ]; then
    mv "$saved" "$live"
    mv "$saved.manifest" "$(fresh_name "$HOME/.claude/improve-data.saved-manifest.done")"
    echo "Your data is back in $live ($(manifest "$live" | grep -c . || true) files, checked)."
  else
    echo "You had no improve data folder before the check; none is put back."
  fi
  mv "$state" "$(fresh_name "$HOME/.claude/improve-data.check-state.done")"
  [ -n "$kept" ] && echo "The check's data is kept in $kept; delete it when you no longer need it."
  return 0
}

case "${1:-}" in
  start) start ;;
  finish) finish ;;
  *) echo "Usage: evals/manual-data.sh start|finish" >&2; exit 2 ;;
esac
