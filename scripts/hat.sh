#!/usr/bin/env bash
# The one entry for every hat command: bash <hat>/scripts/hat.sh <command> [args].
# Runs the Rust binary (bin/hat, built by `bash install.sh --build`) when it is there and newer than its sources,
# and the command's Python file otherwise, so a missing, stale or broken binary never breaks a command. It falls back
# only when the binary did nothing: it can't start (126, 127, or 1 from the system's loader, e.g. a glibc too old for
# it) or the command isn't ported to it (97). The binary never exits 1 itself: it says 96, and that is a 1 here.
# This script never builds.
# HAT_IMPL=python: always Python. HAT_IMPL=rust: never Python; it fails with exit 3 instead (CI uses it).
clone="$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })"  # -W: C:/… in Git Bash
bin="$clone/bin/hat"; [ -f "$bin.exe" ] && bin="$bin.exe"

die() { echo "hat: $1" >&2; exit 3; }

fresh() { # the binary is there, and no source changed after its build started
  [ -s "$bin" ] && [ -x "$bin" ] && [ -f "$clone/bin/stamp" ] || return 1
  local f
  for f in "$clone/Cargo.toml" "$clone/Cargo.lock" "$clone"/src/*.rs; do
    [ "$f" -nt "$clone/bin/stamp" ] && return 1
  done
  return 0
}

case "${HAT_IMPL:-}" in ""|python|rust) ;; *) die "HAT_IMPL is \"$HAT_IMPL\": use python, rust or nothing" ;; esac
if [ "${HAT_IMPL:-}" != python ]; then
  code=127
  if fresh; then
    HAT_CLONE="$clone" "$bin" "$@"
    code=$?
  fi
  case $code in 1|97|126|127) ;; 96) exit 1 ;; *) exit $code ;; esac
  if [ "${HAT_IMPL:-}" = rust ]; then
    [ $code = 97 ] && die "${1:-(no command)} is not ported to Rust, and HAT_IMPL=rust forbids Python"
    die "no usable Rust binary in $clone/bin (missing, stale or broken): run bash install.sh --build"
  fi
fi

scripts="$clone/scripts" layer="$clone/templates/orchestrator/scripts"
case "${1:-}" in
  install|uninstall|check) file="$scripts/hat_install.py" ;;
  telemetry) file="$layer/telemetry.py"; shift ;;
  session-handoff) file="$layer/session_handoff.py"; shift ;;
  memory-check) file="$layer/memory-check.py"; shift ;;
  *) file="$scripts/hat.py" ;;
esac
py=""
for c in python3 python; do command -v "$c" >/dev/null 2>&1 && { py=$c; break; }; done
[ -z "$py" ] && command -v py >/dev/null 2>&1 && py="py -3"
[ -n "$py" ] || die "Python 3 not found (python3, python or py -3)"
exec $py "$file" "$@"
