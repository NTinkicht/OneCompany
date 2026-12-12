"""OC-P0-12: the real `onecompany.py onboard` assessment never mutates an Adopt target.

Existing onboarding tests call `onboard.analyze()` directly and check that
`.onecompany/` is absent. This drives the shipped CLI (no `--apply`) against a
git-backed existing product and compares a full snapshot of the target,
including `.git/`, before and after.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def snapshot(root: Path) -> list[tuple]:
    entries = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        info = path.lstat()
        if path.is_symlink():
            entries.append((rel, "link", os.readlink(path), info.st_mtime_ns))
        elif path.is_dir():
            entries.append((rel, "dir", info.st_mode, info.st_mtime_ns))
        else:
            entries.append((rel, "file", info.st_mode, info.st_mtime_ns, path.read_bytes()))
    return entries


def git(target: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git", "-C", str(target), *args], check=True,
                   capture_output=True, text=True, env=env)


@unittest.skipUnless(shutil.which("git"), "git is required")
class OnboardCliNonMutationTests(unittest.TestCase):
    def make_adopt_target(self, temp: str) -> Path:
        target = Path(temp) / "existing-product"
        (target / "src").mkdir(parents=True)
        (target / "tests").mkdir()
        (target / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        (target / "src" / "app.py").write_text("print('product')\n", encoding="utf-8")
        (target / "tests" / "test_app.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
        (target / "current").symlink_to(target / "src", target_is_directory=True)
        git(target, "init", "-q", "-b", "trunk")
        git(target, "remote", "add", "origin", "https://github.com/example-owner/existing-product.git")
        git(target, "add", "-A")
        git(target, "commit", "-q", "-m", "product")
        # A dirty, untracked file must survive untouched as well.
        (target / "notes.txt").write_text("uncommitted owner notes\n", encoding="utf-8")
        return target

    def run_cli(self, target: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ROOT / "onecompany.py"), "onboard", "--target", str(target), "--json"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=60, check=False,
        )

    def test_cli_assessment_leaves_git_adopt_target_byte_identical(self):
        with tempfile.TemporaryDirectory() as temp:
            target = self.make_adopt_target(temp)
            before = snapshot(target)
            self.assertTrue(any(entry[0] == ".git/index" for entry in before))

            result = self.run_cli(target)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["mode"], "ADOPT_EXISTING")
            self.assertEqual(report["repository"], "example-owner/existing-product")
            self.assertIn("Python", report["stack"])
            self.assertEqual(report["collisions"], [])
            journey = report["journey"]
            self.assertEqual(journey["path"], "adopt")
            self.assertEqual(journey["product_brief_draft"]["status"], "DRAFT_NOT_APPROVED")
            self.assertFalse(journey["product_brief_draft"]["approved"])
            self.assertFalse(journey["application_authorized"])
            self.assertFalse(journey["write_lease_granted"])
            self.assertEqual(snapshot(target), before,
                             "read-only onboarding assessment must not touch any byte, mode or mtime of the target")

    def test_snapshot_detects_a_single_byte_change(self):
        """Positive control: the comparison above is sensitive to real mutation."""
        with tempfile.TemporaryDirectory() as temp:
            target = self.make_adopt_target(temp)
            before = snapshot(target)
            path = target / "notes.txt"
            stat = path.stat()
            path.write_text("uncommitted owner noteS\n", encoding="utf-8")
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertNotEqual(snapshot(target), before)


if __name__ == "__main__":
    unittest.main()
