"""How the tests run a hat command: the ones ported to Rust go through the launcher (scripts/hat.sh), which obeys
HAT_IMPL, so the same test covers both implementations:
  bash install.sh --build && HAT_IMPL=rust python3 -m unittest tests.test_hat_resolve   (HAT_IMPL=python: Python)
The rest run scripts/hat.py directly, as their callers still do.
"""
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASH = shutil.which("bash") or "bash"
BINARY = os.path.join(REPO, "bin", "hat.exe" if os.name == "nt" else "hat")
PORTED = ("resolve", "resolve-payload")


def command(*args):
    """The argument vector of `hat <args>`."""
    if args[:1] and args[0] in PORTED:
        return [BASH, os.path.join(REPO, "scripts", "hat.sh")] + list(args)
    return [sys.executable, os.path.join(REPO, "scripts", "hat.py")] + list(args)
