"""#642: guided-app status, journey/mission-truth and token inputs refuse duplicate JSON keys."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import guided_app  # noqa: E402


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *args],
                          capture_output=True, text=True, timeout=60)


class GuidedAppDuplicateKeyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def _file(self, text: str) -> Path:
        path = self.tmp / "in.json"
        path.write_text(text, encoding="utf-8")
        return path

    def test_status_file_duplicate_key_refused(self):
        for text in ('{"team": "error", "team": "ready"}', '{"a": {"b": 1, "b": 2}}'):
            result = _run("--status", str(self._file(text)))
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("duplicate key", result.stderr)

    def test_read_json_file_duplicate_key_refused(self):
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            guided_app.read_json_file(self._file('{"x": 1, "x": 2}'), "journey")
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            guided_app.read_json_file(self._file('{"l": [{"y": 1, "y": 1}]}'), "journey")

    def test_positive_control_unique_keys_load_and_render(self):
        self.assertEqual(guided_app.read_json_file(self._file('{"a": {"b": 1}}'), "journey"), {"a": {"b": 1}})
        result = _run("--status", str(self._file('{"team": "error"}')))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_duplicate_key_tokens_refused(self):
        tokens = self._file('{"min_target_px": 24, "min_target_px": 48}')
        original = guided_app.TOKENS
        guided_app.TOKENS = tokens
        try:
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                guided_app.render({})
        finally:
            guided_app.TOKENS = original


if __name__ == "__main__":
    unittest.main()
