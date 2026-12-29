#!/usr/bin/env bash
# Install the orchestrator-setup skill for Claude Code (~/.claude/skills) and Codex (~/.agents/skills) by
# linking both to this checkout, so a `git pull` here updates both tools.
#   bash install.sh [--tools claude,codex] [--uninstall | --check]
#   bash install.sh --global [--uninstall | --check]   hat for every project (scripts/hat_install.py); builds hat first
#   bash install.sh --build                            builds the Rust binary into bin/ (after a pull that changes it)
# --check: report, for each tool, whether the skill is linked to this checkout (exit 1 if not), the prerequisites,
# and whether the Rust binary can run.
# macOS and Linux get a symlink. Windows (Git Bash) gets a directory junction, which needs no admin rights
# or developer mode. An existing directory that is not a link is never touched.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
tools="claude,codex" uninstall=no check=no global=no build=no
while [ $# -gt 0 ]; do
  case "$1" in
    --tools) tools="${2:?--tools needs claude, codex or claude,codex}"; shift 2 ;;
    --uninstall) uninstall=yes; shift ;;
    --check) check=yes; shift ;;
    --global) global=yes; shift ;;
    --build) build=yes; shift ;;
    *) echo "usage: bash install.sh [--tools claude,codex] [--uninstall | --check] | --global [--uninstall | --check] | --build" >&2; exit 2 ;;
  esac
done

not_built() { # <cause>
  echo "install: the Rust binary was not built: $1. hat works without it, in Python." >&2
}

build_failed() { # <cause>, and how to get a Rust that builds it
  local tools rust="curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh"
  case "$(uname -s)" in
    Darwin) tools="xcode-select --install   (and wait for it to finish)" ;;
    MINGW*|MSYS*|CYGWIN*) tools="run rustup-init.exe from https://rustup.rs and accept the Visual Studio C++ prerequisites" rust="" ;;
    *) tools="sudo apt install build-essential curl   (or your distribution's C compiler and curl)" ;;
  esac
  not_built "$1"
  { echo "  To build it, install Rust (rustup) if it is missing, or run \`rustup update\` if it is too old:"
    echo "    $tools"
    [ -z "$rust" ] || echo "    $rust"
    echo "  then open a new terminal and run: bash install.sh --build"; } >&2
}

bin_failed() { # <cause>: Rust has nothing to do with it
  not_built "$1"
  echo "  Fix that and run: bash install.sh --build" >&2
}

find_cargo() {
  command -v cargo >/dev/null 2>&1 || PATH="$HOME/.cargo/bin:$PATH"  # a terminal opened before rustup ran
  command -v cargo >/dev/null 2>&1
}

build_binary() { # target/<host>/release/hat → bin/. Sources newer than the stamp make it stale: it is dated first
  local exe="" new="new.$$" host out
  find_cargo || { build_failed "cargo not found"; return 1; }
  mkdir -p "$src/bin" && : > "$src/bin/stamp.$new" || { bin_failed "$src/bin can't be written"; return 1; }
  # Always for this machine, whatever target cargo's configuration sets, so the output's folder is known. An earlier
  # output goes first: it must never pass for the new one.
  if host=$(cargo -vV | sed -n 's/^host: //p') && out="$src/target/$host/release" && rm -f "$out/hat" "$out/hat.exe" &&
    (cd "$src" && CARGO_TARGET_DIR=target cargo build --release --locked --target "$host"); then
    [ -f "$out/hat.exe" ] && exe=.exe
    if [ ! -f "$out/hat$exe" ]; then
      build_failed "cargo left no binary in $out"
    # By rename: a hook that starts meanwhile runs the old binary, or Python while it has the old stamp.
    elif cp "$out/hat$exe" "$src/bin/hat.$new" && mv -f "$src/bin/hat.$new" "$src/bin/hat$exe" &&
      mv -f "$src/bin/stamp.$new" "$src/bin/stamp"; then
      echo "built $src/bin/hat$exe"; return 0
    else
      bin_failed "$src/bin can't be written, or the binary there is in use"
    fi
  else
    build_failed "the build failed, see above"
  fi
  rm -f "$src/bin/hat.$new" "$src/bin/stamp.$new"
  return 1
}

if [ $global = yes ]; then
  py=""; for c in python3 python "py -3"; do $c -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1 && { py=$c; break; }; done
  [ -n "$py" ] || { echo "install: Python 3.8+ not found (python3, python or py -3)" >&2; exit 2; }
  action=install; [ $uninstall = yes ] && action=uninstall; [ $check = yes ] && action=check
  [ $action != install ] || build_binary || true
  exec $py "$src/scripts/hat_install.py" "$action"
fi
if [ $build = yes ]; then build_binary && exit 0; exit 1; fi
windows=no; case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) windows=yes ;; esac
winpath() { (cd "$1" && pwd -W) | sed 's#/#\\#g'; }
winlink() { printf '%s\\%s\n' "$(winpath "$(dirname "$1")")" "$(basename "$1")"; }  # the link, not its target
# Windows' commands get each path as its own argument: quotes inside an argument reach cmd as \", which it rejects.

is_link() { # a symlink, or on Windows a junction
  [ -L "$1" ] && return 0
  [ $windows = yes ] && [ -d "$1" ] && fsutil reparsepoint query "$(winlink "$1")" >/dev/null 2>&1
}

if [ $check = yes ]; then
  status=0
  echo "version $(cat "$src/VERSION" 2>/dev/null || echo unreleased) ($(git -C "$src" describe --tags --always 2>/dev/null || echo "not a git checkout"))"
  for t in ${tools//,/ }; do
    case "$t" in claude) dst="$HOME/.claude/skills/orchestrator-setup" ;; codex) dst="$HOME/.agents/skills/orchestrator-setup" ;; *) echo "install: unknown tool $t" >&2; exit 2 ;; esac
    if is_link "$dst" && [ -f "$dst/SKILL.md" ] && [ "$dst" -ef "$src" ]; then echo "ok      $t: $dst"; else echo "missing $t: $dst"; status=1; fi
  done
  for c in git gh perl; do command -v $c >/dev/null 2>&1 && echo "ok      $c" || { echo "missing $c"; status=1; }; done
  py=""; for c in python3 python "py -3"; do $c -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1 && { py=$c; break; }; done
  [ -n "$py" ] && echo "ok      python ($py)" || { echo "missing python 3.8+"; status=1; }
  gh auth status >/dev/null 2>&1 && echo "ok      gh authenticated" || { echo "missing gh login (gh auth login)"; status=1; }
  command -v jq >/dev/null 2>&1 && echo "ok      jq" || echo "note    jq not found: hooks print plain text instead of JSON (works in both tools)"
  find_cargo && echo "ok      cargo" || echo "note    cargo not found: install Rust to build hat's binary (README, Rust)"
  code=0; HAT_IMPL=rust bash "$src/scripts/hat.sh" resolve >/dev/null 2>&1 || code=$?  # 3: hat.sh has no binary to run
  if [ $code != 3 ]; then echo "ok      hat's Rust binary"
  else echo "note    hat's Rust binary is missing, stale or broken: hat runs in Python (to build it: bash install.sh --build)"; fi
  exit $status
fi

for t in ${tools//,/ }; do
  case "$t" in
    claude) dir="$HOME/.claude/skills" ;;
    codex) dir="$HOME/.agents/skills" ;;
    *) echo "install: unknown tool $t" >&2; exit 2 ;;
  esac
  dst="$dir/orchestrator-setup"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    is_link "$dst" || { echo "install: $dst exists and is not a link; move it away first" >&2; exit 1; }
    # rmdir without /s removes the junction, never what it leads to; its exit code doesn't always tell a failure.
    if [ $windows = yes ]; then cmd //c rmdir "$(winlink "$dst")" || true; else rm "$dst"; fi
    if [ -e "$dst" ] || [ -L "$dst" ]; then echo "install: $dst could not be removed" >&2; exit 1; fi
  fi
  [ $uninstall = yes ] && { echo "removed $dst"; continue; }
  mkdir -p "$dir"
  if [ $windows = yes ]; then
    cmd //c mklink //J "$(winlink "$dst")" "$(winpath "$src")" >/dev/null
  else
    ln -s "$src" "$dst"
  fi
  echo "linked $dst -> $src"
done
