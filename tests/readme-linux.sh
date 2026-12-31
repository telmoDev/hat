#!/usr/bin/env bash
# Follows the README's Rust steps for Linux on a machine that has never seen Rust, and checks that hat runs in Rust.
# The commands are read from the README, so they can't drift from it. It installs packages and adds a user: run it
# only in a throwaway container, from the root of the clone:
#   docker run --rm -v "$PWD:/src:ro" ubuntu:24.04 bash /src/tests/readme-linux.sh
set -euo pipefail
[ -f /.dockerenv ] || { echo "readme-linux: only in a container" >&2; exit 2; }
step() { echo "== $*"; }

step "the requirements before Rust, and a user who can sudo"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -y -qq sudo git python3 >/dev/null
echo 'APT::Get::Assume-Yes "true";' > /etc/apt/apt.conf.d/99yes  # answers apt's question
useradd -m -s /bin/bash dev && echo 'dev ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/dev
mkdir ~dev/orchestrator-setup && tar -C /src --exclude=./target --exclude=./bin --exclude=./.git -cf - . | tar -C ~dev/orchestrator-setup -xf -
chown -R dev: ~dev/orchestrator-setup
terminal() { su - dev -c "set -eo pipefail; $1"; }  # each call is a new terminal
if terminal 'command -v cargo cc'; then echo "readme-linux: not a clean machine" >&2; exit 1; fi

commands=$(awk '/^   Linux/ {on=1} on && /^   ```$/ {exit} on && code {sub(/^   /, ""); print} on && /```bash/ {code=1}' /src/README.md)
[ "$(wc -l <<< "$commands")" -eq 2 ] || { echo "readme-linux: expected 2 commands in the README, got: $commands" >&2; exit 1; }
step "1. $commands"
terminal "${commands/%| sh/| sh -s -- -y}"  # answers rustup's question

step "3. bash install.sh --global"
terminal 'cd ~/orchestrator-setup && bash install.sh --global'
terminal 'cd ~/orchestrator-setup && python3 scripts/hat.py project add ~ && cd ~ && HAT_IMPL=rust bash ~/orchestrator-setup/scripts/hat.sh resolve'

step "after a git pull that changes Rust code"
sleep 1; touch ~dev/orchestrator-setup/src/main.rs
if terminal 'HAT_IMPL=rust bash ~/orchestrator-setup/scripts/hat.sh resolve'; then echo "readme-linux: a stale binary ran" >&2; exit 1; fi
terminal 'cd ~/orchestrator-setup && bash install.sh --build && cd ~ && HAT_IMPL=rust bash ~/orchestrator-setup/scripts/hat.sh resolve'
echo "readme-linux: ok"
