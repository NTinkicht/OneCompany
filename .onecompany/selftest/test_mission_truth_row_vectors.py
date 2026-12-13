"""OC-P0-17 row vectors: no success is reported that live GitHub data does not prove.

Every refusal vector is paired with a positive control that differs only in the
one field under test (see docs/verification/OC-P0-17.md).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import mission_truth as mt  # noqa: E402

A, B = "a" * 40, "b" * 40
NOW = dt.datetime(2026, 11, 3, 12, 0, tzinfo=dt.timezone.utc)
CACHED = "2026-11-03T11:00:00+00:00"
FRESH = "2026-11-03T11:55:00+00:00"
GOOD_PR = {"merged": True, "head_sha": A, "merge_sha": B}


def wu(wid="WU-1", **kw):
    base = {"id": wid, "claimed_state": "MERGED", "head_sha": A, "merge_sha": B,
            "cached_at": CACHED, "priority": 1, "risk": "LOW"}
    base.update(kw)
    return base


def project(cache, prs, at=FRESH, max_age=900):
    return mt.project_work_units(cache, {"observed_at": at, "prs": prs}, NOW, max_age)


def state(cache, prs, **kw):
    return {r["id"]: r["state"] for r in project(cache, prs, **kw)["work_units"]}


class MissionTruthRowVectors(unittest.TestCase):
    def test_positive_control_verifies(self):
        out = project([wu()], {"WU-1": GOOD_PR})
        self.assertEqual(out["work_units"][0]["state"], "VERIFIED_MERGED")
        self.assertTrue(out["all_verified"])
        self.assertEqual(out["next_action"], "NONE")

    def test_live_merged_must_be_exactly_true(self):
        for merged in ("true", "True", 1, "yes", None, [], {}):
            pr = dict(GOOD_PR, merged=merged)
            self.assertEqual(state([wu()], {"WU-1": pr})["WU-1"], "DRIFT", repr(merged))

    def test_cached_sha_must_be_a_full_lowercase_sha_on_both_sides(self):
        bad = ("", None, "a" * 39, "A" * 40, "g" * 40, " " + "a" * 39, 123)
        for value in bad:
            self.assertNotEqual(state([wu(head_sha=value)],
                                      {"WU-1": dict(GOOD_PR, head_sha=value)})["WU-1"],
                                "VERIFIED_MERGED", repr(value))
            self.assertNotEqual(state([wu(merge_sha=value)],
                                      {"WU-1": dict(GOOD_PR, merge_sha=value)})["WU-1"],
                                "VERIFIED_MERGED", repr(value))
        self.assertEqual(state([wu()], {"WU-1": GOOD_PR})["WU-1"], "VERIFIED_MERGED")

    def test_live_pr_must_be_a_mapping_keyed_by_this_wu(self):
        for prs in ({"WU-2": GOOD_PR}, {"WU-1": [GOOD_PR]}, {"WU-1": "merged"}, {"WU-1": None}):
            self.assertEqual(state([wu()], prs)["WU-1"], "UNABLE_TO_VERIFY", repr(prs))
        self.assertEqual(state([wu()], {"WU-1": GOOD_PR})["WU-1"], "VERIFIED_MERGED")

    def test_a_non_mapping_live_prs_field_is_unable_to_verify(self):
        for prs in ([GOOD_PR], "x", None):
            out = mt.project_work_units([wu()], {"observed_at": FRESH, "prs": prs}, NOW, 900)
            self.assertEqual(out["work_units"][0]["state"], "UNABLE_TO_VERIFY", repr(prs))
            self.assertFalse(out["all_verified"])

    def test_cached_open_claim_is_never_promoted_by_live_merge(self):
        # The projection only confirms a cached MERGED claim; a live merge never turns
        # an OPEN or BLOCKED claim into success.
        for claim in ("OPEN", "IN_PROGRESS", "READY", None):
            out = project([wu(claimed_state=claim)], {"WU-1": GOOD_PR})
            self.assertNotEqual(out["work_units"][0]["state"], "VERIFIED_MERGED", repr(claim))
            self.assertFalse(out["all_verified"])

    def test_merged_claim_state_must_match_exactly(self):
        for claim in ("merged", "Merged", " MERGED", "MERGED ", True):
            out = project([wu(claimed_state=claim)], {"WU-1": GOOD_PR})
            self.assertNotEqual(out["work_units"][0]["state"], "VERIFIED_MERGED", repr(claim))

    def test_blockers_stay_visible_on_a_verified_row(self):
        row = project([wu(blockers=["#9", "#3"])], {"WU-1": GOOD_PR})["work_units"][0]
        self.assertEqual(row["blockers"], ["#3", "#9"])

    def test_staleness_of_one_snapshot_downgrades_every_merged_row(self):
        cache = [wu("WU-1"), wu("WU-2")]
        prs = {"WU-1": GOOD_PR, "WU-2": GOOD_PR}
        fresh = state(cache, prs)
        self.assertEqual(set(fresh.values()), {"VERIFIED_MERGED"})
        stale = state(cache, prs, at="2026-11-03T09:00:00+00:00")
        self.assertEqual(set(stale.values()), {"UNABLE_TO_VERIFY"})
        self.assertFalse(project(cache, prs, at="2026-11-03T09:00:00+00:00")["all_verified"])

    def test_one_drifted_row_blocks_all_verified_and_orders_next_action(self):
        cache = [wu("WU-1", priority=1), wu("WU-2", priority=5)]
        prs = {"WU-1": GOOD_PR, "WU-2": dict(GOOD_PR, merged=False)}
        out = project(cache, prs)
        self.assertFalse(out["all_verified"])
        self.assertEqual([r["id"] for r in out["work_units"]], ["WU-2", "WU-1"])
        self.assertEqual(out["next_action"], "RECONCILE_CACHE_WITH_GITHUB")

    def test_snapshot_age_boundary_is_inclusive_and_one_second_over_fails(self):
        edge = (NOW - dt.timedelta(seconds=900)).isoformat()
        over = (NOW - dt.timedelta(seconds=901)).isoformat()
        self.assertEqual(state([wu(cached_at=CACHED)], {"WU-1": GOOD_PR}, at=edge)["WU-1"],
                         "VERIFIED_MERGED")
        self.assertEqual(state([wu(cached_at=CACHED)], {"WU-1": GOOD_PR}, at=over)["WU-1"],
                         "UNABLE_TO_VERIFY")

    def test_non_positive_or_non_integer_max_age_never_verifies(self):
        for age in (0, -1, 900.0, True, "900", None):
            self.assertEqual(state([wu()], {"WU-1": GOOD_PR}, max_age=age)["WU-1"],
                             "UNABLE_TO_VERIFY", repr(age))

    def test_output_never_invents_authority_or_actor_availability(self):
        out = project([wu()], {"WU-1": GOOD_PR})
        self.assertEqual(set(out), {"schema", "work_units", "all_verified", "next_action",
                                    "authority_granted"})
        self.assertEqual(set(out["work_units"][0]),
                         {"id", "state", "priority", "risk", "blockers", "findings", "next_action"})
        self.assertIs(out["authority_granted"], False)

    def test_projection_is_pure_and_does_not_mutate_inputs(self):
        cache = [wu()]
        live = {"observed_at": FRESH, "prs": {"WU-1": dict(GOOD_PR)}}
        before = json.dumps([cache, live], sort_keys=True)
        mt.project_work_units(cache, live, NOW, 900)
        self.assertEqual(json.dumps([cache, live], sort_keys=True), before)

    def test_cli_fails_closed_on_missing_inputs_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            c, l = d / "c.json", d / "l.json"
            c.write_text(json.dumps([wu()]))
            l.write_text("{}")
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "onecompany.py"),
                                             "mission-truth", *a], capture_output=True, text=True,
                                            cwd=ROOT)
            ok = run("--cache", str(c), "--live", str(l))
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(json.loads(ok.stdout)["work_units"][0]["state"], "UNABLE_TO_VERIFY")
            for args in (("--cache", str(c), "--live", str(d / "missing.json")),
                         ("--cache", str(d / "missing.json"), "--live", str(l))):
                bad = run(*args)
                self.assertEqual(bad.returncode, 2)
                self.assertIn("MISSION_TRUTH_INPUT_REJECTED", bad.stderr)
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["c.json", "l.json"])


if __name__ == "__main__":
    unittest.main()
