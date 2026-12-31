#!/usr/bin/env python3
"""The push guard: in a hat project, a direct `git push` or `gh pr merge` is denied before it runs.
  python3 scripts/push_guard.py < payload    (called by scripts/hat-hook.sh push-guard, on PreToolUse › Bash)
Pushing goes through push-pr.sh, which checks the pre-PR gate; merging is the user's. One rule for every harness: it
reads only the fields Claude Code and Codex both send (tool_input.command) and answers with the denial both accept.
It reads the command, it doesn't sandbox it: a push made inside a script (push-pr.sh among them) isn't seen, so a
protected base branch on the server stays the real limit. PUSH_GUARD="off" in <state>/config turns it off. On
anything it can't read it lets the command through. Standard library only, no network, no model calls.
"""
import json
import os
import re
import sys

HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)([\w.-]+)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2(?=[\s)`;&|]|$)", re.S)
ASSIGNMENT = re.compile(r"\w+\+?=")
# Words that stand before the command they run, and those of their options that take a value.
PREFIXES = {"sudo": ("-u", "-g"), "env": ("-u", "-C"), "command": (), "exec": ("-a",), "time": (), "nohup": (),
            "nice": ("-n",), "builtin": (), "if": (), "then": (), "else": (), "elif": (), "while": (), "until": (),
            "do": (), "!": (), "{": ()}
SHELLS = ("bash", "sh", "zsh", "dash")
GIT_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path", "--super-prefix")
GH_VALUE = ("-R", "--repo")


def commands(text):
    """The simple commands of a shell line, each as its list of words. Quoted text stays one word, except for the
    substitutions in it, which are commands of their own; heredoc bodies and comments are left out."""
    text = HEREDOC.sub(lambda m: m.group(3) + "\n", text.replace("\\\n", ""))
    out, words, word, i = [], [], None, 0

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
            word = None

    def end_command():
        nonlocal words
        end_word()
        if words:
            out.append(words)
            words = []

    while i < len(text):
        c = text[i]
        if c == "\\":
            word = (word or "") + text[i + 1:i + 2]
            i += 1
        elif c == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = (word or "") + text[i + 1:end]
            i = end
        elif c == '"':
            j = i + 1
            while j < len(text) and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            quoted = text[i + 1:j]
            for m in re.finditer(r"\$\(|`", quoted):
                out += commands(quoted[m.end():])
            word = (word or "") + re.sub(r'\\(["\\$`])', r"\1", quoted)
            i = j
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end - 1
        elif c in ";&|()`\n":
            if c == "&" and (text[i - 1:i] == ">" or text[i + 1:i + 2] == ">"):  # 2>&1 and &> are redirections
                word = (word or "") + c
            else:
                end_command()
        elif c.isspace():
            end_word()
        else:
            word = (word or "") + c
        i += 1
    end_command()
    return out


def skip_options(words, with_value):
    """words from the first one that isn't an option (or an option's value)."""
    i = 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in with_value else 1
    return words[i:]


def blocked(text, depth=0):
    """The guarded command a shell line runs directly ("git push" or "gh pr merge"), or None."""
    for words in commands(text):
        while words:
            if ASSIGNMENT.match(words[0]):
                words = words[1:]
            elif words[0] in PREFIXES:
                words = skip_options(words[1:], PREFIXES[words[0]])
            else:
                break
        if not words:
            continue
        name, args = re.split(r"[/\\]", words[0])[-1], words[1:]
        name = name[:-4] if name.endswith(".exe") else name
        inner = None
        if name == "eval":
            inner = " ".join(args)
        elif name in SHELLS:
            at = next((i for i, a in enumerate(args) if re.match(r"-[a-z]*c$", a)), None)
            inner = args[at + 1] if at is not None and at + 1 < len(args) else None
        if inner and depth < 5:
            found = blocked(inner, depth + 1)
            if found:
                return found
        if name == "git":
            args = skip_options(args, GIT_VALUE)
            if args[:1] == ["push"] and not {"--dry-run", "-n", "--help", "-h"} & set(args):
                return "git push"
        elif name == "gh" and not {"--help", "-h"} & set(args):
            args = skip_options(args, GH_VALUE)
            if args[:1] == ["pr"] and skip_options(args[1:], GH_VALUE)[:1] == ["merge"]:
                return "gh pr merge"
    return None


def reason(found, hat):
    if found == "gh pr merge":
        return "hat: `gh pr merge` is refused in this project: merging is the user's. Leave the PR ready and tell them."
    return ("hat: a direct `git push` is refused in this project. Publish with `bash %s/templates/orchestrator/scripts/"
            "push-pr.sh <repo> <branch> <base> <title> <body-file>`, once the branch has passed the pre-PR gate and "
            "the user has agreed to push it. If the user wants this exact push, ask them to run it themselves." % hat)


def main():
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import hat
    try:
        command = json.loads(sys.stdin.read())["tool_input"]["command"]
    except (ValueError, KeyError, TypeError):
        return 0
    if not isinstance(command, str) or hat.config(os.environ.get("HAT_PROJECT", "")).get("PUSH_GUARD") == "off":
        return 0
    found = blocked(command)
    if found:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason(found, hat.norm(hat.CLONE))}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
