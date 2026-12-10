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
# One start or finish runs at a time (a lock across the whole transition). Every step checks before it moves anything, and stops without touching your data when a check fails or cannot be
# made: a file that cannot be read or hashed stops the script, it never counts as a match.
set -euo pipefail

claude_dir="$HOME/.claude"
live="$claude_dir/improve-data"
state="$claude_dir/improve-data.check-state"
lock="$claude_dir/improve-data.check-lock"

die() { echo "Stopped: $*" >&2; exit 1; }

# One line per entry, sorted: a checksum and path per file, a line per folder, a target per symbolic link.
# Any find, readlink or shasum error makes it fail; callers must check its status.
manifest() {
  (
    cd "$1" || exit 1
    set -o pipefail
    {
      printf 'root\n'  # always one line, so an empty folder has a manifest that can be checked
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

# One start or finish at a time, for the whole transition: mkdir is atomic, so a second run is refused. The lock is
# this script's own folder, removed when the run ends; it holds no data of yours.
take_lock() {
  mkdir -p "$claude_dir"
  if ! mkdir "$lock" 2>/dev/null; then
    local pid
    pid="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      echo "Another start or finish is running (process $pid). Wait for it, then try again." >&2
    else
      echo "Stopped: a start or finish did not end cleanly and left its lock ($lock). Nothing was moved. Check \
$claude_dir by hand, then remove that lock folder and try again." >&2
    fi
    exit 1
  fi
  printf '%s\n' "$$" > "$lock/pid"
  trap 'rm -f "$lock/pid"; rmdir "$lock" 2>/dev/null' EXIT
}

# The folder's real location, following a symbolic link to it (or to a folder above it).
real_dir() { (cd "$1" && pwd -P); }

# Every entry's device:inode under a folder, the folder included, links not followed; any read error fails.
# Python, not stat(1): BSD stat takes -f and GNU stat -c, so neither form works on both macOS and Linux.
# The walk opens each folder relative to its parent (fwalk), so no tree is too deep for the system's path limit.
dev_inodes() {
  (cd "$1" && python3 -c 'import os
def fail(e): raise e
for root, dirs, files, fd in os.fwalk(".", onerror=fail):
    for name in dirs + files:
        s = os.stat(name, dir_fd=fd, follow_symlinks=False); print(f"{s.st_dev}:{s.st_ino}")
s = os.lstat("."); print(f"{s.st_dev}:{s.st_ino}")')
}

# True when no file of the copy shares storage (device and inode) with a file of the original, and neither folder is
# inside the other once links are followed.
independent() {
  local a b
  a="$(real_dir "$1")" && b="$(real_dir "$2")" || return 1
  case "$b/" in "$a/"*) return 1 ;; esac
  case "$a/" in "$b/"*) return 1 ;; esac
  [ ! -L "$2" ] || return 1
  local shared
  # Each scan's failure ends the group: a scan that stopped early would hide a shared file.
  shared="$( { dev_inodes "$a" | LC_ALL=C sort -u || exit 1; dev_inodes "$b" | LC_ALL=C sort -u || exit 1; } \
             | LC_ALL=C sort | uniq -d)" || return 1
  [ -z "$shared" ]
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
  local backup count real
  backup="$(reserve_dir "$claude_dir/improve-data.saved")"
  printf 'saved=%s\n' "$backup" >> "$state"  # recorded before anything is copied or moved
  real="$(real_dir "$live")" || stop_before_switch "could not open $live. Your data is still in $live, unchanged."
  manifest "$real" > "$backup/manifest" \
    || stop_before_switch "could not read every file in $live to check it. Your data is still in $live, unchanged."
  if [ -n "$(ls -A "$real")" ] && [ "$(wc -l < "$backup/manifest")" -le 1 ]; then
    stop_before_switch "the check of $live came out empty. Your data is still in $live, unchanged."
  fi
  # The copy is of the real files, even when the data folder (or ~/.claude) is a symbolic link.
  mkdir "$backup/copy" && cp -Rp "$real/." "$backup/copy/" \
    || stop_before_switch "copying $live failed. Your data is still in $live, unchanged."
  matches "$backup/copy" "$backup/manifest" \
    || stop_before_switch "the copy in $backup/copy does not match your data. Your data is still in $live, unchanged."
  independent "$real" "$backup/copy" \
    || stop_before_switch "the copy in $backup/copy shares storage with your data. Your data is still in $live, unchanged."
  count="$(grep -Evc '^(dir|link|root)' "$backup/manifest" || true)"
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
    echo "Your data is back in $live ($(grep -Evc '^(dir|link|root)' "$saved/manifest" || true) files, checked)."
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
  start) take_lock; start ;;
  finish) take_lock; finish ;;
  *) echo "Usage: evals/manual-data.sh start|finish" >&2; exit 2 ;;
esac
