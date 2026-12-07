import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "install_skill.py"
spec = importlib.util.spec_from_file_location("install_skill", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)


class InstallSkillTests(unittest.TestCase):
    def test_installs_identical_skill_on_clean_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            res = run("--dest", str(dest))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual((dest / "onecompany" / "SKILL.md").read_bytes(),
                             (ROOT / "skills" / "onecompany" / "SKILL.md").read_bytes())

    def test_refuses_existing_install_without_force_and_keeps_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "onecompany").mkdir()
            (dest / "onecompany" / "SKILL.md").write_text("mine", encoding="utf-8")
            res = run("--dest", str(dest))
            self.assertEqual(res.returncode, 1)
            self.assertIn("exists", res.stderr)
            self.assertEqual((dest / "onecompany" / "SKILL.md").read_text(encoding="utf-8"), "mine")
            res = run("--dest", str(dest), "--force")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotEqual((dest / "onecompany" / "SKILL.md").read_text(encoding="utf-8"), "mine")

    def test_refuses_source_target_overlap_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "skills" / "onecompany"
            src.mkdir(parents=True)
            body = (ROOT / "skills" / "onecompany" / "SKILL.md").read_bytes()
            (src / "SKILL.md").write_bytes(body)
            code, msg = mod.install(src, src.parent, True)
            self.assertEqual(code, 1)
            self.assertIn("overlap", msg)
            self.assertEqual((src / "SKILL.md").read_bytes(), body)
            # positive control: a distinct destination installs
            code, _ = mod.install(src, Path(tmp) / "other", True)
            self.assertEqual(code, 0)

    def test_copy_failure_preserves_existing_install(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            self.assertEqual(mod.install(mod.SOURCE, dest, False)[0], 0)
            marker = dest / "onecompany" / "SKILL.md"
            before = marker.read_bytes()
            with mock.patch.object(mod.shutil, "copytree", side_effect=OSError("disk full")):
                code, msg = mod.install(mod.SOURCE, dest, True)
            self.assertEqual(code, 1)
            self.assertIn("untouched", msg)
            self.assertEqual(marker.read_bytes(), before)
            self.assertFalse((dest / ".onecompany.staging").exists())
            # positive control: without the injected failure, --force replaces
            self.assertEqual(mod.install(mod.SOURCE, dest, True)[0], 0)
            self.assertFalse((dest / ".onecompany.backup").exists())

    def test_interrupted_swap_is_recovered_before_retry(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            self.assertEqual(mod.install(mod.SOURCE, dest, False)[0], 0)
            (dest / "onecompany" / "LOCAL.md").write_text("mine")
            (dest / "onecompany").rename(dest / ".onecompany.backup")  # interrupted swap
            with mock.patch.object(mod.shutil, "copytree", side_effect=OSError("disk full")):
                code, _ = mod.install(mod.SOURCE, dest, True)
            self.assertEqual(code, 1)
            self.assertEqual((dest / "onecompany" / "LOCAL.md").read_text(), "mine")

    def test_refuses_symlink_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            dest.mkdir()
            other = Path(tmp) / "other"
            other.mkdir()
            (dest / "onecompany").symlink_to(other, target_is_directory=True)
            res = run("--dest", str(dest), "--force")
            self.assertEqual(res.returncode, 1)
            self.assertIn("symlink", res.stderr)
            self.assertEqual(list(other.iterdir()), [])

    def test_refuses_invalid_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
            code, msg = mod.install(src, Path(tmp) / "d", False)
            self.assertEqual(code, 1)
            self.assertIn("frontmatter", msg)
            self.assertFalse((Path(tmp) / "d").exists())


if __name__ == "__main__":
    unittest.main()
