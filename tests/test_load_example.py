import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "load-report.json"
DOC = ROOT / "docs" / "LOAD-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "load-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path), *extra)


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class LoadExampleTests(unittest.TestCase):
    def test_example_passes(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 scenarios, 0 over budget", r.stdout)

    def test_error_budget_breach(self):
        report = load()
        report["scenarios"][0]["errors"] = 1
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BREACH list-items error_budget", r.stdout)
        self.assertEqual(run_mutated(report, "--max-error-permille", "1").returncode, 0)

    def test_latency_breach(self):
        report = load()
        report["scenarios"][1]["p95_ms"] = 1001
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("BREACH create-item latency", r.stdout)
        self.assertEqual(run_mutated(report, "--max-p95-ms", "1001").returncode, 0)

    def test_throughput_breach(self):
        report = load()
        report["scenarios"][2]["duration_ms"] = 2000000
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("BREACH search throughput", r.stdout)

    def test_malformed_is_unable_to_verify(self):
        report = load()
        report["scenarios"][0]["errors"] = report["scenarios"][0]["requests"] + 1
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["revision"] = "short"
        self.assertEqual(run_mutated(report).returncode, 2)
        self.assertEqual(run(str(EXAMPLE), "--min-rps", "-1").returncode, 2)

    def test_doc_names_every_label_and_option(self):
        doc = DOC.read_text(encoding="utf-8")
        for label in ("error_budget", "latency", "throughput"):
            self.assertIn(f"`{label}`", doc)
        for option in ("--max-error-permille", "--max-p95-ms", "--min-rps"):
            self.assertIn(f"`{option} N`", doc)


if __name__ == "__main__":
    unittest.main()
