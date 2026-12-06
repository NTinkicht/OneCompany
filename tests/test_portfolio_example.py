import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "portfolio-report.json"
DOC = ROOT / "docs" / "PORTFOLIO-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "portfolio-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path))


class PortfolioExampleTests(unittest.TestCase):
    def test_example_is_clean(self):
        r = run(str(EXAMPLE), "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"projects": 2, "problems": []})

    def test_example_mutations_are_rejected_proving_the_check_reads_it(self):
        report = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        report["projects"][1]["queue_id"] = report["projects"][0]["queue_id"]
        report["leases"][1]["repo"] = report["projects"][0]["repo"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SHARED_QUEUE", r.stdout)
        self.assertIn("LEASE_CROSS_TARGET lease-b", r.stdout)

    def test_unknown_project_is_unable_to_verify(self):
        report = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        report["leases"][0]["project"] = "missing"
        self.assertEqual(run_mutated(report).returncode, 2)

    def test_doc_names_every_problem_code_the_check_can_emit(self):
        source = (ROOT / "scripts" / "portfolio_check.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'problems\.append\(f?"([A-Z_]+) ', source))
        codes |= set(re.findall(r'\("[a-z_]+", "(SHARED_[A-Z]+)"\)', source))
        self.assertGreaterEqual(len(codes), 10, codes)
        doc = DOC.read_text(encoding="utf-8")
        for code in sorted(codes):
            self.assertIn(f"`{code}`", doc)


if __name__ == "__main__":
    unittest.main()
