import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "examples" / "visual-golden.json"
CAPTURE = ROOT / "examples" / "visual-capture.json"
DOC = ROOT / "docs" / "VISUAL-GOLDEN-CHECK.md"


def run(golden, capture, *extra):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "visual-golden-check",
                           str(golden), str(capture), *extra], capture_output=True, text=True, timeout=60)


def run_mutated(mutate_capture=None, mutate_golden=None, *extra):
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    capture = json.loads(CAPTURE.read_text(encoding="utf-8"))
    if mutate_golden:
        mutate_golden(golden)
    if mutate_capture:
        mutate_capture(capture)
    with tempfile.TemporaryDirectory() as tmp:
        g, c = Path(tmp) / "g.json", Path(tmp) / "c.json"
        g.write_text(json.dumps(golden), encoding="utf-8")
        c.write_text(json.dumps(capture), encoding="utf-8")
        return run(g, c, *extra)


class VisualGoldenExampleTests(unittest.TestCase):
    def test_example_passes(self):
        r = run(GOLDEN, CAPTURE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("8 goldens, 0 incomplete matrix, 0 missing, 0 changed, 0 unexpected", r.stdout)

    def test_changed_digest(self):
        r = run_mutated(lambda c: c["captures"][0].update(sha256="f" * 64))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("CHANGED welcome 320 light", r.stdout)

    def test_missing_capture(self):
        r = run_mutated(lambda c: c["captures"].pop())
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MISSING mission-control 1024 dark", r.stdout)

    def test_unexpected_capture(self):
        r = run_mutated(lambda c: c["captures"].append(
            {"id": "extra", "viewport": 320, "theme": "light", "sha256": "e" * 64}))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNEXPECTED extra 320 light", r.stdout)

    def test_incomplete_matrix(self):
        def drop(g):
            g["goldens"].pop()
        r = run_mutated(None, drop)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("INCOMPLETE_MATRIX mission-control 1024 dark", r.stdout)

    def test_malformed_is_unable_to_verify(self):
        r = run_mutated(lambda c: c.update(revision="abc"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("40-hex revision", r.stderr)
        r = run_mutated(lambda c: c["captures"][0].update(theme="sepia"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("undeclared theme", r.stderr)

    def test_json_output(self):
        data = json.loads(run(GOLDEN, CAPTURE, "--json").stdout)
        self.assertEqual(data["goldens"], 8)
        self.assertEqual(data["changed"], [])

    def test_doc_names_every_line(self):
        doc = DOC.read_text(encoding="utf-8")
        for token in ("INCOMPLETE_MATRIX", "MISSING", "CHANGED", "UNEXPECTED", "--json"):
            self.assertIn(f"`{token}", doc)


if __name__ == "__main__":
    unittest.main()
