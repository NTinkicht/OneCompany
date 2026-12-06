import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import mutation_check  # noqa: E402

EXAMPLE = ROOT / "examples" / "mutation-report.json"
DOC = ROOT / "docs" / "MUTATION-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "mutation-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path), *extra)


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class MutationExampleTests(unittest.TestCase):
    def test_example_passes(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("score 100%", r.stdout)

    def test_survived_mutant_fails(self):
        report = load()
        report["mutants"][0]["status"] = "survived"
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SURVIVED M001", r.stdout)

    def test_uncovered_mutant_fails(self):
        report = load()
        report["mutants"][1]["status"] = "no_coverage"
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("UNCOVERED M002", r.stdout)

    def test_unjustified_equivalent_fails(self):
        report = load()
        del report["mutants"][4]["justification"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("UNJUSTIFIED_EQUIVALENT M005", r.stdout)

    def test_min_score_is_enforced_and_malformed_is_unable_to_verify(self):
        report = load()
        report["mutants"][0]["status"] = "survived"
        self.assertEqual(run_mutated(report, "--min-score", "50").returncode, 1)
        report = load()
        report["revision"] = "short"
        self.assertEqual(run_mutated(report).returncode, 2)

    def test_doc_names_every_status_and_label(self):
        doc = DOC.read_text(encoding="utf-8")
        for status in mutation_check.STATUSES:
            self.assertIn(f"`{status}`", doc)
        for label in ("SURVIVED", "UNCOVERED", "UNJUSTIFIED_EQUIVALENT"):
            self.assertIn(f"`{label}`", doc)


if __name__ == "__main__":
    unittest.main()
