import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "contract-report.json"
DOC = ROOT / "docs" / "CONTRACT-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "contract-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path), *extra)


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class ContractExampleTests(unittest.TestCase):
    def test_example_passes(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("4 suites, 0 problems", r.stdout)

    def test_missing_kind(self):
        report = load()
        report["suites"] = [s for s in report["suites"] if s["kind"] != "db"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MISSING_KIND db", r.stdout)

    def test_empty_suite(self):
        report = load()
        report["suites"][0]["tests"] = []
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("EMPTY_SUITE contract-orders", r.stdout)

    def test_failed_and_error(self):
        for status in ("fail", "error"):
            report = load()
            report["suites"][2]["tests"][0]["status"] = status
            r = run_mutated(report)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("FAILED api-orders create-order", r.stdout)

    def test_skipped_is_not_a_pass(self):
        report = load()
        report["suites"][3]["tests"][0]["status"] = "skipped"
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SKIPPED db-orders migration-roundtrip", r.stdout)

    def test_property_needs_seed_and_examples(self):
        report = load()
        del report["suites"][1]["seed"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNREPRODUCIBLE property-totals", r.stdout)
        report = load()
        report["suites"][1]["examples"] = 0
        self.assertIn("UNREPRODUCIBLE property-totals", run_mutated(report).stdout)

    def test_json_output(self):
        r = run(str(EXAMPLE), "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["suites"], 4)
        self.assertEqual(data["problems"], [])

    def test_malformed_is_unable_to_verify(self):
        report = load()
        report["revision"] = "abc"
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["suites"][0]["tests"][0]["status"] = "bogus"
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["suites"][1]["id"] = "contract-orders"
        self.assertEqual(run_mutated(report).returncode, 2)

    def test_doc_names_every_line_and_kind(self):
        doc = DOC.read_text(encoding="utf-8")
        for token in ("MISSING_KIND", "EMPTY_SUITE", "FAILED", "SKIPPED", "UNREPRODUCIBLE",
                      "contract", "property", "api", "db", "--json"):
            self.assertIn(f"`{token}", doc)


if __name__ == "__main__":
    unittest.main()
