"""OC-P1-14: the skill install and walkthrough reproduce on a clean checkout.

The committed HEAD tree is exported with `git archive` into a temporary
directory, so uncommitted edits, untracked files and caches in the developer's
working tree cannot make these checks pass.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_REL = Path("skills") / "onecompany" / "SKILL.md"
PACKAGED_REL = Path("plugins") / "onecompany" / "skills" / "onecompany" / "SKILL.md"
PLUGIN_REL = Path("plugins") / "onecompany" / ".claude-plugin" / "plugin.json"


def _git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, timeout=120)


def _committed_tree_available():
    if shutil.which("git") is None:
        return False
    top = _git("rev-parse", "--show-toplevel")
    return top.returncode == 0 and Path(top.stdout.decode().strip()).resolve() == ROOT.resolve()


def _digests(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@unittest.skipUnless(_committed_tree_available(), "not a git work tree rooted at the repository; no committed tree to export")
class CleanCheckoutInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.checkout = Path(cls._tmp.name) / "checkout"
        cls.checkout.mkdir()
        archive = _git("archive", "--format=tar", "HEAD")
        if archive.returncode != 0:
            raise RuntimeError(archive.stderr.decode(errors="replace"))
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            kwargs = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
            tar.extractall(cls.checkout, **kwargs)
        cls.committed_skill = _git("show", f"HEAD:{SKILL_REL.as_posix()}").stdout

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run(self, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, *args], capture_output=True, text=True,
                              cwd=self.checkout, env=env, timeout=120)

    def _install(self, dest, *extra):
        return self._run("scripts/install_skill.py", "--dest", str(dest), *extra)

    def test_checkout_holds_exactly_the_committed_tree(self):
        self.assertTrue(self.committed_skill)
        self.assertEqual((self.checkout / SKILL_REL).read_bytes(), self.committed_skill)
        self.assertFalse(list(self.checkout.rglob("__pycache__")), "clean checkout must hold no caches")
        tracked = set(_git("ls-tree", "-r", "--name-only", "HEAD").stdout.decode().splitlines())
        self.assertEqual(set(_digests(self.checkout)), tracked)

    def test_install_reproduces_committed_skill_and_leaves_checkout_unchanged(self):
        before = _digests(self.checkout)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            first = self._install(dest)
            self.assertEqual(first.returncode, 0, first.stderr)
            installed = dest / "onecompany" / "SKILL.md"
            self.assertEqual(installed.read_bytes(), self.committed_skill)
            self.assertEqual((self.checkout / PACKAGED_REL).read_bytes(), self.committed_skill)
            installed_files = _digests(dest)

            again = self._install(dest)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("use --force to replace", again.stderr)
            self.assertEqual(_digests(dest), installed_files)

            forced = self._install(dest, "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertEqual(_digests(dest), installed_files)
        self.assertEqual(_digests(self.checkout), before)

    def test_walkthrough_commands_exist_in_clean_checkout(self):
        help_res = self._run("onecompany.py", "--help")
        # `--help` prints the command list as usage text (exit status 2), like a bare invocation.
        self.assertIn("usage: python onecompany.py <command>", help_res.stdout, help_res.stderr[-2000:])
        listed = set(re.findall(r"^\s{2}([a-z][a-z-]*)\b", help_res.stdout, re.M))
        referenced = set(re.findall(r"onecompany\.py\s+([a-z][a-z-]*)", self.committed_skill.decode("utf-8")))
        self.assertIn("guided-app", referenced)
        self.assertEqual(referenced - listed, set())
        guided = self._run("onecompany.py", "guided-app", "--help")
        self.assertEqual(guided.returncode, 0, guided.stderr[-2000:])
        self.assertIn("--serve", guided.stdout)

    def test_plugin_version_matches_checkout_version(self):
        plugin = json.loads((self.checkout / PLUGIN_REL).read_text(encoding="utf-8"))
        self.assertEqual(plugin["version"], (self.checkout / "VERSION").read_text(encoding="utf-8").strip())


if __name__ == "__main__":
    unittest.main()
