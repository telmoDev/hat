"""Tests for the launcher (scripts/hat.sh): which implementation runs, and that a missing, stale or broken binary
never breaks a command. Each test runs a copy of the clone whose binary is a small script, so none needs Rust.
  python3 -m unittest tests.test_hat_sh
"""
import hermetic  # noqa: F401  (first: never the real hat home)
import os
import shutil
import subprocess
import tempfile
import time
import unittest

import launcher

WINDOWS = os.name == "nt"
SOURCES = ("Cargo.toml", "Cargo.lock", os.path.join("src", "main.rs"))


def write(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode("utf-8"))
    os.chmod(path, mode)


class Clone(unittest.TestCase):
    """A clone with the scripts of this one and fixed Rust sources, in a folder with a space."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clone = os.path.join(self.tmp, "my clone")
        for name in ("scripts", "templates", "guide"):
            shutil.copytree(os.path.join(launcher.REPO, name), os.path.join(self.clone, name),
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("install.sh", "VERSION"):
            shutil.copy(os.path.join(launcher.REPO, name), self.clone)
        for name in SOURCES:
            write(os.path.join(self.clone, name), "x\n", 0o644)
        self.home = os.path.join(self.tmp, "home")
        self.root = os.path.join(self.tmp, "shop")
        os.makedirs(self.root)
        write(os.path.join(self.home, "projects.toml"),
              '[project.shop]\nroot = "%s"\n' % self.root.replace("\\", "/"), 0o644)
        self.env = dict(os.environ, HAT_HOME=self.home)
        self.env.pop("HAT_IMPL", None)
        self.python = "shop\t%s\n" % self.root.replace("\\", "/")  # what the Python implementation prints

    def age(self, name, seconds):
        """Dates a file of the clone: bash on macOS compares whole seconds."""
        t = time.time() + seconds
        os.utime(os.path.join(self.clone, name), (t, t))

    def binary(self, body, stamp=True):
        """bin/hat as a script, built after every source."""
        write(os.path.join(self.clone, "bin", "hat"), body if isinstance(body, bytes) else "#!/usr/bin/env bash\n" + body)
        for name in SOURCES:
            self.age(name, -100)
        if stamp:
            write(os.path.join(self.clone, "bin", "stamp"), "", 0o644)

    def hat(self, *args, stdin="", **env):
        p = subprocess.run([launcher.BASH, os.path.join(self.clone, "scripts", "hat.sh")] + list(args), input=stdin,
                           capture_output=True, encoding="utf-8", cwd=self.tmp, env=dict(self.env, **env), timeout=60)
        return p.returncode, p.stdout, p.stderr

    def assertPython(self, **env):
        code, out, err = self.hat("resolve", self.root, **env)
        self.assertEqual((code, out), (0, self.python), err)


class Fallback(Clone):
    def test_a_fresh_binary_runs(self):
        self.binary('printf "rust:%s" "$*"; cat\n')
        self.assertEqual(self.hat("resolve", "a b", stdin="in"), (0, "rust:resolve a bin", ""))

    def test_no_binary(self):
        self.assertPython()
        self.assertFalse(os.path.exists(os.path.join(self.clone, "bin")))
        self.assertEqual(self.hat("resolve", self.tmp)[:2], (1, ""))

    def test_a_binary_older_than_a_source_is_stale(self):
        for name in SOURCES + (os.path.join("src", "new.rs"),):
            self.binary("echo rust\n")
            write(os.path.join(self.clone, name), "changed\n", 0o644)
            self.age(name, 100)
            self.assertPython()
            os.remove(os.path.join(self.clone, "src", "new.rs")) if name.endswith("new.rs") else self.age(name, -100)
        self.assertEqual(self.hat("resolve")[1], "rust\n")

    def test_a_binary_without_its_stamp_is_stale(self):
        self.binary("echo rust\n", stamp=False)
        self.assertPython()

    @unittest.skipIf(WINDOWS, "no execute bit")
    def test_a_binary_that_is_not_executable(self):
        self.binary("echo rust\n")
        os.chmod(os.path.join(self.clone, "bin", "hat"), 0o644)
        self.assertPython()

    def test_an_empty_binary(self):
        self.binary(b"")
        self.assertPython()

    def test_a_corrupt_binary(self):
        for body in (b"\x7fELF\x00garbage\x00", b"\xcf\xfa\xed\xfe\x00\x00", b"MZ\x00\x00\x00"):
            self.binary(body)
            self.assertPython()

    def test_a_command_not_ported_reads_the_same_stdin_in_python(self):
        self.binary("exit 97\n")
        self.assertPython()
        code, out, err = self.hat("resolve-payload", stdin='{"cwd": "%s"}' % self.root.replace("\\", "/"))
        self.assertEqual((code, out.split("\t")[0]), (0, "shop"), err)

    def test_a_binary_that_the_loader_rejects(self):
        # What a Linux binary built against a newer glibc does: it exits 1 before reading stdin.
        self.binary("echo 'version GLIBC_9.9 not found' >&2; exit 1\n")
        self.assertPython()
        code, out, err = self.hat("resolve-payload", stdin='{"cwd": "%s"}' % self.root.replace("\\", "/"))
        self.assertEqual((code, out.split("\t")[0]), (0, "shop"), err)

    def test_the_binarys_own_no_is_96_and_reads_as_1(self):
        self.binary("echo why >&2; exit 96\n")
        self.assertEqual(self.hat("resolve", self.root), (1, "", "why\n"))
        self.assertEqual(self.hat("resolve", self.root, HAT_IMPL="rust"), (1, "", "why\n"))

    def test_any_other_failure_is_the_answer(self):
        for code in (2, 3, 101, 134):
            self.binary("echo partial; echo why >&2; exit %d\n" % code)
            self.assertEqual(self.hat("resolve", self.root), (code, "partial\n", "why\n"))

    def test_no_python_either(self):
        tool = shutil.which("dirname")
        path = os.path.dirname(tool)  # Git Bash's own folder, which has no Python
        if not WINDOWS:
            path = os.path.join(self.tmp, "path")
            os.makedirs(path)
            os.symlink(tool, os.path.join(path, "dirname"))
        p = subprocess.run([shutil.which("bash"), os.path.join(self.clone, "scripts", "hat.sh"), "resolve", self.root],
                           capture_output=True, encoding="utf-8", env=dict(self.env, PATH=path), timeout=30)
        self.assertEqual((p.returncode, p.stdout), (3, ""))
        self.assertIn("Python 3 not found", p.stderr)

    def test_the_binary_gets_the_clone_path(self):
        self.binary('printf "%s" "$HAT_CLONE"\n')
        self.assertEqual(self.hat("resolve")[1], self.clone.replace("\\", "/"))


class Impl(Clone):
    def test_python_never_runs_the_binary(self):
        self.binary("echo rust\n")
        self.assertPython(HAT_IMPL="python")

    def test_rust_runs_the_binary(self):
        self.binary("echo rust; exit 2\n")
        self.assertEqual(self.hat("resolve", HAT_IMPL="rust"), (2, "rust\n", ""))

    def refused(self, why):
        code, out, err = self.hat("resolve", self.root, HAT_IMPL="rust")
        self.assertEqual((code, out), (3, ""), err)
        self.assertIn(why, err)

    def test_rust_never_falls_back(self):
        self.refused("install.sh --build")
        self.binary("echo rust\n")
        self.age("Cargo.lock", 100)
        self.refused("install.sh --build")
        self.binary(b"\x7fELF\x00garbage\x00")
        self.refused("install.sh --build")
        self.binary("exit 1\n")
        self.refused("install.sh --build")
        self.binary("exit 97\n")
        self.refused("resolve is not ported")

    def test_another_value_is_an_error(self):
        code, out, err = self.hat("resolve", self.root, HAT_IMPL="ruby")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("HAT_IMPL", err)


class Commands(Clone):
    """One entry for every hat command: each reaches its Python file with its own arguments."""

    def test_the_registry_commands(self):
        self.assertEqual(self.hat("project", "list")[:2], (0, self.python))
        code, out, err = self.hat()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("hat.py", err)

    def test_the_other_scripts(self):
        self.env.update(HOME=self.home, USERPROFILE=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.home, ".claude"))
        self.assertEqual(self.hat("check")[0], 1)  # hat_install.py: not installed in this home
        for command, script in (("telemetry", "telemetry.py"), ("session-handoff", "session_handoff.py"),
                                ("memory-check", "memory-check.py")):
            path = os.path.join(self.clone, "templates", "orchestrator", "scripts", script)
            write(path, "import sys\nprint(sys.argv[1:], sys.stdin.read())\nsys.exit(5)\n")
            self.assertEqual(self.hat(command, "a b", "--x", stdin="in")[:2], (5, "['a b', '--x'] in\n"), command)


if __name__ == "__main__":
    unittest.main()
