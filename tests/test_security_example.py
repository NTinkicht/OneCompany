import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "security-report.json"
DOC = ROOT / "docs" / "SECURITY-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "security-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path), *extra)


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class SecurityExampleTests(unittest.TestCase):
    def test_example_passes_with_one_warning(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 targets, 0 blocking, 1 warnings, 0 stale waivers", r.stdout)
        self.assertIn("WARN web sast-0007", r.stdout)

    def test_unwaived_high_blocks(self):
        report = load()
        report["targets"][0]["waived"] = []
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BLOCKING web dep-0001", r.stdout)

    def test_waived_secret_still_blocks(self):
        report = load()
        report["targets"][1]["findings"] = [{"id": "sec-1", "severity": "low", "kind": "secret"}]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BLOCKING api sec-1", r.stdout)
        self.assertNotIn("UNWAIVABLE", r.stdout)
        report["targets"][1]["waived"] = ["sec-1"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BLOCKING api sec-1", r.stdout)
        self.assertIn("UNWAIVABLE api sec-1", r.stdout)

    def test_stale_waiver_fails(self):
        report = load()
        report["targets"][1]["waived"] = ["gone-1"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("STALE_WAIVER api gone-1", r.stdout)

    def test_json_output(self):
        r = run(str(EXAMPLE), "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["blocking"], [])
        self.assertEqual(data["warnings"], ["web sast-0007"])

    def test_malformed_is_unable_to_verify(self):
        report = load()
        report["targets"][0]["findings"][0]["severity"] = "bogus"
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["targets"][0]["findings"][0]["kind"] = "bogus"
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["targets"][1]["id"] = "web"
        self.assertEqual(run_mutated(report).returncode, 2)

    def test_doc_names_every_severity_kind_and_line(self):
        doc = DOC.read_text(encoding="utf-8")
        for token in ("critical", "high", "medium", "low", "sast", "dependency", "secret",
                      "BLOCKING", "UNWAIVABLE", "STALE_WAIVER", "WARN", "--json"):
            self.assertIn(f"`{token}", doc)


if __name__ == "__main__":
    unittest.main()
