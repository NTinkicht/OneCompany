"""OC-P0-15: absent or skipped browser evidence is BLOCKED, never a simulated PASS."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_postbind_assurance as base  # noqa: E402

pa = base.pa


@unittest.skipUnless(base.APP_PATH.is_file(), "source-only disposable demo not installed")
class PostbindBrowserAbsenceTests(unittest.TestCase):
    # Reuse the real runtime-binding fixture without re-running its tests.
    # (No module-level alias, so discovery does not collect the base class twice.)
    setUp = base.PostbindAssuranceTests.setUp
    item = base.PostbindAssuranceTests.item
    good_gates = base.PostbindAssuranceTests.good_gates
    run_assess = base.PostbindAssuranceTests.run_assess

    def browser_criteria(self) -> dict:
        return {"schema": pa.SCHEMA + "/criteria", "wu_id": base.WU, "criteria": [
            {"id": "AC-UI", "required_kinds": ["unit", "browser"]}]}

    def assess(self, items):
        criteria = self.browser_criteria()
        return self.run_assess(items=items, criteria=criteria,
                               digest=pa.criteria_digest(criteria["criteria"]))

    def test_positive_control_real_browser_evidence_passes(self):
        r = self.assess([self.item("AC-UI", "unit", "u.txt"), self.item("AC-UI", "browser", "b.txt")])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["covered"], ["AC-UI"])

    def test_missing_browser_evidence_is_blocked(self):
        r = self.assess([self.item("AC-UI", "unit", "u.txt")])
        self.assertFalse(r["ok"])
        self.assertEqual(r["uncovered"], ["AC-UI"])
        self.assertIn("criterion AC-UI uncovered (missing kinds: browser)", r["problems"])

    def test_skipped_browser_run_is_not_a_pass(self):
        for result in ("skipped", "not_run", "blocked", "simulated", None):
            with self.subTest(result=result):
                browser = self.item("AC-UI", "browser", "b.txt")
                browser["result"] = result
                r = self.assess([self.item("AC-UI", "unit", "u.txt"), browser])
                self.assertFalse(r["ok"])
                self.assertEqual(r["uncovered"], ["AC-UI"])
                self.assertIn("evidence[1] (AC-UI): result is not pass", r["problems"])
                self.assertIn("criterion AC-UI uncovered (missing kinds: browser)", r["problems"])

    def test_browser_pass_without_its_artifact_is_not_a_pass(self):
        browser = self.item("AC-UI", "browser", "b.txt")
        (self.ev / "b.txt").unlink()
        r = self.assess([self.item("AC-UI", "unit", "u.txt"), browser])
        self.assertFalse(r["ok"])
        self.assertIn("evidence[1] (AC-UI): artifact missing, unsafe or digest mismatch", r["problems"])


if __name__ == "__main__":
    unittest.main()
