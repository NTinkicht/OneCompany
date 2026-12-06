import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "a11y-report.json"
DOC = ROOT / "docs" / "A11Y-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "a11y-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(report, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return run(str(path), *extra)


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class A11yExampleTests(unittest.TestCase):
    def test_example_passes_with_one_warning(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 pages, 0 blocking, 1 warnings, 0 stale waivers", r.stdout)
        self.assertIn("WARN brief region", r.stdout)

    def test_unwaived_serious_blocks(self):
        report = load()
        report["pages"][1]["waived"] = []
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BLOCKING brief color-contrast", r.stdout)

    def test_critical_blocks_like_serious(self):
        report = load()
        report["pages"][0]["violations"] = [{"rule": "label", "impact": "critical", "nodes": 1}]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("BLOCKING welcome label", r.stdout)

    def test_stale_waiver_fails(self):
        report = load()
        report["pages"][0]["waived"] = ["image-alt"]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("STALE_WAIVER welcome image-alt", r.stdout)

    def test_minor_only_warns(self):
        report = load()
        report["pages"][0]["violations"] = [{"rule": "tabindex", "impact": "minor", "nodes": 3}]
        r = run_mutated(report)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("WARN welcome tabindex", r.stdout)

    def test_json_output(self):
        r = run(str(EXAMPLE), "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["blocking"], [])
        self.assertEqual(data["warnings"], ["brief region"])

    def test_malformed_is_unable_to_verify(self):
        report = load()
        report["pages"][0]["violations"] = [{"rule": "x", "impact": "bogus", "nodes": 1}]
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["pages"][1]["id"] = "welcome"
        self.assertEqual(run_mutated(report).returncode, 2)
        report = load()
        report["revision"] = "short"
        self.assertEqual(run_mutated(report).returncode, 2)

    def test_doc_names_every_impact_and_line(self):
        doc = DOC.read_text(encoding="utf-8")
        for token in ("critical", "serious", "moderate", "minor", "BLOCKING", "STALE_WAIVER", "WARN", "--json"):
            self.assertIn(f"`{token}", doc)


if __name__ == "__main__":
    unittest.main()
