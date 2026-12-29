"""Tests for `bash install.sh --build` and the build step of `--global`, in a copy of the clone and with a script in
place of cargo: none needs Rust, and nothing is built in this checkout. (The real build is the CI's first step.)
  python3 -m unittest tests.test_build
"""
import hermetic  # noqa: F401  (first: never the real hat home)
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import launcher
from test_hat_sh import SOURCES, Clone, write

# Puts the binary where cargo would: --target, or else CARGO_BUILD_TARGET, adds a folder.
BUILDS = '''triple="${CARGO_BUILD_TARGET:-}"; [ "${4:-}" != --target ] || triple=$5
out="target/${triple:+$triple/}release"; mkdir -p "$out"
printf "#!/usr/bin/env bash\\necho %s\\n" > "$out/hat"; chmod +x "$out/hat"
'''


def hide_cargo(path, shadows):
    """`path` without cargo. A folder that holds it may hold everything else too (/usr/bin with a distribution's
    cargo), so it is replaced by one of links to the rest. On Windows, which needs rights to link, it is dropped."""
    out = []
    for i, folder in enumerate(path.split(os.pathsep)):
        if shutil.which("cargo", path=folder):
            if os.name == "nt":
                continue
            shadow = os.path.join(shadows, str(i))
            os.makedirs(shadow)
            for name in os.listdir(folder):
                if name != "cargo":
                    os.symlink(os.path.join(os.path.abspath(folder), name), os.path.join(shadow, name))
            folder = shadow
        out.append(folder)
    return os.pathsep.join(out)


class Build(Clone):
    def setUp(self):
        super().setUp()
        self.user = os.path.join(self.tmp, "user")
        os.makedirs(self.user)
        self.path = os.path.join(self.tmp, "path")
        os.makedirs(self.path)
        without = hide_cargo(os.environ["PATH"], os.path.join(self.tmp, "shadows"))
        self.env.update(HOME=self.user, USERPROFILE=self.user, PATH=self.path + os.pathsep + without)
        for k in ("CARGO_HOME", "CLAUDE_CONFIG_DIR", "CARGO_TARGET_DIR", "CARGO_BUILD_TARGET"):
            self.env.pop(k, None)
        for name in SOURCES:
            self.age(name, -100)

    def cargo(self, body, folder=None):
        calls = os.path.join(self.tmp, "calls").replace("\\", "/")
        write(os.path.join(folder or self.path, "cargo"), '#!/usr/bin/env bash\n'
              '[ "$*" != -vV ] || { echo "host: here"; exit; }\necho "$*" >> "%s"\n%s' % (calls, body))

    def calls(self):
        path = os.path.join(self.tmp, "calls")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def install(self, *args):
        p = subprocess.run([launcher.BASH, os.path.join(self.clone, "install.sh")] + list(args), capture_output=True,
                           encoding="utf-8", errors="replace",  # Windows' own commands use the console's code page
                           cwd=self.tmp, env=self.env, timeout=60)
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
        self.assertEqual(self.calls(), ["build --release --locked --target here"])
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

    def test_a_target_set_for_every_build_is_ignored(self):
        self.cargo(BUILDS % "one")
        self.install("--build")
        self.cargo(BUILDS % "two")
        self.env["CARGO_BUILD_TARGET"] = "elsewhere"
        code, out = self.install("--build")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.hat("resolve")[1], "two\n")

    def test_an_earlier_output_is_never_taken_as_new(self):
        self.cargo(BUILDS % "one")
        self.install("--build")
        self.cargo("exit 0\n")  # says it built, and left nothing where it should
        code, out = self.install("--build")
        self.assertEqual(code, 1, out)
        self.assertIn("no binary", out)
        self.assertEqual(self.hat("resolve")[1], "one\n")  # still the previous one, with its own stamp

    def assertNoRustAdvice(self, out):
        self.assertIn("bin can't be written", out)
        self.assertIn("install.sh --build", out)
        self.assertNotIn("rustup", out)

    def test_a_bin_folder_that_cannot_be_made(self):
        self.cargo(BUILDS % "one")
        write(os.path.join(self.clone, "bin"), "a file", 0o644)
        code, out = self.install("--build")
        self.assertEqual(code, 1, out)
        self.assertNoRustAdvice(out)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.install("--global")[0], 0)
        self.assertWired()

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "permissions don't apply")
    def test_a_read_only_bin_folder(self):
        self.cargo(BUILDS % "one")
        os.makedirs(os.path.join(self.clone, "bin"), 0o555)
        code, out = self.install("--build")
        self.assertEqual(code, 1, out)
        self.assertNoRustAdvice(out)

    @unittest.skipIf(os.name == "nt", "Git Bash puts its own cp and mv first")
    def test_a_built_binary_that_cannot_be_put_in_place(self):
        for tool in ("cp", "mv"):
            self.cargo(BUILDS % "one")
            self.install("--build")
            self.cargo(BUILDS % "two")
            write(os.path.join(self.path, tool), "#!/usr/bin/env bash\necho 'Device or resource busy' >&2; exit 1\n")
            code, out = self.install("--build")
            os.remove(os.path.join(self.path, tool))
            self.assertEqual(code, 1, out)
            self.assertIn("in use", out)
            self.assertNoRustAdvice(out)
            self.assertEqual(self.bin(), ["hat", "stamp"])
            self.assertEqual(self.hat("resolve")[1], "one\n")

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

    def test_check_notes_what_the_binary_needs_without_failing(self):
        write(os.path.join(self.clone, "SKILL.md"), "x\n", 0o644)
        write(os.path.join(self.path, "gh"), "#!/usr/bin/env bash\n")
        self.addCleanup(self.install, "--uninstall", "--tools", "claude")  # a junction on Windows
        code, linked = self.install("--tools", "claude")
        self.assertEqual(code, 0, linked)
        link = os.path.join(self.user, ".claude", "skills", "orchestrator-setup")
        self.assertTrue(os.path.exists(link) and os.path.samefile(link, self.clone), linked)

        def notes():
            code, out = self.install("--check", "--tools", "claude")
            missing = [line for line in out.splitlines() if line.startswith("missing")]
            self.assertEqual((code, missing), (0, []), out)
            return [line for line in out.splitlines() if line.startswith("note") and "jq" not in line]

        cargo, binary = notes()
        self.assertIn("cargo", cargo)
        self.assertIn("Python", binary)
        self.assertIn("install.sh --build", binary)
        self.cargo(BUILDS % "one")
        self.assertEqual(notes(), [binary])
        self.install("--build")
        self.assertEqual(notes(), [])
        self.age("Cargo.lock", 100)
        self.assertEqual(notes(), [binary])
        self.assertEqual(len(self.calls()), 1)  # --check never builds

    def link(self):
        """Where the setup skill goes, in a home with a space, like the clone; and a stub gh for --check."""
        self.user = os.path.join(self.tmp, "my user")
        os.makedirs(self.user)
        self.env.update(HOME=self.user, USERPROFILE=self.user)
        write(os.path.join(self.clone, "SKILL.md"), "x\n", 0o644)
        write(os.path.join(self.path, "gh"), "#!/usr/bin/env bash\n")
        return os.path.join(self.user, ".claude", "skills", "orchestrator-setup")

    def files(self, root):
        out = {}
        for folder, _, names in os.walk(root):
            for name in names:
                with open(os.path.join(folder, name), "rb") as f:
                    out[os.path.relpath(os.path.join(folder, name), root)] = f.read()
        return out

    def test_the_setup_skill_is_linked_replaced_and_unlinked(self):
        link, before = self.link(), self.files(self.clone)
        self.addCleanup(self.install, "--uninstall", "--tools", "claude")  # a junction on Windows
        for _ in range(2):  # the second one replaces its own link
            code, out = self.install("--tools", "claude")
            self.assertEqual(code, 0, out)
            self.assertTrue(os.path.exists(link) and os.path.samefile(link, self.clone), out)
            code, out = self.install("--check", "--tools", "claude")
            self.assertEqual(code, 0, out)
            self.assertIn("ok      claude", out)
            self.assertEqual(self.files(self.clone), before)
        code, out = self.install("--uninstall", "--tools", "claude")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.lexists(link), out)
        self.assertEqual(self.files(self.clone), before)
        code, out = self.install("--check", "--tools", "claude")
        self.assertEqual(code, 1, out)
        self.assertIn("missing claude", out)

    def test_a_real_folder_in_the_links_place_is_refused_and_kept(self):
        link = self.link()
        write(os.path.join(link, "SKILL.md"), "mine\n", 0o644)
        for args in ([], ["--uninstall"]):
            code, out = self.install("--tools", "claude", *args)
            self.assertEqual(code, 1, out)
            self.assertIn("not a link", out)
            self.assertEqual(self.files(link), {"SKILL.md": b"mine\n"})
        code, out = self.install("--check", "--tools", "claude")
        self.assertEqual(code, 1, out)
        self.assertIn("missing claude", out)

    def test_check_and_uninstall_never_build(self):
        self.cargo(BUILDS % "one")
        self.install("--global", "--check")
        self.install("--global", "--uninstall")
        self.assertEqual(self.calls(), [])


@unittest.skipIf(os.name == "nt", "links need rights there")
class HideCargo(unittest.TestCase):
    def test_only_cargo_goes(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for name in ("cargo", "mkdir"):
            write(os.path.join(tmp, "bin", name), "#!/bin/sh\n")
        path = hide_cargo(os.path.join(tmp, "bin"), os.path.join(tmp, "shadows"))
        self.assertIsNone(shutil.which("cargo", path=path))
        self.assertIsNotNone(shutil.which("mkdir", path=path))


if __name__ == "__main__":
    unittest.main()
