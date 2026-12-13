"""OC-P0-08 (#800): execution-profile ranking never creates routing eligibility.

``router.execution_profile_order`` is advisory metadata: it may only reorder actors
that already passed every hard filter (capability, readiness, outage, zero-spend
budget, dispatch, capacity and authorship). Every case drives the real
``router.main()`` with injected control documents, so the CLI decision is pinned.
"""
from __future__ import annotations

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import router  # noqa: E402

IMPLEMENTATION = ["implementation"]
REVIEW = ["code_review"]


def actor(actor_id: str, capabilities: list[str], cost_class: str = "INCLUDED_SUBSCRIPTION") -> dict:
    return {
        "id": actor_id,
        "enabled": True,
        "configured": True,
        "capabilities": capabilities,
        "cost_class": cost_class,
        "may_independently_gate_own_material_authorship": False,
    }


def readiness(actor_id: str, capabilities: list[str], **extra) -> dict:
    record = {
        "actor_id": actor_id,
        "setup_state": "ready",
        "verified_capabilities": capabilities,
        "temporarily_unavailable_capabilities": [],
        "repository_access": {"read": True, "write": True, "review": True, "merge": False},
    }
    record.update(extra)
    return record


def profile(actor_id: str, role: str, tier: str, cost_class: str = "INCLUDED_SUBSCRIPTION") -> dict:
    return {
        "actor_id": actor_id,
        "roles": [role],
        "tiers": {role: tier},
        "preferred_complexity": [tier],
        "cost_class": cost_class,
    }


def documents(actors: list[dict], records: list[dict], capabilities: list[str], profiles: list[dict]) -> dict:
    return {
        "actors.json": {"actors": actors},
        "readiness.json": {"actors": records},
        # Routing preference puts actors in declaration order: the first actor is
        # preferred unless an execution profile reorders eligible actors.
        "routing.json": {
            "preference_by_capability": {
                capability: [item["id"] for item in actors] for capability in capabilities
            }
        },
        "dispatch.json": {
            "actors": [
                {
                    "actor_id": item["id"],
                    "mechanisms": [
                        {
                            "id": "interactive",
                            "configured": True,
                            "unattended": False,
                            "capabilities": capabilities,
                        }
                    ],
                }
                for item in actors
            ]
        },
        "budget.json": {
            "cost_classes": {
                "allowed": ["INCLUDED_SUBSCRIPTION", "FREE_ALLOWANCE", "HUMAN"],
                "conditionally_allowed": ["METERED_ALLOWED"],
                "forbidden": ["UNKNOWN_COST"],
            }
        },
        "execution-profiles.json": {"profiles": profiles},
    }


HEAVY_HINT = ["--execution-role", "implementation", "--complexity", "heavy"]


class RouterExecutionProfileTests(unittest.TestCase):
    def route(self, docs: dict, argv: list[str], view: dict | None = None) -> tuple[int, dict]:
        output = StringIO()
        with (
            mock.patch.object(router, "load_json", side_effect=lambda path: docs[Path(path).name]),
            mock.patch.object(
                router,
                "coordination_view",
                return_value=view or {"active_leases": [], "material_authors": []},
            ),
            mock.patch.object(router, "implementation_availability", return_value=(1, [])),
            mock.patch.object(sys, "argv", ["router.py", *argv]),
            redirect_stdout(output),
        ):
            rc = router.main()
        return rc, json.loads(output.getvalue())

    def rejected(self, payload: dict) -> dict[str, list[str]]:
        return {item["actor"]: item["reasons"] for item in payload["rejected"]}

    def two_implementers(self, **heavy_extra) -> dict:
        # "light" is preferred by routing.json; "heavy" fits a heavy task better.
        return documents(
            [actor("light", IMPLEMENTATION), actor("heavy", IMPLEMENTATION)],
            [readiness("light", IMPLEMENTATION), readiness("heavy", IMPLEMENTATION, **heavy_extra)],
            IMPLEMENTATION,
            [profile("light", "implementation", "light"), profile("heavy", "implementation", "heavy")],
        )

    def test_role_without_complexity_is_refused(self):
        rc, payload = self.route(self.two_implementers(), ["--capability", "implementation", "--execution-role", "implementation"])

        self.assertEqual(rc, 2)
        self.assertEqual(payload["status"], "BLOCKED_INVALID_EXECUTION_PROFILE_REQUEST")
        self.assertIn("must be supplied together", payload["error"])
        self.assertEqual(payload["eligible"], [])

    def test_complexity_without_role_is_refused(self):
        rc, payload = self.route(self.two_implementers(), ["--capability", "implementation", "--complexity", "heavy"])

        self.assertEqual(rc, 2)
        self.assertEqual(payload["status"], "BLOCKED_INVALID_EXECUTION_PROFILE_REQUEST")
        self.assertEqual(payload["eligible"], [])

    def test_empty_role_is_refused_not_treated_as_absent(self):
        rc, payload = self.route(
            self.two_implementers(),
            ["--capability", "implementation", "--execution-role", "", "--complexity", "heavy"],
        )

        self.assertEqual(rc, 2)
        self.assertEqual(payload["status"], "BLOCKED_INVALID_EXECUTION_PROFILE_REQUEST")

    def test_without_hint_routing_preference_decides(self):
        rc, payload = self.route(self.two_implementers(), ["--capability", "implementation"])

        self.assertEqual(rc, 0)
        self.assertEqual(payload["proposed_actor"], "light")
        self.assertIsNone(payload["eligible"][0]["execution_profile_rank"])

    def test_hint_reorders_actors_that_already_passed_hard_filters(self):
        rc, payload = self.route(self.two_implementers(), ["--capability", "implementation", *HEAVY_HINT])

        self.assertEqual(rc, 0)
        self.assertEqual(payload["status"], "ROUTE_READY")
        self.assertEqual([item["actor"] for item in payload["eligible"]], ["heavy", "light"])
        self.assertEqual(payload["eligible"][0]["execution_profile_rank"], 0)
        self.assertEqual(payload["execution_role"], "implementation")
        self.assertEqual(payload["complexity"], "heavy")

    def test_top_ranked_profile_cannot_override_a_live_outage(self):
        docs = self.two_implementers(temporarily_unavailable_capabilities=["implementation"])

        rc, payload = self.route(docs, ["--capability", "implementation", *HEAVY_HINT])

        self.assertEqual(rc, 0)
        self.assertEqual(payload["proposed_actor"], "light")
        self.assertEqual([item["actor"] for item in payload["eligible"]], ["light"])
        self.assertIn("temporarily_unavailable:implementation", self.rejected(payload)["heavy"])

    def test_top_ranked_profile_cannot_override_the_zero_spend_budget(self):
        docs = documents(
            [actor("light", IMPLEMENTATION), actor("heavy", IMPLEMENTATION, cost_class="METERED_ALLOWED")],
            [readiness("light", IMPLEMENTATION), readiness("heavy", IMPLEMENTATION)],
            IMPLEMENTATION,
            # The profile claims an included cost class; the actor registry wins.
            [profile("light", "implementation", "light"), profile("heavy", "implementation", "heavy")],
        )

        rc, payload = self.route(docs, ["--capability", "implementation", *HEAVY_HINT])

        self.assertEqual(rc, 0)
        self.assertEqual(payload["proposed_actor"], "light")
        self.assertIn("forbidden_by_budget", self.rejected(payload)["heavy"])

    def test_only_ranked_actor_rejected_leaves_no_route(self):
        docs = documents(
            [actor("heavy", IMPLEMENTATION)],
            [readiness("heavy", IMPLEMENTATION, setup_state="blocked")],
            IMPLEMENTATION,
            [profile("heavy", "implementation", "heavy")],
        )

        rc, payload = self.route(docs, ["--capability", "implementation", *HEAVY_HINT])

        self.assertEqual(rc, 2)
        self.assertEqual(payload["status"], "BLOCKED_NO_ELIGIBLE_ROUTE")
        self.assertIsNone(payload["proposed_actor"])
        self.assertIn("setup_state:blocked", self.rejected(payload)["heavy"])

    def test_top_ranked_profile_cannot_override_reviewer_independence(self):
        docs = documents(
            [actor("reviewer", REVIEW), actor("author", REVIEW)],
            [readiness("reviewer", REVIEW), readiness("author", REVIEW)],
            REVIEW,
            [profile("reviewer", "review", "light"), profile("author", "review", "heavy")],
        )
        view = {
            "active_leases": [{"id": "l1", "role": "implementation", "actor": "author"}],
            "material_authors": ["author"],
        }

        rc, payload = self.route(
            docs,
            ["--capability", "code_review", "--execution-role", "review", "--complexity", "heavy"],
            view,
        )

        self.assertEqual(rc, 0)
        self.assertEqual(payload["proposed_actor"], "reviewer")
        self.assertIn("material_author_conflict", self.rejected(payload)["author"])

    def test_profile_with_disallowed_cost_class_earns_no_rank(self):
        docs = documents(
            [actor("light", IMPLEMENTATION), actor("heavy", IMPLEMENTATION)],
            [readiness("light", IMPLEMENTATION), readiness("heavy", IMPLEMENTATION)],
            IMPLEMENTATION,
            [
                profile("light", "implementation", "light"),
                profile("heavy", "implementation", "heavy", cost_class="METERED_ALLOWED"),
            ],
        )

        rc, payload = self.route(docs, ["--capability", "implementation", *HEAVY_HINT])

        self.assertEqual(rc, 0)
        ranks = {item["actor"]: item["execution_profile_rank"] for item in payload["eligible"]}
        self.assertEqual(ranks, {"light": 0, "heavy": None})
        self.assertEqual(payload["proposed_actor"], "light")


if __name__ == "__main__":
    unittest.main()
