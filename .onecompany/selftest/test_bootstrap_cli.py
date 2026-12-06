"""Bootstrap CLI refuses cleanly: one-line error, exit 2, no traceback, nothing written."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "bootstrap.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=120)


class BootstrapCliTests(unittest.TestCase):
    def test_missing_repository_is_a_clean_refusal_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("--target", temp)
            self.assertEqual(result.returncode, 2)
            self.assertIn("bootstrap: --repository is required", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_existing_control_plane_is_refused_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / ".onecompany" / "keep.txt"
            marker.parent.mkdir()
            marker.write_text("keep")
            result = run("--target", temp, "--repository", "acme/widget")
            self.assertEqual(result.returncode, 2)
            self.assertIn("bootstrap: target already contains .onecompany", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(marker.read_text(), "keep")
            self.assertEqual([p.name for p in marker.parent.iterdir()], ["keep.txt"])

    def test_explicit_repository_still_bootstraps(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("--target", temp, "--repository", "acme/widget", "--code-owner", "acme-owner", "--root-principal", "acme-owner")
            self.assertEqual(result.returncode, 0, result.stderr)
            config = json.loads((Path(temp) / ".onecompany" / "config.json").read_text())
            self.assertEqual(config["project"]["repository"], "acme/widget")
            ledger = json.loads((Path(temp) / ".onecompany" / "requirements-revision-ledger.json").read_text())
            self.assertEqual(ledger["requirements"], {})


if __name__ == "__main__":
    unittest.main()
