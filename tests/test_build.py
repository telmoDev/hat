"""Tests for `bash install.sh --build` and the build step of `--global`, in a copy of the clone and with a script in
place of cargo: none needs Rust, and nothing is built in this checkout. (The real build is the CI's first step.)
  python3 -m unittest tests.test_build
"""
import hermetic  # noqa: F401  (first: never the real hat home)
import json
import os
import shutil
import subprocess
import unittest

import launcher
from test_hat_sh import SOURCES, Clone, write

BUILDS = 'mkdir -p target/release; printf "#!/usr/bin/env bash\\necho %s\\n" > target/release/hat; chmod +x target/release/hat\n'


class Build(Clone):
    def setUp(self):
        super().setUp()
        self.user = os.path.join(self.tmp, "user")
        os.makedirs(self.user)
        self.path = os.path.join(self.tmp, "path")
        os.makedirs(self.path)
        without = [d for d in os.environ["PATH"].split(os.pathsep) if not shutil.which("cargo", path=d)]
        self.env.update(HOME=self.user, USERPROFILE=self.user, PATH=os.pathsep.join([self.path] + without))
        for k in ("CARGO_HOME", "CLAUDE_CONFIG_DIR", "CARGO_TARGET_DIR"):
            self.env.pop(k, None)
        for name in SOURCES:
            self.age(name, -100)

    def cargo(self, body, folder=None):
        write(os.path.join(folder or self.path, "cargo"), '#!/usr/bin/env bash\necho "$*" >> "%s"\n%s'
              % (os.path.join(self.tmp, "calls").replace("\\", "/"), body))

    def calls(self):
        path = os.path.join(self.tmp, "calls")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def install(self, *args):
        p = subprocess.run([launcher.BASH, os.path.join(self.clone, "install.sh")] + list(args), capture_output=True,
                           encoding="utf-8", cwd=self.tmp, env=self.env, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def bin(self):
        path = os.path.join(self.clone, "bin")
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def assertWired(self):
        with open(os.path.join(self.user, ".claude", "settings.json"), encoding="utf-8") as f:
            self.assertIn("hat-hook.sh", json.dumps(json.load(f)["hooks"]))

    def assertExplained(self, out):
        self.assertIn("rustup", out)
        self.assertIn("install.sh --build", out)

    def test_build_makes_the_binary_the_launcher_runs(self):
        self.cargo(BUILDS % "one")
        code, out = self.install("--build")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls(), ["build --release --locked"])
        self.assertEqual(self.bin(), ["hat", "stamp"])
        self.assertEqual(self.hat("resolve")[1], "one\n")
        self.assertFalse(os.path.exists(os.path.join(self.user, ".claude")))

    def test_a_second_build_replaces_it(self):
        self.cargo(BUILDS % "one")
        self.install("--build")
        self.age("Cargo.lock", 100)
        self.assertPython()
        self.age("Cargo.lock", -100)
        self.cargo(BUILDS % "two")
        self.assertEqual(self.install("--build")[0], 0)
        self.assertEqual(self.hat("resolve")[1], "two\n")
        self.assertEqual(self.bin(), ["hat", "stamp"])

    def test_a_source_changed_during_the_build_leaves_it_stale(self):
        self.cargo(BUILDS % "old" + "sleep 1.1; touch src/main.rs\n")
        self.assertEqual(self.install("--build")[0], 0)
        self.assertPython()

    def test_a_failed_build_keeps_the_previous_binary(self):
        self.cargo(BUILDS % "one")
        self.install("--build")
        self.cargo("echo 'error: linker not found' >&2; exit 101\n")
        code, out = self.install("--build")
        self.assertEqual(code, 1, out)
        self.assertIn("linker not found", out)
        self.assertExplained(out)
        self.assertEqual(self.bin(), ["hat", "stamp"])
        self.assertEqual(self.hat("resolve")[1], "one\n")

    def test_a_failed_first_build_leaves_nothing(self):
        self.cargo("exit 101\n")
        self.assertEqual(self.install("--build")[0], 1)
        self.assertEqual(self.bin(), [])
        self.assertPython()

    def test_no_cargo(self):
        code, out = self.install("--build")
        self.assertEqual(code, 1, out)
        self.assertIn("cargo not found", out)
        self.assertExplained(out)

    def test_cargo_is_found_where_rustup_puts_it(self):
        self.cargo(BUILDS % "one", os.path.join(self.user, ".cargo", "bin"))
        self.assertEqual(self.install("--build")[0], 0)
        self.assertEqual(self.hat("resolve")[1], "one\n")

    def test_global_builds_and_wires(self):
        self.cargo(BUILDS % "one")
        code, out = self.install("--global")
        self.assertEqual(code, 0, out)
        self.assertWired()
        self.assertEqual(self.hat("resolve")[1], "one\n")

    def test_global_wires_without_rust_or_with_a_failed_build(self):
        code, out = self.install("--global")
        self.assertEqual(code, 0, out)
        self.assertExplained(out)
        self.assertWired()
        shutil.rmtree(os.path.join(self.user, ".claude"))
        self.cargo("exit 101\n")
        code, out = self.install("--global")
        self.assertEqual(code, 0, out)
        self.assertExplained(out)
        self.assertWired()
        self.assertPython()

    def test_check_and_uninstall_never_build(self):
        self.cargo(BUILDS % "one")
        self.install("--global", "--check")
        self.install("--global", "--uninstall")
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
