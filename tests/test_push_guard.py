"""Tests for the push guard (scripts/push_guard.py): in a registered project a direct `git push` or `gh pr merge` is
denied before it runs, with one rule and one answer for every harness (Claude Code and Codex send the same fields).
No command is ever run: the guard only reads the hook's JSON.
  python3 -m unittest tests.test_push_guard
"""
import hermetic  # noqa: F401  (first: never the real hat home)
import json
import os
import sys
import unittest

from test_hat_hook import REPO, Base

sys.path.insert(0, os.path.join(REPO, "scripts"))

DENIED = [
    "git push", "git push -u origin feat/x", "git -C api push", "git -c user.name=x push --force",
    "git --git-dir api/.git push", "git --no-pager push", "/usr/bin/git push", "cd api && git push", "git status; git push",
    "git commit -m x\ngit push", "git push 2>&1 | tail -3", "GIT_SSH_COMMAND='ssh -i k' git push",
    "env A=b git push", "command git push", "sudo -u me git push", "time git push", "(cd api && git push)",
    "if true; then git push; fi", "out=$(git push 2>&1)", 'echo "$(git push)"', "echo `git push`",
    "bash -c 'git push'", 'bash -lc "cd api && git push"', "eval 'git push'", "git \\\n  push", "'git' \"push\"",
    "cat > f <<'EOF' && git push\nbody\nEOF", "cat > f <<EOF\nbody\nEOF\ngit push", "sleep 1 & git push",
    "gh pr merge 12 --squash", "gh -R o/r pr merge 12", "gh pr -R o/r merge 12", "gh pr merge --auto",
]
ALLOWED = [
    "git status", "git stash push -m wip", "git log --grep push", "git commit -m 'git push later'",
    'git commit -m "fix: stop; git push is guarded"', "echo git push", "grep -rn 'git push' docs", "# git push",
    "ls # then git push", "git config push.default simple", "git checkout push", "git push --dry-run", "git push -n",
    "git push --help", "gh pr merge --help", "gh pr view 12", "gh pr create --title 'gh pr merge'", "git merge origin/main",
    "bash /hat/templates/orchestrator/scripts/push-pr.sh api feat/x main 'feat: push' body.md",
    "cat > notes.md <<'EOF'\ngit push\ngh pr merge 1\nEOF",
    "git commit -m \"$(cat <<'EOF'\ndocs: guard\n\ngit push is refused\nEOF\n)\"",
    "echo 'unbalanced", "",
]


class Rule(unittest.TestCase):
    def test_direct_pushes_and_merges_are_found(self):
        import push_guard
        for cmd in DENIED:
            with self.subTest(cmd):
                self.assertIsNotNone(push_guard.blocked(cmd))

    def test_everything_else_passes(self):
        import push_guard
        for cmd in ALLOWED:
            with self.subTest(cmd):
                self.assertIsNone(push_guard.blocked(cmd))


class Hook(Base):
    def payload(self, command, cwd=None, **more):
        return dict({"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": cwd or self.root,
                     "tool_name": "Bash", "tool_input": {"command": command}}, **more)

    def assert_denied(self, p, *words):
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "deny"))
        for word in words:
            self.assertIn(word, out["permissionDecisionReason"])

    def assert_silent(self, p):
        self.assertEqual((p.returncode, p.stdout), (0, ""), p.stderr)

    def test_in_a_project_a_push_is_denied_and_the_reason_names_the_way(self):
        self.add()
        self.assert_denied(self.hook("push-guard", self.payload("git push")), "push-pr.sh", "git push")
        self.assert_denied(self.hook("push-guard", self.payload("gh pr merge 1")), "gh pr merge", "user")

    def test_the_fields_only_one_harness_sends_change_nothing(self):
        self.add()
        codex = self.payload("git push", turn_id="t1", model="any", tool_use_id="c1", permission_mode="default")
        claude = self.payload("git push", prompt_id="p1", effort={"level": "medium"}, agent_type="hat-dev")
        a, b = self.hook("push-guard", codex), self.hook("push-guard", claude)
        self.assert_denied(a, "push-pr.sh")
        self.assertEqual(a.stdout, b.stdout)

    def test_other_commands_pass_in_silence(self):
        self.add()
        self.assert_silent(self.hook("push-guard", self.payload("git status")))
        self.assert_silent(self.hook("push-guard", self.payload("git stash push")))

    def test_outside_a_project_nothing_is_denied(self):
        self.add()
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        self.assert_silent(self.hook("push-guard", self.payload("git push", cwd=elsewhere)))

    def test_a_project_can_turn_it_off(self):
        self.add()
        with open(os.path.join(self.state, "config"), "w") as f:
            f.write('REPOS="."\nPUSH_GUARD="off"\n')
        self.assert_silent(self.hook("push-guard", self.payload("git push")))

    def test_an_unexpected_payload_is_let_through(self):
        self.add()
        for bad in ({"tool_input": None}, {"tool_input": {"command": ["git", "push"]}}, {"tool_input": "git push"}):
            self.assert_silent(self.hook("push-guard", dict(self.payload("x"), **bad)))


if __name__ == "__main__":
    unittest.main()
