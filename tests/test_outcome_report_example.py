import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "outcome-receipts.json"
DOC = ROOT / "docs" / "OUTCOME-REPORT.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "outcome-report", *args],
                          capture_output=True, text=True, timeout=60)


def run_receipts(receipts, raw=None):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.json"
        path.write_text(raw if raw is not None else json.dumps(receipts), encoding="utf-8")
        return run("--receipts", str(path), "--json")


def example():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class OutcomeReportExampleTests(unittest.TestCase):
    def test_example_is_clean_and_high_confidence(self):
        r = run("--receipts", str(EXAMPLE), "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertTrue(report["zero_spend_ok"])
        self.assertEqual(report["conflicts"], [])
        row = report["work_units"][0]
        self.assertEqual((row["outcome"], row["latency_seconds"], row["confidence"], row["tokens"]),
                         ("merged", 3600, "high", 1200))

    def test_forbidden_cost_class_is_a_violation(self):
        receipts = example()
        receipts[1]["cost_class"] = "METERED_ALLOWED"
        r = run_receipts(receipts)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertFalse(report["zero_spend_ok"])
        self.assertEqual([v["index"] for v in report["violations"]], [1])

    def test_conflicting_duplicate_id_is_reported(self):
        receipts = example()
        receipts.append({**receipts[2], "tokens": 999})
        r = run_receipts(receipts)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual([c["id"] for c in json.loads(r.stdout)["conflicts"]], ["r3"])

    def test_identical_replay_is_ignored_not_double_counted(self):
        receipts = example()
        receipts.append(dict(receipts[2]))
        r = run_receipts(receipts)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(report["duplicates_ignored"], 1)
        self.assertEqual(report["work_units"][0]["tokens"], 1200)

    def test_missing_timestamp_lowers_confidence(self):
        receipts = example()
        del receipts[1]["at"]
        r = run_receipts(receipts)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["work_units"][0]["confidence"], "low")

    def test_secret_like_work_unit_id_is_redacted(self):
        receipts = example()
        secret = "ghp_" + "A" * 24
        for item in receipts:
            item["wu"] = secret
        r = run_receipts(receipts)
        self.assertNotIn(secret, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["work_units"][0]["wu"], "[redacted-1]")

    def test_unreadable_receipts_exit_two(self):
        self.assertEqual(run_receipts(None, raw="{not json").returncode, 2)
        self.assertEqual(run_receipts({"not": "a list"}).returncode, 2)

    def test_doc_names_every_event_and_cost_class(self):
        doc = DOC.read_text(encoding="utf-8")
        source = (ROOT / "scripts" / "outcome_report.py").read_text(encoding="utf-8")
        for name in ("start", "started", "claimed", "end", "merged", "failed", "abandoned",
                     "incident", "gate_pending"):
            self.assertIn(f'"{name}"', source)
            self.assertIn(f"`{name}`", doc)
        classes = json.loads((ROOT / ".onecompany" / "budget.json").read_text(encoding="utf-8"))["cost_classes"]
        for name in classes["allowed"] + classes["forbidden"]:
            self.assertIn(f"`{name}`", doc)


if __name__ == "__main__":
    unittest.main()
