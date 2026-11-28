"""#640: harness portability report and knowledge JSON loaders refuse duplicate keys."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import knowledge  # noqa: E402

REPORT_UNIQUE = (
    '{"revision": "%s", "required_backends": ["claude"], "backends": []}' % ("1" * 40)
)
REPORT_DUP = (
    '{"revision": "%s", "revision": "%s", "required_backends": ["claude"], "backends": []}'
    % ("1" * 40, "2" * 40)
)


class HarnessReportTests(unittest.TestCase):
    def _run(self, text: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.json"
            path.write_text(text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "harness_portability_check.py"), str(path)],
                capture_output=True, text=True,
            )

    def test_duplicate_key_report_is_unable_to_verify(self):
        r = self._run(REPORT_DUP)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("report unreadable", r.stderr)

    def test_positive_control_unique_keys_are_evaluated(self):
        r = self._run(REPORT_UNIQUE)
        self.assertNotIn("report unreadable", r.stderr)
        self.assertIn("backends list", r.stderr)


class KnowledgeReadJsonTests(unittest.TestCase):
    def _read(self, text: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "k.json"
            path.write_text(text, encoding="utf-8")
            return knowledge._read_json(path)

    def test_duplicate_keys_refused_at_any_depth(self):
        for text in ('{"status": "current", "status": "retired"}', '{"o": {"x": 1, "x": 2}}', '{"l": [{"y": 1, "y": 1}]}'):
            with self.assertRaisesRegex(knowledge.KnowledgeError, "duplicate key"):
                self._read(text)

    def test_positive_control_unique_keys_load(self):
        self.assertEqual(self._read('{"a": {"b": 1}}'), {"a": {"b": 1}})


if __name__ == "__main__":
    unittest.main()
