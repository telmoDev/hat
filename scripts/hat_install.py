#!/usr/bin/env python3
"""hat's global install (G3, docs/meta-harness/global-install.md): wire hat once, for every project.
  python3 scripts/hat_install.py install     (bash install.sh --global)
  python3 scripts/hat_install.py uninstall   (bash install.sh --global --uninstall)
  python3 scripts/hat_install.py check       (bash install.sh --global --check)
install adds to ~/.claude/settings.json (or $CLAUDE_CONFIG_DIR's, for another account: each account gets its own
wiring, all of them one hat and one ~/.hat) the hooks that call scripts/hat-hook.sh (they act only in registered
projects), a short pointer block to ~/.claude/CLAUDE.md, the agents
guide/agents/hat-*.md to ~/.claude/agents/, and links from ~/.claude/skills/ and ~/.agents/skills/ to guide/skills/.
When Codex is set up (~/.codex), it gets the pointer in AGENTS.md and the push guard in hooks.json.
Everything it adds is recorded in ~/.hat/install.json, and uninstall removes exactly that. It keeps every other
setting, backs settings.json and hooks.json up before its first change, and refuses, changing nothing, when a file it would write
already exists and isn't its own. Compaction settings are only proposed: they stay the user's. Standard library
only, no network, no model calls.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

CLONE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(CLONE, "scripts", "hat-hook.sh").replace("\\", "/")
WINDOWS = os.name == "nt"
BEGIN, END = "<!-- hat:begin -->", "<!-- hat:end -->"
POINTER = """%s
hat is installed (%s). In a project registered with hat, the session start names the project and tells you
to read hat's guide and the project's rules: follow them. Elsewhere hat adds nothing; ignore this note. To use
hat in a project: `python3 %s/scripts/hat.py project add` from its root.
%s
""" % (BEGIN, CLONE.replace("\\", "/"), CLONE.replace("\\", "/"), END)

# (event, matcher, hook, args, timeout): what the per-project settings template wires, through the global entry.
HOOKS = [
    ("SessionStart", None, "context", "", 10),
    ("SessionStart", None, "session-memory", "", 10),
    ("SessionStart", None, "decision-index", "", 10),
    ("SessionStart", None, "session-handoff", "start", 10),
    ("SessionStart", None, "telemetry", "hook claude", 10),
    ("SessionEnd", None, "telemetry", "hook claude", 5),
    ("SessionEnd", None, "session-handoff", "end", 5),
    ("PreCompact", None, "session-handoff", "compact", 5),
    ("PreCompact", None, "telemetry", "hook claude", 5),
    ("SubagentStart", None, "telemetry", "hook claude", 5),
    ("SubagentStop", None, "telemetry", "hook claude", 5),
    ("PostToolUse", "Agent|Task", "telemetry", "hook claude", 5),
    ("PostToolUseFailure", "Agent|Task", "telemetry", "hook claude", 5),
    ("PreToolUse", "Bash", "push-guard", "", 10),
]
# The ones Codex gets too, in ~/.codex/hooks.json: the same command. The others read Claude Code's own payloads.
CODEX_HOOKS = [h for h in HOOKS if h[2] == "push-guard"]


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def claude_dir():
    """The Claude Code config folder to wire: CLAUDE_CONFIG_DIR (an alias like claude-work for another account),
    else ~/.claude. Every account's hooks call the same clone and share hat's home: one hat for all of them."""
    return os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or home(".claude")).replace("\\", "/")


def hat_home(*parts):
    return os.path.join(os.environ.get("HAT_HOME") or home(".hat"), *parts)


def command(hook, args):
    return ('bash "%s" %s %s' % (HOOK, hook, args)).strip()


def read(path):
    try:
        with open(path, encoding="utf-8", newline="") as f:  # bytes as they are: CRLF stays CRLF
            return f.read()
    except FileNotFoundError:
        return None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".hat-tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".hat-tmp", path)


def is_link(path):
    try:
        os.readlink(path)  # a symlink, or a junction on Windows
        return True
    except (OSError, ValueError, AttributeError):
        return False


def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if WINDOWS:  # a directory junction needs no admin rights or developer mode
        # mklink takes Windows paths only: the config folder is kept with forward slashes
        subprocess.run(["cmd", "/c", "mklink", "/J", os.path.normpath(dst), os.path.normpath(src)], check=True,
                       capture_output=True)
    else:
        os.symlink(src, dst)


def unlink(path):
    if WINDOWS and os.path.isdir(path) and not os.path.islink(path):
        os.rmdir(path)  # removes the junction, never its target
    else:
        os.remove(path)


# Only the skills the orchestrator invokes are linked globally: every session on the machine lists their
# descriptions, in a project or not. The standards and pre-pr-review are read by path from the brief.
GLOBAL_SKILLS = ("orchestrator-metrics", "sync-memory")


def skills():
    base = os.path.join(CLONE, "guide", "skills")
    return [n for n in GLOBAL_SKILLS if os.path.isfile(os.path.join(base, n, "SKILL.md"))]


def agents():
    base = os.path.join(CLONE, "guide", "agents")
    return sorted(n for n in os.listdir(base) if n.endswith(".md"))


def load_all():
    """{config dir: what was installed there}. A v0.9.0 manifest (one install, ~/.claude) reads as the default's."""
    text = read(hat_home("install.json"))
    data = json.loads(text) if text else {}
    if "installs" not in data:
        data = {"installs": {os.path.realpath(home(".claude")).replace("\\", "/"): data} if data else {}}
    return data


def manifest(data, cdir):
    return data["installs"].setdefault(cdir, {"agents": [], "links": [], "blocks": [], "hooks": []})


def save_all(data):
    data["installs"] = {k: v for k, v in data["installs"].items() if any(v.get(x) for x in ("agents", "links", "hooks"))}
    if data["installs"]:
        write(hat_home("install.json"), json.dumps(data, indent=2) + "\n")
    elif os.path.exists(hat_home("install.json")):
        os.remove(hat_home("install.json"))


def installed_dirs():
    return sorted(load_all()["installs"])


def targets(cdir):
    """Every file or link install would own for that config folder: (kind, path, source). The Codex skill links
    (~/.agents/skills) are shared by every account."""
    out = [("agent", os.path.join(cdir, "agents", n), os.path.join(CLONE, "guide", "agents", n)) for n in agents()]
    for name in skills():
        src = os.path.join(CLONE, "guide", "skills", name)
        out += [("link", os.path.join(cdir, "skills", name), src), ("link", home(".agents", "skills", name), src)]
    return out


def conflicts(data, cdir):
    ours = {p for e in data["installs"].values() for p in e.get("agents", []) + e.get("links", [])}
    bad = []
    for kind, path, src in targets(cdir):
        if not os.path.lexists(path) or path in ours:
            continue
        if kind == "agent" and read(path) == read(src):
            continue
        if kind == "link" and is_link(path) and os.path.realpath(path) == os.path.realpath(src):
            continue
        bad.append(path)
    return bad


def add_block(path):
    text = read(path) or ""
    if BEGIN in text:
        return False
    write(path, text + ("" if not text or text.endswith("\n") else "\n") + ("\n" if text else "") + POINTER)
    return True


def remove_block(path):
    text = read(path)
    if text is None or BEGIN not in text:
        return
    start, end = text.index(BEGIN), text.index(END) + len(END)
    before, after = text[:start], text[end:].lstrip("\n")
    if before.endswith("\n\n") and not after:
        before = before[:-1]
    write(path, before + after)


def codex_hooks_path():
    """~/.codex/hooks.json, shared by every Claude Code account; None when Codex isn't set up."""
    return home(".codex", "hooks.json") if os.path.isdir(home(".codex")) else None


def load_json(path):
    """The JSON object in path ({} when absent or empty). ValueError when it holds anything else."""
    text = read(path)
    data = json.loads(text) if text and text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("not a hooks file")
    return data


def add_hooks(settings, wanted, extra):
    """Add to settings the hooks it lacks; returns what it added, as [event, command]."""
    hooks, added = settings.setdefault("hooks", {}), []
    for event, matcher, hook, args, timeout in wanted:
        cmd = command(hook, args)
        if any(h.get("command") == cmd for g in hooks.get(event, []) for h in g.get("hooks", [])):
            continue
        group = {"matcher": matcher} if matcher else {}
        group["hooks"] = [dict({"type": "command", "command": cmd, "timeout": timeout}, **extra)]
        hooks.setdefault(event, []).append(group)
        added.append([event, cmd])
    return added


def remove_hooks(settings, ours):
    """Take out of settings the hooks whose command is in ours, and the groups and events left empty."""
    hooks = settings.get("hooks", {})
    for event in list(hooks):
        groups = []
        for g in hooks[event]:
            g["hooks"] = [h for h in g.get("hooks", []) if h.get("command") not in ours]
            if g["hooks"]:
                groups.append(g)
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    if not hooks:
        settings.pop("hooks", None)


def backup(path, label):
    dst = hat_home("backup", "%s.%s" % (label, datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(path, dst)
    return dst


def install():
    data, cdir = load_all(), claude_dir()
    m = manifest(data, cdir)
    bad = conflicts(data, cdir)
    if bad:
        print("hat install: refused, nothing changed: these exist and aren't hat's; move them away first:\n  "
              + "\n  ".join(bad))
        return 1
    settings_path = os.path.join(cdir, "settings.json")
    codex_path, path = codex_hooks_path(), settings_path
    try:
        settings = load_json(path)
        path = codex_path
        codex = load_json(path) if path else {}
    except ValueError as err:
        print("hat install: refused, nothing changed: %s can't be read (%s); fix it first." % (path, err))
        return 1
    added = add_hooks(settings, HOOKS, {"shell": "bash"})
    if added:
        if os.path.exists(settings_path) and not m.get("backup"):
            m["backup"] = backup(settings_path, os.path.basename(cdir).lstrip(".") + "-settings.json")
        write(settings_path, json.dumps(settings, indent=2) + "\n")
        m["hooks"] += added
    codex_added = add_hooks(codex, CODEX_HOOKS, {}) if codex_path else []
    if codex_added:
        if os.path.exists(codex_path):
            backup(codex_path, "codex-hooks.json")
        write(codex_path, json.dumps(codex, indent=2) + "\n")
    for path in [os.path.join(cdir, "CLAUDE.md")] + ([home(".codex", "AGENTS.md")] if os.path.isdir(home(".codex")) else []):
        if add_block(path) and path not in m["blocks"]:
            m["blocks"].append(path)
    wanted = {path for _, path, _ in targets(cdir)}
    for path in [p for p in m["links"] if p not in wanted]:  # linked by an older install
        if is_link(path):
            unlink(path)
        m["links"].remove(path)
    for kind, path, src in targets(cdir):
        if kind == "agent":
            if read(path) != read(src):
                write(path, read(src))
            if path not in m["agents"]:
                m["agents"].append(path)
        else:
            if not os.path.lexists(path):
                link(src, path)
            if path not in m["links"]:
                m["links"].append(path)
    save_all(data)
    print("hat installed for every project in %s (%d hooks added, %d agents, %d skills linked)."
          % (cdir, len(added), len(agents()), len(skills())))
    if codex_added:
        print("Codex: the push guard is in %s. Codex skips it until you review and trust it: open /hooks there."
              % codex_path)
    if "autoCompactWindow" not in settings:
        print("Proposed, not set: \"autoCompactWindow\": 150000 in %s/settings.json, and the env "
              % cdir + 
              "CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS=100000, to compact before the context grows costly.")
    print("Register a project: python3 %s/scripts/hat.py project add  (from its root)" % CLONE.replace("\\", "/"))
    return 0


def uninstall():
    data, cdir = load_all(), claude_dir()
    m = data["installs"].pop(cdir, {"agents": [], "links": [], "blocks": [], "hooks": []})
    shared = {p for e in data["installs"].values() for p in e.get("links", []) + e.get("blocks", [])}
    settings_path = os.path.join(cdir, "settings.json")
    text = read(settings_path)
    if text and m["hooks"]:
        settings = json.loads(text)
        remove_hooks(settings, {cmd for _, cmd in m["hooks"]})
        write(settings_path, json.dumps(settings, indent=2) + "\n")
    codex_path = codex_hooks_path()
    if codex_path and os.path.exists(codex_path) and not data["installs"]:  # stays while another account uses hat
        try:
            codex = load_json(codex_path)
            before = json.dumps(codex)
            remove_hooks(codex, {command(h, a) for _, _, h, a, _ in CODEX_HOOKS})
            if not codex:
                os.remove(codex_path)
            elif json.dumps(codex) != before:
                write(codex_path, json.dumps(codex, indent=2) + "\n")
        except ValueError:
            print("hat uninstall: %s can't be read: take hat's push-guard hook out of it by hand." % codex_path)
    for path in m["blocks"]:
        if path not in shared:  # ~/.codex/AGENTS.md stays while another account uses hat
            remove_block(path)
    for path in m["agents"]:
        if os.path.isfile(path):
            os.remove(path)
    for path in m["links"]:
        if path not in shared and is_link(path):
            unlink(path)
    save_all(data)
    print("hat uninstalled from %s: its hooks, pointer, agents and skill links are gone; projects' state stays in %s."
          % (cdir, hat_home()))
    return 0


def missing(cdir=None):
    """What the global install lacks in that config folder (the current one by default); empty when complete."""
    cdir = cdir or claude_dir()
    out, cmds = [], set()
    text = read(os.path.join(cdir, "settings.json"))
    if text:
        cmds = {h.get("command") for gs in json.loads(text).get("hooks", {}).values() for g in gs
                for h in g.get("hooks", [])}
    out += ["hook %s %s" % (e, command(h, a)) for e, _, h, a, _ in HOOKS if command(h, a) not in cmds]
    if codex_hooks_path():
        try:
            have = load_json(codex_hooks_path()).get("hooks", {})
        except ValueError:
            have = {}
        out += ["hook %s in %s" % (e, codex_hooks_path()) for e, _, h, a, _ in CODEX_HOOKS
                if command(h, a) not in {x.get("command") for g in have.get(e, []) for x in g.get("hooks", [])}]
    if BEGIN not in (read(os.path.join(cdir, "CLAUDE.md")) or ""):
        out.append("pointer in %s/CLAUDE.md" % cdir)
    out += [path for _, path, _ in targets(cdir) if not os.path.exists(path)]
    return out


def check():
    missing_ = missing()
    for line in missing_:
        print("missing " + line)
    print("hat global install (%s): " % claude_dir() + ("ok" if not missing_ else "incomplete (bash install.sh --global)"))
    return 1 if missing_ else 0


def main(argv):
    if argv[1:] == ["install"]:
        return install()
    if argv[1:] == ["uninstall"]:
        return uninstall()
    if argv[1:] == ["check"]:
        return check()
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
