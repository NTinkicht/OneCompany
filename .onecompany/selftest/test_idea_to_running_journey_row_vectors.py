"""OC-P0-16 verification vectors for the idea-to-running journey (#153, #809).

`test_idea_to_running_journey.py` proves the single in-order journey. These tests prove
the cross-step bindings the row depends on: one step's output can never satisfy a later
step for another WU, RunKey or build, the review gate needs an independent APPROVED review
on the exact head, admission is not repeatable, and no step marks the WU done or grants a
lease. Every refusal has a positive control in the same test. Loopback only, no network,
no provider, no credentials.
"""
from __future__ import annotations

import hashlib
import json
import unittest

import test_idea_to_running_journey as j

WU, RK = j.WU, j.RK
GRANT = ("--approve-wu", WU, "--owner-ack", "--planning-ref", "EPIC-9", "--write-scope", "src/**")


@unittest.skipUnless(j.APP_PATH.is_file(), "source-only disposable demo not installed")
class JourneyRowVectorTests(unittest.TestCase):
    setUp = j.IdeaToRunningJourneyTests.setUp
    queue = j.IdeaToRunningJourneyTests.queue
    approve = j.IdeaToRunningJourneyTests.approve

    def admit_and_bind(self) -> dict:
        saved = j.cli("brief", "--target", str(self.ws), "--repository", "demo/proj", *j.ANSWERS,
                      "--save-to", str(self.brief))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        admitted = self.approve(*GRANT)
        self.assertEqual(admitted.returncode, 0, admitted.stderr)
        self.out = self.tmp / "runtime.json"
        bound = j.cli("runtime-bind", "--wu", WU, "--run-key", RK, "--workspace", str(self.ws),
                      "--head", self.head, "--base", self.base, "--ci", "success", "--tests", "passed",
                      "--out", str(self.out))
        self.assertEqual(bound.returncode, 0, bound.stderr)
        return json.loads(bound.stdout)["manifest"]

    def item(self, manifest: dict, wu: str = WU, run_key: str = RK) -> dict:
        (self.ev_dir / "api.txt").write_text("api proof")
        return {"criterion_id": "AC1", "kind": "api", "result": "pass", "wu_id": wu, "run_key": run_key,
                "head_sha": self.head, "base_sha": self.base, "build_digest": manifest["build_digest"],
                "artifact": "api.txt", "artifact_sha256": "sha256:" + hashlib.sha256(b"api proof").hexdigest()}

    def gates(self, **review) -> dict:
        rv = {"head_sha": self.head, "base_sha": self.base, "state": "APPROVED",
              "reviewer_login": "ntk-reviewer[bot]", "author_logins": ["claude"]}
        rv.update(review)
        return {"schema": j.pa.SCHEMA + "/gates",
                "ci": {"head_sha": self.head, "base_sha": self.base, "conclusion": "success",
                       "checks": [{"name": "selftest", "conclusion": "success"}]},
                "review": rv}

    def assure(self, items: list, *, wu: str = WU, run_key: str = RK, gates: dict | None = None):
        criteria = [{"id": "AC1", "required_kinds": ["api"]}]
        (self.tmp / "criteria.json").write_text(json.dumps(
            {"schema": j.pa.SCHEMA + "/criteria", "wu_id": wu, "criteria": criteria}))
        (self.tmp / "evidence.json").write_text(json.dumps({"schema": j.pa.SCHEMA + "/evidence", "items": items}))
        (self.tmp / "gates.json").write_text(json.dumps(gates if gates is not None else self.gates()))
        r = j.cli("postbind-assure", "--wu", wu, "--run-key", run_key, "--workspace", str(self.ws),
                  "--head", self.head, "--base", self.base, "--criteria", str(self.tmp / "criteria.json"),
                  "--evidence", str(self.tmp / "evidence.json"), "--manifest", str(self.out),
                  "--evidence-dir", str(self.ev_dir), "--gates", str(self.tmp / "gates.json"),
                  "--approved-criteria-sha256", j.pa.criteria_digest(criteria))
        report = json.loads(r.stdout) if r.returncode in (0, 1) else None
        return r.returncode, report

    def setup_evidence_dir(self):
        self.ev_dir = self.tmp / "evidence"
        self.ev_dir.mkdir()

    def test_admitting_the_same_wu_twice_is_idempotent(self):
        self.admit_and_bind()
        self.assertEqual([u["id"] for u in self.queue()], [WU])  # positive control: first admission
        first = self.queue()
        again = self.approve(*GRANT)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout)["result"], "ALREADY_ADMITTED")
        self.assertEqual(self.queue(), first)  # idempotent: no second unit, nothing rewritten

    def test_runtime_manifest_for_one_wu_or_run_key_never_assures_another(self):
        manifest = self.admit_and_bind()
        self.setup_evidence_dir()
        rc, report = self.assure([self.item(manifest)])
        self.assertEqual((rc, report["covered"]), (0, ["AC1"]))  # positive control
        for wu, rk, reason in (("WU-E2E-002", RK, "wu_id mismatch"), (WU, "run/other", "run_key mismatch")):
            rc, report = self.assure([self.item(manifest, wu=wu, run_key=rk)], wu=wu, run_key=rk)
            self.assertEqual(rc, 1, (wu, rk))
            self.assertFalse(report["ok"])
            self.assertTrue(any(p.startswith("runtime binding:") and reason in p for p in report["problems"]),
                            report["problems"])

    def test_evidence_bound_to_another_build_is_uncovered(self):
        manifest = self.admit_and_bind()
        self.setup_evidence_dir()
        self.assertEqual(self.assure([self.item(manifest)])[0], 0)  # positive control
        other = dict(self.item(manifest), build_digest="sha256:" + "1" * 64)
        rc, report = self.assure([other])
        self.assertEqual((rc, report["uncovered"]), (1, ["AC1"]))
        self.assertTrue(any("build_digest" in p for p in report["problems"]), report["problems"])

    def test_review_gate_requires_independent_approval_on_the_exact_head(self):
        manifest = self.admit_and_bind()
        self.setup_evidence_dir()
        item = self.item(manifest)
        self.assertEqual(self.assure([item], gates=self.gates())[0], 0)  # positive control
        cases = (
            ({"reviewer_login": "Claude"}, "reviewer is a material author"),
            ({"reviewer_login": " claude "}, "reviewer is a material author"),
            ({"state": "COMMENTED"}, "state is not APPROVED"),
            ({"state": "CHANGES_REQUESTED"}, "state is not APPROVED"),
            ({"state": "approved"}, "state is not APPROVED"),
            ({"head_sha": self.base}, "stale or mismatched head_sha"),
            ({"base_sha": self.head}, "stale or mismatched base_sha"),
            ({"author_logins": []}, "material author logins missing"),
            ({"reviewer_login": ""}, "reviewer identity missing"),
        )
        for change, reason in cases:
            rc, report = self.assure([item], gates=self.gates(**change))
            self.assertEqual(rc, 1, change)
            self.assertEqual(report["covered"], ["AC1"], change)  # evidence alone is not enough
            self.assertFalse(report["ok"], change)
            self.assertTrue(any(p.startswith("review gate: " + reason) for p in report["problems"]),
                            (change, report["problems"]))
        no_review = self.gates()
        del no_review["review"]
        rc, report = self.assure([item], gates=no_review)
        self.assertEqual(rc, 1)
        self.assertIn("review gate: missing", report["problems"])

    def test_no_step_marks_the_wu_done_or_grants_a_lease(self):
        manifest = self.admit_and_bind()
        self.setup_evidence_dir()
        self.assertEqual(self.assure([self.item(manifest)])[0], 0)
        (unit,) = self.queue()
        self.assertEqual(unit["status"], "READY")
        for forbidden in ("lease", "lease_id", "run_key", "branch_lease", "merged", "merge_sha"):
            self.assertNotIn(forbidden, unit)
        self.assertFalse(manifest.get("production_qualified", False))
        self.assertEqual(j.digests(self.ws, j.PRESERVED), self.before)


if __name__ == "__main__":
    unittest.main()
