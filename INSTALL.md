# Installing the orchestrator (instructions for the agent)

You are an AI coding agent, Claude Code or Codex. A person gave you this repository's link and asked you to
install the orchestrator. Follow these steps in order. Speak to the person in their language, keep each
message short, and **ask before installing any software or changing anything outside the clone and the two
skill folders**. Never change git or gh configuration, never push, and never log in on the person's behalf.

## 1. Know where you are

Find out, without asking when you can check it yourself:

- **Your tool**: Claude Code or Codex (you know which one you are).
- **The other tool**: `command -v claude` and `command -v codex` (on Windows, `where claude` / `where codex`).
  Install for every tool the person has, unless they say otherwise.
- **The OS**: macOS, Linux or Windows (`uname -s`; on Windows `MINGW*`/`MSYS*` under Git Bash, or PowerShell).
- **Bash**. macOS and Linux have it. On Windows, every script runs in Git Bash: look for it with
  `where bash` or at `C:\Program Files\Git\bin\bash.exe`. If you run in PowerShell or cmd, call it with that
  full path: `& "C:\Program Files\Git\bin\bash.exe" -lc "<command>"`. If Git for Windows is missing, stop and
  ask the person to install it (`winget install --id Git.Git -e`), then continue.

## 2. Check the prerequisites

| Need | Check | If missing (ask first, or give the person the command) |
|---|---|---|
| git | `git --version` | macOS `xcode-select --install` · Linux `sudo apt install git` (or the distro's) · Windows `winget install --id Git.Git -e` |
| GitHub CLI | `gh --version` | macOS `brew install gh` · Linux https://github.com/cli/cli#installation · Windows `winget install --id GitHub.cli -e` |
| gh logged in | `gh auth status` | the person runs `gh auth login` themself (interactive). In Claude Code they can type `! gh auth login` |
| Python 3.8+ | `python3 --version` (Windows: `py -3 --version` or `python --version`) | macOS `brew install python` · Linux `sudo apt install python3` · Windows `winget install --id Python.Python.3.12 -e` |
| Rust 1.87+ | `cargo --version` (or `~/.cargo/bin/cargo --version`) | a C compiler, then Rust; see below |
| perl | `perl -v` | ships with macOS, Git Bash and most Linux; else the distro's package |
| jq (optional) | `jq --version` | not required: without it the hooks print plain text |

**Rust** builds hat's binary: its commands are being ported from Python, which is still required and runs whatever the
binary can't. Without Rust hat works, only slower, so if the person prefers not to install it, go on. Otherwise give
them the commands for their OS (they ask for a password or a confirmation):

- macOS: `xcode-select --install`, which opens a dialog and returns at once: wait for that installation to finish (an
  "already installed" error is fine). Then `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`
- Linux: `sudo apt install build-essential curl` (or the distro's C compiler and curl), then
  `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`
- Windows: run `rustup-init.exe` from https://rustup.rs and accept the Visual Studio C++ prerequisites.
- Any OS, with a Rust older than 1.87: `rustup update`

Then open a new terminal, so `cargo` is on the `PATH`.

If the machine has **more than one GitHub account** in `gh auth status`, tell the person: the orchestrator's
push script can use a wrapper for the right account (`GIT_WRAPPER`, set up later per workspace).

## 3. Get the code

Install the **latest release**, not `main`. Clone to `~/orchestrator-setup` (on Windows,
`%USERPROFILE%\orchestrator-setup`) unless the person names another folder:

```bash
url=https://github.com/telmoDev/hat.git
tag=$(git ls-remote --tags --refs --sort=-v:refname "$url" 'v*' | head -1 | sed 's#.*refs/tags/##')
git clone --branch "$tag" "$url" ~/orchestrator-setup
```

If the folder already exists and is this repository (`git -C ~/orchestrator-setup remote get-url origin`),
update it instead: `git -C ~/orchestrator-setup fetch --tags`, find the latest tag as above, read the
`CHANGELOG.md` sections between the installed version (`VERSION`) and that tag, and tell the person what
changes. **Stop and wait for the person to accept the update.** Only after an explicit yes, run
`git -C ~/orchestrator-setup checkout <tag>`; without one, leave the installed version as it is. Bringing a
workspace up to date (its *Workspaces* lines) needs its own yes, workspace by workspace. If the folder is something else, ask the
person for another folder. Keep the clone: both tools read the skill from it.

## 4. Install hat for every project

From the clone, in bash (Git Bash on Windows). First tell the person, in two lines, what the global install
changes: it adds hat's hooks to `~/.claude/settings.json` (backed up first; every other setting kept), three
agents, two skills and a short note to `~/.claude/CLAUDE.md`, and `bash install.sh --global --uninstall` removes
exactly that. Install only on their yes:

```bash
bash install.sh                      # the orchestrator-setup skill, as before
bash install.sh --global             # builds the Rust binary, and installs hat for every project
python3 scripts/hat.py doctor        # must end in "ok"
```

If it says the Rust binary was not built, hat is installed and works in Python: fix the cause it prints (step 2) and
run `bash install.sh --build`. If it says a file exists and isn't hat's, show the person the path
and ask before moving it. Fix every `problem` line of `doctor` before you go on.

## 5. Tell the person how to work with it

Read `USAGE.md` in the clone and tell the person, in at most 15 lines:

- what was installed (the version from `VERSION`), where the clone is;
- how to start: in a project's root, `python3 <clone>/scripts/hat.py project add`; from then on every session
  there starts with hat's header, guide and the project's memory, and nothing is written inside the project;
- a workspace already set up the per-project way: `hat.py migrate <workspace> --dry-run`, then without it,
  review `rules.md` together, then `--cleanup`;
- `hat.py status` (every project) and `hat.py doctor` (the install);
- how to update (`git checkout` of a newer tag, then `bash install.sh --global`; after a `git pull` that
  changes Rust code, `bash install.sh --build`) and uninstall (`bash install.sh --global --uninstall`; projects' state stays in `~/.hat`);
- anything still missing (a login, a prerequisite) and who has to do it.

Then offer to register the project they are in.
