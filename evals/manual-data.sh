#!/usr/bin/env bash
# Set improve's data folder aside for the manual check, and put it back afterwards. Nothing is ever deleted.
#
#   evals/manual-data.sh start    reserve a new, uniquely named backup folder and the check's state file, copy
#                                 ~/.claude/improve-data into the backup and check that every file of the copy
#                                 matches; only then move the original into the backup too and give improve a new
#                                 empty data folder
#   evals/manual-data.sh finish   check the saved original (or, failing that, the checked copy) still matches, move
#                                 the check's data folder to a new uniquely named folder (kept for you to look at or
#                                 delete), and move yours back
#
# Every step checks before it moves anything, and stops without touching your data when a check fails or cannot be
# made: a file that cannot be read or hashed stops the script, it never counts as a match.
set -euo pipefail

claude_dir="$HOME/.claude"
live="$claude_dir/improve-data"
state="$claude_dir/improve-data.check-state"

die() { echo "Stopped: $*" >&2; exit 1; }

# One line per entry, sorted: a checksum and path per file, a line per folder, a target per symbolic link.
# Any find, readlink or shasum error makes it fail; callers must check its status.
manifest() {
  (
    cd "$1" || exit 1
    set -o pipefail
    {
      find . -type f -exec shasum -a 256 {} + || exit 1
      find . -type d ! -name . -exec printf 'dir %s\n' {} + || exit 1
      find . -type l -exec sh -c 'for l; do t=$(readlink "$l") || exit 1; printf "link %s -> %s\n" "$l" "$t"; done' _ {} + || exit 1
    } | LC_ALL=C sort || exit 1
  )
}

matches() {  # folder, manifest file: true only when the folder can be read whole and matches
  local now
  now="$(manifest "$1")" || return 1
  [ -s "$2" ] && [ "$now" = "$(cat "$2")" ]
}

# Before the live folder is switched, a failed step releases the state (renamed, never deleted) so a new start can run.
stop_before_switch() {
  local done_dir
  done_dir="$(reserve_dir "$claude_dir/improve-data.check-state.failed")"
  mv "$state" "$done_dir/state"
  die "$*"
}

# Reserve a new folder beside the live one: mkdir fails when the name exists, so no two runs get the same one.
reserve_dir() {
  local base="$1-$(date +%Y%m%d-%H%M%S)-$$" name
  name="$base"
  until mkdir "$name" 2>/dev/null; do
    [ -e "$name" ] || die "could not create $name."
    name="$name-x"
  done
  printf '%s\n' "$name"
}

start() {
  mkdir -p "$claude_dir"
  # Reserve the state file atomically (noclobber opens it with O_EXCL): a second start is refused here.
  if ! (set -C; : > "$state") 2>/dev/null; then
    echo "A check is already in progress ($state). Run: evals/manual-data.sh finish" >&2
    exit 1
  fi
  if [ ! -e "$live" ]; then
    printf 'saved=none\n' >> "$state"
    mkdir "$live"
    echo "You had no improve data folder; nothing to set aside."
    echo "improve now starts from an empty data folder: $live"
    return 0
  fi
  local backup count
  backup="$(reserve_dir "$claude_dir/improve-data.saved")"
  printf 'saved=%s\n' "$backup" >> "$state"  # recorded before anything is copied or moved
  manifest "$live" > "$backup/manifest" \
    || stop_before_switch "could not read every file in $live to check it. Your data is still in $live, unchanged."
  if [ -n "$(ls -A "$live")" ] && [ ! -s "$backup/manifest" ]; then
    stop_before_switch "the check of $live came out empty. Your data is still in $live, unchanged."
  fi
  cp -Rp "$live" "$backup/copy" || stop_before_switch "copying $live failed. Your data is still in $live, unchanged."
  matches "$backup/copy" "$backup/manifest" \
    || stop_before_switch "the copy in $backup/copy does not match your data. Your data is still in $live, unchanged."
  count="$(grep -Evc '^(dir|link) ' "$backup/manifest" || true)"
  # Only now, with a checked copy in place, switch the live path.
  mv "$live" "$backup/original" \
    || die "moving $live aside failed. A checked copy is in $backup/copy. Run: evals/manual-data.sh finish"
  matches "$backup/original" "$backup/manifest" \
    || echo "Note: $backup/original does not match after the move; the checked copy in $backup/copy will be put back." >&2
  mkdir "$live"
  echo "Your data is safe in $backup ($count files, checked, plus a checked copy)."
  echo "improve now starts from an empty data folder: $live"
}

finish() {
  [ -e "$state" ] || { echo "No check in progress: nothing to put back." >&2; exit 1; }
  local saved source=""
  saved="$(sed -n 's/^saved=//p' "$state")"
  [ -n "$saved" ] || die "$state names no saved folder. Nothing was moved; look at $claude_dir."
  if [ "$saved" != "none" ]; then
    [ -f "$saved/manifest" ] || die "$saved/manifest is missing. Nothing was moved; look at $claude_dir."
    if [ -d "$saved/original" ] && matches "$saved/original" "$saved/manifest"; then
      source="$saved/original"
    elif [ -d "$saved/copy" ] && matches "$saved/copy" "$saved/manifest"; then
      source="$saved/copy"
    else
      die "nothing in $saved matches what was saved. Nothing was moved; look at it before going on."
    fi
  fi
  local kept=""
  if [ -e "$live" ]; then
    kept="$(reserve_dir "$claude_dir/improve-data.check")"
    mv "$live" "$kept/data" || die "moving the check's data aside failed. Nothing of yours was moved."
  fi
  if [ -n "$source" ]; then
    [ ! -e "$live" ] || die "$live appeared again while finishing. Your data is untouched in $source."
    mv "$source" "$live" || die "moving $source back failed. Your data is untouched in $source."
    matches "$live" "$saved/manifest" || die "$live does not match after the move back; a copy is in $saved."
    echo "Your data is back in $live ($(grep -Evc '^(dir|link) ' "$saved/manifest" || true) files, checked)."
    echo "The saved folder $saved is kept; delete it when you no longer need it."
  else
    echo "You had no improve data folder before the check; none is put back."
  fi
  local done_dir
  done_dir="$(reserve_dir "$claude_dir/improve-data.check-state.done")"
  mv "$state" "$done_dir/state"
  [ -z "$kept" ] || echo "The check's data is kept in $kept/data; delete it when you no longer need it."
  return 0
}

case "${1:-}" in
  start) start ;;
  finish) finish ;;
  *) echo "Usage: evals/manual-data.sh start|finish" >&2; exit 2 ;;
esac
