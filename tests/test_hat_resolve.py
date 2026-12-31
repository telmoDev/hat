"""The contract of `hat resolve` and `hat resolve-payload`: output, exit codes and the registry they read, checked
through the commands, so the same tests hold for every implementation.
  HAT_IMPL=python|rust python3 -m unittest tests.test_hat_resolve   (tests/launcher.py; unset: rust when it is built)
"""
import hermetic  # noqa: F401  (first: never the real hat home)
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import launcher

WINDOWS = os.name == "nt"


def slashes(path):
    return path.replace("\\", "/")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.root = self.folder("ws")

    def folder(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def registry(self, text):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "projects.toml"), "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    def register(self, *roots):
        """One table per root, with the ids p0, p1…"""
        self.registry("".join('[project.p%d]\nroot = "%s"\n\n' % (i, slashes(r)) for i, r in enumerate(roots)))

    def hat(self, *args, stdin=b"", cwd=None, **env):
        """(exit code, stdout bytes). Python on Windows ends its lines with CRLF; the contract is LF."""
        p = subprocess.run(launcher.command(*args), input=stdin, capture_output=True, cwd=cwd or self.tmp,
                           env=dict(os.environ, **dict({"HAT_HOME": self.home}, **env)), timeout=30)
        return p.returncode, p.stdout.replace(b"\r\n", b"\n")

    def payload(self, payload, **kw):
        return self.hat("resolve-payload", stdin=payload if isinstance(payload, bytes)
                        else json.dumps(payload).encode("ascii"), **kw)

    def found(self, pid, root):
        return 0, ("%s\t%s\n" % (pid, slashes(root))).encode("utf-8")

    def found_state(self, pid, root):
        return 0, ("%s\t%s\t%s/projects/%s\n" % (pid, slashes(root), slashes(self.home), pid)).encode("utf-8")

    def symlink(self, target, link):
        try:
            os.symlink(target, link, target_is_directory=True)
        except OSError as err:
            self.skipTest("no symlinks here: %s" % err)


NOTHING = (1, b"")


class Resolve(Base):
    def test_the_current_folder_is_the_default(self):
        self.register(self.root)
        self.assertEqual(self.hat("resolve", cwd=self.folder("ws", "api")), self.found("p0", self.root))
        self.assertEqual(self.hat("resolve", "", cwd=self.root), self.found("p0", self.root))
        self.assertEqual(self.hat("resolve", cwd=self.tmp), NOTHING)

    def test_relative_dotted_and_missing_folders(self):
        self.register(self.root)
        for folder in ("ws", "ws/", "./ws/../ws//gone/deeper", "gone/../ws"):
            self.assertEqual(self.hat("resolve", folder), self.found("p0", self.root), folder)
        self.assertEqual(self.hat("resolve", "ws/.."), NOTHING)

    def test_unicode_and_spaces(self):
        root = self.folder("café ñandú 日本 🎩")
        self.register(root)
        self.assertEqual(self.hat("resolve", os.path.join(root, "a b")), self.found("p0", root))

    def test_the_deepest_root_wins(self):
        inner = self.folder("ws", "api")
        for roots, pid in (((self.root, inner), "p1"), ((inner, self.root), "p0")):
            self.register(*roots)
            self.assertEqual(self.hat("resolve", os.path.join(inner, "src")), self.found(pid, inner))
            self.assertEqual(self.hat("resolve", self.folder("ws", "web"))[1].split(b"\t")[1],
                             slashes(self.root).encode() + b"\n")

    def test_the_first_of_two_tables_with_the_same_root_wins(self):
        self.register(self.root, self.root)
        self.assertEqual(self.hat("resolve", self.root), self.found("p0", self.root))

    def test_the_depth_of_a_root_counts_characters_not_bytes(self):
        # Never written by hat (roots are nested, so the longer is the deeper), but both spell the same folder.
        self.registry('[project.a]\nroot = "%s"\n[project.b]\nroot = "%s/"\n' % ((slashes(self.root),) * 2))
        self.assertEqual(self.hat("resolve", os.path.join(self.root, "x")), self.found("b", self.root + "/"))

    def test_symlinks_are_followed(self):
        self.register(self.root)
        self.folder("ws", "api")
        self.symlink(os.path.join(self.root, "api"), os.path.join(self.tmp, "link"))
        self.assertEqual(self.hat("resolve", os.path.join(self.tmp, "link", "gone")), self.found("p0", self.root))
        self.symlink("link", os.path.join(self.tmp, "relative"))
        self.assertEqual(self.hat("resolve", os.path.join(self.tmp, "relative")), self.found("p0", self.root))
        self.symlink(self.tmp, os.path.join(self.root, "out"))  # a link that leaves the project
        self.assertEqual(self.hat("resolve", os.path.join(self.root, "out")), NOTHING)

    @unittest.skipIf(WINDOWS, "POSIX links")
    def test_broken_and_looping_symlinks(self):
        self.register(self.root)
        for target, name in ((os.path.join(self.root, "gone"), "broken"), ("loop-b", "loop-a"), ("loop-a", "loop-b"),
                             ("self/x", "self")):
            self.symlink(target, os.path.join(self.tmp, name))
        self.assertEqual(self.hat("resolve", "broken/x"), self.found("p0", self.root))
        self.assertEqual(self.hat("resolve", "loop-a/x"), NOTHING)
        self.assertEqual(self.hat("resolve", "self"), NOTHING)
        self.symlink("inner", os.path.join(self.root, "inner"))
        self.assertEqual(self.hat("resolve", "ws/inner/x"), self.found("p0", self.root))

    @unittest.skipIf(WINDOWS, "a backslash is a separator there")
    def test_a_backslash_reads_as_a_slash(self):
        self.register(self.root)
        self.assertEqual(self.hat("resolve", self.tmp + "\\ws\\x"), self.found("p0", self.root))

    @unittest.skipIf(WINDOWS, "POSIX root")
    def test_the_filesystem_root(self):
        self.registry('[project.all]\nroot = "/"\n')
        self.assertEqual(self.hat("resolve", "/"), (0, b"all\t/\n"))
        self.assertEqual(self.hat("resolve", "//"), (0, b"all\t/\n"))
        self.assertEqual(self.hat("resolve", self.root), (0, b"all\t/\n"))

    @unittest.skipUnless(WINDOWS, "case-insensitive paths")
    def test_windows_ignores_the_case(self):
        self.registry('[project.up]\nroot = "%s"\n' % slashes(self.root).upper())
        self.assertEqual(self.hat("resolve", self.root.lower()), self.found("up", self.root.upper()))

    def test_the_default_home_is_in_the_users_folder(self):
        self.home = self.folder("user", ".hat")
        self.register(self.root)
        user = os.path.join(self.tmp, "user")
        p = self.hat("resolve", self.root, HAT_HOME="", HOME=user, USERPROFILE=user)
        self.assertEqual(p, self.found("p0", self.root))


class Registry(Base):
    def one(self, text, **kw):
        self.registry(text.replace("@", slashes(self.root)) if isinstance(text, str) else text)
        return self.hat("resolve", self.root, **kw)

    def test_missing_empty_or_unreadable(self):
        self.assertEqual(self.hat("resolve", self.root), NOTHING)
        self.assertFalse(os.path.exists(self.home))
        self.assertEqual(self.one(""), NOTHING)
        self.assertEqual(self.one(b'[project.a]\nroot = "' + slashes(self.root).encode() + b'"\n# \xff\n'), NOTHING)
        os.remove(os.path.join(self.home, "projects.toml"))
        os.makedirs(os.path.join(self.home, "projects.toml"))
        self.assertEqual(self.hat("resolve", self.root), NOTHING)

    def test_what_the_subset_reads(self):
        hit = self.found("a", self.root)
        for text in ('[project.a]\nroot = "@"', '\ufeff\n  [project.a]  \r\n\troot="@"\t\r\n', '[project.a]\rroot = "@"\r',
                     '[project.a]\nname = "x"\nroot = "gone"\nroot = "@"\n', '[project.a]\n[other]\nroot = "@"\n',
                     '[project.a]\nroot = "@"\n[project.b]\nroot = ""\n[project.c]\nname = "c"\n',
                     '[project.a]\n[project.b]\n[project.a]\nroot = "@"\n', '[project.a]\x0croot = "@"\u2028\n',
                     '\u00a0[project.a]\x1f\n\u3000root = "@"\n', 'root = "gone"\n[project.a]\nroot = "@"\nroot = "x" # no\n'):
            self.assertEqual(self.one(text), hit, repr(text))

    def test_what_the_subset_ignores(self):
        for text in ('root = "@"\n', '[project.a] # note\nroot = "@"\n', "[project.a]\nroot = '@'\n",
                     '[project.a]\nroot = "@" # note\n', '[project.a]\nroot = "@\n', '[project.a]\nRoot = "@"\n',
                     '[project."a"]\nroot = "@"\n', '[project.]\nroot = "@"\n', '[project.a b]\nroot = "@"\n',
                     '[[project.a]]\nroot = "@"\n', '\ufeff[project.a]\nroot = "@"\n', '[project.a]\nroot = "@\\"\n',
                     '[project.a]\nroot = "@""\n', '[project.a]\nroot "@"\n', '[project.\u00e9]\nroot = "@"\n'):
            self.assertEqual(self.one(text), NOTHING, repr(text))

    @unittest.skipIf(WINDOWS, "a backslash is a separator there")
    def test_escapes_are_undone_quotes_first(self):
        # The quote is undone before the backslash, whichever comes first in the text: hat's own reading.
        self.registry('[project.a]\nroot = "%s/a\\"b"\n' % self.root)
        self.assertEqual(self.hat("resolve", self.root + '/a"b/c'), self.found("a", self.root + '/a"b'))
        self.registry('[project.a]\nroot = "%s"\nx = "\\\\"\n[project.b]\nroot = "%s/n\\n"\n' % (self.tmp, self.root))
        self.assertEqual(self.hat("resolve", self.root), self.found("a", self.tmp))


class Payload(Base):
    def test_a_folder_below_the_root(self):
        self.register(self.root)
        self.assertEqual(self.payload({"cwd": os.path.join(self.root, "api"), "session_id": "s"}),
                         self.found_state("p0", self.root))
        self.assertEqual(self.payload({"cwd": self.tmp}), NOTHING)

    def test_unicode_escaped_and_raw(self):
        root = self.folder("café 日本 🎩")
        self.register(root)
        self.assertEqual(self.payload({"cwd": root}), self.found_state("p0", root))
        if WINDOWS and self.python_only():
            return  # Python there reads stdin in the ANSI code page: raw UTF-8 doesn't resolve
        raw = json.dumps({"cwd": root, "prompt": "ñ"}, ensure_ascii=False).encode("utf-8")
        self.assertEqual(self.payload(raw), self.found_state("p0", root))

    def python_only(self):
        return os.environ.get("HAT_IMPL") != "rust"

    def test_no_folder_means_the_current_one(self):
        self.register(self.root)
        hit = self.found_state("p0", self.root)
        for raw in (b"", b"{}", b' {"a": 1}\r\n', b'{"cwd": ""}', b'{"cwd": null}', b'{"cwd": false}', b'{"cwd": 0}',
                    b'{"cwd": -0.0e3}', b'{"cwd": []}', b'{"cwd": [ ]}', b'{"cwd": {}}', b'{"cwd": "gone", "cwd": ""}'):
            self.assertEqual(self.payload(raw, cwd=self.root), hit, raw)

    def test_the_last_of_repeated_keys_wins(self):
        self.register(self.root)
        raw = '{"cwd": "/gone", "c\\u0077d": %s}' % json.dumps(self.root)
        self.assertEqual(self.payload(raw.encode()), self.found_state("p0", self.root))

    def test_what_is_not_a_payload(self):
        self.register(self.root)
        for raw in (b"not json", b" ", b"[]", b'"x"', b"null", b"3", b'{"cwd": ', b"{} x", b"{'a': 1}", b'{"a": 1,}',
                    b'{"cwd": 5}', b'{"cwd": true}', b'{"cwd": ["x"]}', b'{"cwd": {"a": 1}}', b'\xef\xbb\xbf{}',
                    b'{"a": "\x01"}', b'{"a": "\\x"}', b'{"a": 01}'):
            self.assertEqual(self.payload(raw, cwd=self.root), NOTHING, raw)

    def test_a_payload_that_is_not_utf8(self):
        # Strict, as in a UTF-8 locale. Under LC_ALL=C Python lets the bytes through; the binary never does.
        self.register(self.root)
        raw = b'{"cwd": %s, "prompt": "\xff"}' % json.dumps(self.root).encode()
        self.assertEqual(self.payload(raw, PYTHONIOENCODING="utf-8:strict"), NOTHING)

    @unittest.skipIf(WINDOWS, "what Python makes of it there depends on its version")
    def test_a_nul_in_the_folder(self):
        self.register(self.root)
        self.assertEqual(self.payload({"cwd": self.root + "/a\0b"}), NOTHING)
        self.assertEqual(self.payload({"cwd": self.root + "\0"}), NOTHING)

    def test_nan_and_infinity_are_an_allowed_difference(self):
        # They aren't JSON and no harness sends them: Python's parser takes them, the binary refuses the payload.
        self.register(self.root)
        for word in ("NaN", "Infinity", "-Infinity"):
            raw = ('{"n": %s, "cwd": %s}' % (word, json.dumps(self.root))).encode()
            self.assertEqual(self.payload(raw, HAT_IMPL="python"), self.found_state("p0", self.root), word)
            if os.environ.get("HAT_IMPL") == "rust":
                self.assertEqual(self.payload(raw), NOTHING, word)

    def test_lone_surrogates(self):
        self.register(self.root)
        hit = self.found_state("p0", self.root)
        folder = json.dumps(self.root)
        for raw in ('{"cwd": %s, "prompt": "cut \\ud83d"}', '{"\\udc00": "\\udc00\\ud800", "cwd": %s}',
                    '{"a": ["\\ud800", {"\\ud800x": "\\ud83d\\u0041"}], "cwd": %s}'):
            self.assertEqual(self.payload((raw % folder).encode()), hit, raw)

    @unittest.skipIf(WINDOWS, "POSIX file names are bytes")
    def test_a_lone_surrogate_in_the_folder(self):
        self.register(self.root)
        folder = json.dumps(self.root)[:-1]
        self.assertEqual(self.payload((folder.join(('{"cwd": ', '/\\udcff"}'))).encode()),  # an undecodable byte
                         self.found_state("p0", self.root))
        self.assertEqual(self.payload((folder.join(('{"cwd": ', '/\\ud800"}'))).encode()), NOTHING)  # no such name

    def test_a_deep_payload(self):
        self.register(self.root)
        raw = '{"tool_input": %s1%s, "cwd": %s}' % ('{"a": [' * 150, "]}" * 150, json.dumps(self.root))
        self.assertEqual(self.payload(raw.encode()), self.found_state("p0", self.root))

    def test_a_relative_home(self):
        self.register(self.root)
        self.assertEqual(self.payload({"cwd": self.root}, HAT_HOME="home/../home"), self.found_state("p0", self.root))


class Usage(Base):
    def test_too_many_arguments(self):
        self.assertEqual(self.hat("resolve", "a", "b"), (2, b""))
        self.assertEqual(self.hat("resolve-payload", "a"), (2, b""))


@unittest.skipUnless(os.environ.get("HAT_IMPL") == "rust", "needs the built binary: HAT_IMPL=rust")
class Binary(Base):
    """The exit codes scripts/hat.sh relies on, asked of the binary itself."""

    def run_binary(self, *args, stdin=b"{}"):
        """(exit code, stdout, how many bytes of stdin it read)."""
        path = os.path.join(self.tmp, "stdin")
        with open(path, "wb") as f:
            f.write(stdin)
        with open(path, "rb", buffering=0) as f:
            p = subprocess.run([launcher.BINARY] + list(args), stdin=f, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, cwd=self.tmp, env=dict(os.environ, HAT_HOME=self.home), timeout=30)
            return p.returncode, p.stdout, f.tell()

    def test_its_no_is_96_never_1(self):
        # 1 is what the system's loader exits with when the binary can't start.
        self.register(self.root)
        self.assertEqual(self.run_binary("resolve", self.tmp)[:2], (96, b""))
        self.assertEqual(self.run_binary("resolve-payload", stdin=b"not json")[:2], (96, b""))
        self.registry(b"\xff")
        self.assertEqual(self.run_binary("resolve", self.root)[:2], (96, b""))

    def test_what_is_not_ported_is_97_with_stdin_unread(self):
        for args in ((), ("",), ("project", "list"), ("context", "x"), ("telemetry", "hook"), ("no-such-command",)):
            self.assertEqual(self.run_binary(*args), (97, b"", 0), args)


if __name__ == "__main__":
    unittest.main()
