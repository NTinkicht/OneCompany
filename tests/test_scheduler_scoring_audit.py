"""OC-P0-03 re-audit: capacity, risk and scoring factors of the scheduler.

Pins the per-factor arithmetic of ``planning_lib.base_priority_score`` (the
#425/#427 scoring changes), risk serialization and the implementation WIP
limit, each with a positive control so a refusal is shown to come from the
guard under test.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from planning_lib import (  # noqa: E402
    base_priority_score,
    by_id,
    implementation_admission_violations,
    rank_work,
    select_parallel_set,
    work_units_conflict,
)


def planning(serialize_critical: bool = True, slots: int = 3, weights: dict | None = None) -> dict:
    parallel = {
        "enabled": True,
        "max_concurrent_implementation_streams": slots,
        "require_write_scope_for_parallel": True,
    }
    if serialize_critical:
        parallel["critical_risk_default"] = "serialize"
    return {
        "parallel_execution": parallel,
        "prioritization": {"weights": weights or {"business_value": 1, "time_criticality": 1, "risk_reduction": 1, "dependency_unlock": 1}},
    }


def wu(id, scope, inputs=None, size=1, confidence=1.0, risk="LOW", parallelism="auto", priority=1):
    item = {
        "id": id, "title": id, "status": "READY", "priority": priority, "dependencies": [],
        "risk_class": risk, "write_scope": scope, "resource_locks": [], "parallelism": parallelism,
        "estimate": {"job_size": size, "confidence": confidence, "unit": "relative_points"},
    }
    if inputs is not None:
        item["priority_inputs"] = inputs
    return item


class ScoringFactorTests(unittest.TestCase):
    def test_risk_reduction_alone_drives_score_through_its_weight(self):
        item = wu("WU-R", ["a"], inputs={"risk_reduction": 6})
        self.assertAlmostEqual(base_priority_score(item, planning()), 6.0)
        heavy = planning(weights={"business_value": 1, "time_criticality": 1, "risk_reduction": 3, "dependency_unlock": 1})
        self.assertAlmostEqual(base_priority_score(item, heavy), 18.0)

    def test_dependency_unlock_alone_drives_score_through_its_weight(self):
        item = wu("WU-D", ["a"], inputs={"dependency_unlock": 4})
        self.assertAlmostEqual(base_priority_score(item, planning()), 4.0)
        zero = planning(weights={"business_value": 1, "time_criticality": 1, "risk_reduction": 1, "dependency_unlock": 0})
        self.assertAlmostEqual(base_priority_score(item, zero), 0.0)

    def test_higher_dependency_unlock_ranks_first_all_else_equal(self):
        low = wu("WU-A", ["a"], inputs={"business_value": 5, "dependency_unlock": 1})
        high = wu("WU-B", ["b"], inputs={"business_value": 5, "dependency_unlock": 8})
        self.assertEqual([i["id"] for i in rank_work([low, high], planning())], ["WU-B", "WU-A"])

    def test_percent_confidence_is_normalised_and_clamped(self):
        inputs = {"business_value": 10}
        self.assertAlmostEqual(base_priority_score(wu("P", ["a"], inputs, confidence=50), planning()), 5.0)
        self.assertAlmostEqual(base_priority_score(wu("F", ["a"], inputs, confidence=0.5), planning()), 5.0)
        self.assertAlmostEqual(base_priority_score(wu("N", ["a"], inputs, confidence=-3), planning()), 0.0)
        self.assertAlmostEqual(base_priority_score(wu("O", ["a"], inputs, confidence=250), planning()), 10.0)

    def test_negative_and_invalid_inputs_contribute_nothing(self):
        item = wu("WU-X", ["a"], inputs={"business_value": -50, "time_criticality": "high", "risk_reduction": None, "dependency_unlock": 2})
        self.assertAlmostEqual(base_priority_score(item, planning()), 2.0)

    def test_invalid_weight_falls_back_to_default(self):
        item = wu("WU-W", ["a"], inputs={"risk_reduction": 3})
        bad = planning(weights={"risk_reduction": "x"})
        self.assertAlmostEqual(base_priority_score(item, bad), 3.0)

    def test_job_size_is_floored_and_invalid_size_is_one(self):
        inputs = {"business_value": 1}
        self.assertAlmostEqual(base_priority_score(wu("Z", ["a"], inputs, size=0), planning()), 10.0)
        self.assertAlmostEqual(base_priority_score(wu("I", ["a"], inputs, size="big"), planning()), 1.0)

    def test_missing_priority_inputs_falls_back_to_declared_priority(self):
        self.assertAlmostEqual(base_priority_score(wu("L", ["a"], priority=7), planning()), 7.0)


class RiskSerializationTests(unittest.TestCase):
    def test_critical_risk_is_serialized_under_serialize_policy(self):
        a = wu("WU-A", ["src/a/**"], risk="CRITICAL")
        b = wu("WU-B", ["src/b/**"])
        conflict, reasons = work_units_conflict(a, b, planning(), by_id([a, b]))
        self.assertTrue(conflict)
        self.assertEqual(reasons, ["critical_risk_serialized"])

    def test_critical_risk_runs_in_parallel_without_serialize_policy(self):
        a = wu("WU-A", ["src/a/**"], risk="CRITICAL")
        b = wu("WU-B", ["src/b/**"])
        self.assertEqual(work_units_conflict(a, b, planning(serialize_critical=False), by_id([a, b])), (False, []))

    def test_critical_unit_is_not_selected_beside_another_unit(self):
        a = wu("WU-A", ["src/a/**"], inputs={"business_value": 9}, risk="CRITICAL")
        b = wu("WU-B", ["src/b/**"], inputs={"business_value": 1})
        result = select_parallel_set([a, b], planning())
        self.assertEqual([i["id"] for i in result["selected"]], ["WU-A"])
        self.assertIn("WU-A:critical_risk_serialized", next(x for x in result["blocked"] if x["id"] == "WU-B")["reasons"])
        control = select_parallel_set([a, b], planning(serialize_critical=False))
        self.assertEqual([i["id"] for i in control["selected"]], ["WU-A", "WU-B"])

    def test_serial_parallelism_blocks_parallel_selection(self):
        a = wu("WU-A", ["src/a/**"], parallelism="serial")
        b = wu("WU-B", ["src/b/**"])
        conflict, reasons = work_units_conflict(a, b, planning(), by_id([a, b]))
        self.assertTrue(conflict)
        self.assertEqual(reasons, ["serial_policy"])
        b_auto = wu("WU-A", ["src/a/**"])
        self.assertFalse(work_units_conflict(b_auto, b, planning(), by_id([b_auto, b]))[0])


class CapacityAdmissionTests(unittest.TestCase):
    def lease(self, n, work_unit, actor="codex"):
        return {"id": f"L{n}", "work_unit": work_unit, "role": "implementation", "actor": actor}

    def test_wip_limit_reached_at_limit_and_not_below(self):
        units = [wu(f"WU-{i}", [f"src/{i}/**"]) for i in range(4)]
        work_map = by_id(units)
        plan = planning(slots=2)
        below = implementation_admission_violations(units[3], [self.lease(1, "WU-0")], plan, work_map)
        self.assertEqual(below, [])
        at = implementation_admission_violations(units[3], [self.lease(1, "WU-0"), self.lease(2, "WU-1")], plan, work_map)
        self.assertEqual(at, [{"reason": "implementation_wip_limit_reached", "limit": 2, "active": 2}])

    def test_non_implementation_leases_do_not_consume_wip(self):
        units = [wu("WU-0", ["src/0/**"]), wu("WU-1", ["src/1/**"])]
        review = {"id": "R1", "work_unit": "WU-0", "role": "review", "actor": "claude"}
        self.assertEqual(implementation_admission_violations(units[1], [review], planning(slots=1), by_id(units)), [])

    def test_actor_capacity_is_enforced_per_actor(self):
        units = [wu(f"WU-{i}", [f"src/{i}/**"]) for i in range(3)]
        leases = [self.lease(1, "WU-0", actor="codex")]
        work_map = by_id(units)
        same = implementation_admission_violations(units[2], leases, planning(), work_map, actor="codex", actor_limit=1)
        self.assertEqual([v["reason"] for v in same], ["actor_implementation_capacity_reached"])
        other = implementation_admission_violations(units[2], leases, planning(), work_map, actor="claude", actor_limit=1)
        self.assertEqual(other, [])


if __name__ == "__main__":
    unittest.main()
