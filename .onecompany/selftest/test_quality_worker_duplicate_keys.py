"""#643: the coverage worker protocol payload (v2 and v3) refuses duplicate JSON keys."""

from __future__ import annotations

import subprocess
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import quality_evidence  # noqa: E402

MARKER = quality_evidence.WORKER_MARKER
UNIQUE = '{"tests_successful": true, "executed_lines": [], "observed_edges": []}'
DUP = '{"tests_successful": false, "tests_successful": true, "executed_lines": [], "observed_edges": []}'
NESTED_DUP = '{"executed_lines": [], "observed_edges": [], "x": {"a": 1, "a": 2}}'


def _load_v3(tmp: Path):
    """v3 loads a sibling named quality_evidence_v2.py (CI supplies a trusted copy); stage one."""
    shutil.copy(ROOT / "scripts" / "quality_evidence.py", tmp / "quality_evidence_v2.py")
    shutil.copy(ROOT / "scripts" / "quality_evidence_v3.py", tmp / "quality_evidence_v3.py")
    spec = importlib.util.spec_from_file_location("qe_v3_under_test", tmp / "quality_evidence_v3.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake(payload: str):
    def run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=MARKER + payload + "\n", stderr="")
    return run


class WorkerDuplicateKeyTests(unittest.TestCase):
    def setUp(self):
        self._stage = tempfile.TemporaryDirectory()
        self.addCleanup(self._stage.cleanup)
        self.modules = (quality_evidence, _load_v3(Path(self._stage.name)))

    def _measure(self, module, payload: str):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(module.subprocess, "run", _fake(payload)):
                return module._coverage_measurement(Path(tmp))

    def test_duplicate_keys_refused_in_v2_and_v3(self):
        for module in self.modules:
            for payload in (DUP, NESTED_DUP):
                with self.assertRaisesRegex(RuntimeError, "duplicate key"):
                    self._measure(module, payload)

    def test_positive_control_unique_keys_pass_the_parser(self):
        for module in self.modules:
            try:
                self._measure(module, UNIQUE)
            except RuntimeError as exc:
                self.assertNotIn("duplicate key", str(exc))
                self.assertNotIn("invalid JSON", str(exc))


if __name__ == "__main__":
    unittest.main()
