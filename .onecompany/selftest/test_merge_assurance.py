from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import merge

HEAD = "a" * 40
BASE = "b" * 40


class MergeAssuranceTests(unittest.TestCase):
    def gate(self) -> dict:
        return {
            "verdict": "PASS — MERGE_READY",
            "stale": False,
            "work_unit": "WU900",
            "material_authors": ["implementer-example"],
            "reviewer_actor": "codex",
            "reviewer_login": "review-bot",
            "review_id": 42,
            "evidence": ["review://exact-head"],
            "scope_verified": True,
            "sha": HEAD,
            "base_sha": BASE,
        }

    def active_lease(self) -> dict:
        return {
            "id": "L-WU900",
            "role": "implementation",
            "actor": "implementer-example",
            "work_unit": "WU900",
            "branch": "wu-900",
            "pr": 1,
            "start_head": HEAD,
            "status": "active",
        }

    def coordination(self) -> dict:
        gate = self.gate()
        return {
            "active_leases": [self.active_lease()],
            "material_authors": ["implementer-example"],
            "current_gate": gate,
            "gates_by_pr": {1: gate},
            "integrity_conflicts": [],
            "rejected_claims": [],
            "current_actor_eligibility": {},
        }

    def state(self) -> dict:
        gate = self.gate()
        return {
            "open_blockers": [],
            "human_decision_required": False,
            "active_leases": [],
            "active_streams": [
                {
                    "pr": 1,
                    "work_unit": "WU900",
                    "gate": gate,
                    "material_authors": ["implementer-example"],
                    "open_blockers": [],
                    "human_decision_required": False,
                }
            ],
        }

    def queue(self) -> dict:
        return {
            "work_units": [
                {
                    "id": "WU900",
                    "pr": 1,
                    "branch": "wu-900",
                    "write_scope": ["**/*"],
                }
            ]
        }

    def live(self) -> dict:
        return {
            "state": "OPEN",
            "isDraft": False,
            "headRefOid": HEAD,
            "baseRefOid": BASE,
            "baseRefName": "main",
        }

    def packet(self) -> dict:
        return {
            "status": "merge_ready",
            "work_unit": "WU900",
            "candidate_sha": HEAD,
            "material_authors": ["implementer-example"],
        }

    def common(self, stack: ExitStack, state: dict, run_side_effect=None) -> None:
        config = {
            "project": {"repository": "owner/repo", "default_branch": "main"},
            "autonomy": {"level": "L2"},
            "safety": {"emergency_stop": False},
        }
        governance = {
            "control_plane": {
                "fail_closed_if_diff_unavailable": True,
                "human_merge_required": False,
                "protected_paths": [],
                "always_human_paths": [],
            }
        }
        base_context = {
            "config": config,
            "governance": governance,
            "ledger": {"enabled": False},
            "queue": self.queue(),
        }

        def fake_load(path: Path):
            name = Path(path).name
            if name == "config.json":
                return config
            if name == "state.json":
                return state
            if name == "queue.json":
                return self.queue()
            raise AssertionError(f"unexpected load_json: {path}")

        if run_side_effect is None:
            def run_side_effect(command, cwd=None):
                stdout = BASE + "\n" if command == ["git", "rev-parse", "HEAD"] else ""
                return subprocess.CompletedProcess(
                    command, 0, stdout=stdout, stderr=""
                )

        stack.enter_context(patch.object(merge, "emergency_stop_active", return_value=False))
        stack.enter_context(patch.object(merge, "command_exists", return_value=True))
        stack.enter_context(patch.object(merge, "run", side_effect=run_side_effect))
        stack.enter_context(patch.object(merge, "load_json", side_effect=fake_load))
        stack.enter_context(
            patch.object(
                merge,
                "_base_control_context",
                return_value=(base_context, []),
            )
        )
        stack.enter_context(
            patch.object(merge, "_automation_policy_drift_errors", return_value=[])
        )
        stack.enter_context(
            patch.object(merge, "github_repo_from_remote", return_value="owner/repo")
        )
        stack.enter_context(
            patch.object(
                merge,
                "protected_default_branch_context",
                return_value=(
                    {"default_branch": "main", "tip": "c" * 40, "trusted_ref": BASE},
                    [],
                ),
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "strict_merge_platform_enforcement",
                return_value=True,
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "trusted_required_check_specs",
                return_value=(
                    [{
                        "name": "validate",
                        "app_slug": "github-actions",
                        "workflow_path": ".github/workflows/onecompany-validate.yml",
                    }],
                    None,
                ),
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "_platform_authors",
                return_value=({"implementer-example"}, []),
            )
        )
        stack.enter_context(
            patch.object(merge, "changed_files", return_value=(["src/change.py"], None))
        )
        stack.enter_context(patch.object(merge, "ledger_enabled", return_value=False))
        stack.enter_context(patch.object(merge, "scope_errors", return_value=[]))
        stack.enter_context(patch.object(merge, "live_pr", return_value=(self.live(), None)))
        stack.enter_context(
            patch.object(merge, "evaluate_required_checks", return_value=(True, [], []))
        )
        stack.enter_context(
            patch.object(merge, "coordination_view", return_value=self.coordination())
        )
        stack.enter_context(
            patch.object(
                merge,
                "_final_coordination_check",
                return_value=([self.active_lease()], []),
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "append_coordination_event",
                return_value={"event_id": "event-test"},
            )
        )
        stack.enter_context(patch.object(merge, "save_json"))
        stack.enter_context(
            patch.object(
                merge,
                "_verify_reviewer",
                return_value=(
                    {
                        "actor_id": "codex",
                        "login": "review-bot",
                        "authorities": ["code_review"],
                    },
                    [],
                ),
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "_trusted_executor_surface_errors",
                return_value=[],
            )
        )
        stack.enter_context(
            patch.object(
                merge,
                "authorize_current_principal",
                return_value=(
                    {
                        "actor_id": "human-owner",
                        "login": "Owner",
                        "authorities": ["merge_execution", "protected_merge", "root"],
                        "policy_provenance": {"source": "base"},
                    },
                    [],
                ),
            )
        )

    def test_assurance_packet_with_duplicate_keys_is_refused(self):
        import tempfile

        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            packet = Path(tmp) / "packet.json"
            packet.write_text('{"verdict": "FAIL", "verdict": "PASS"}', encoding="utf-8")
            loaded, name, error = merge._load_assurance_packet(str(packet))
            self.assertIsNone(loaded)
            self.assertIsNone(name)
            self.assertIn("duplicate key", error)
            packet.write_text('{"verdict": "PASS", "nested": {"a": 1, "a": 2}}', encoding="utf-8")
            self.assertIn("duplicate key", merge._load_assurance_packet(str(packet))[2])
            packet.write_text('{"verdict": "PASS"}', encoding="utf-8")
            loaded, name, error = merge._load_assurance_packet(str(packet))
            self.assertIsNone(error)
            self.assertEqual(loaded, {"verdict": "PASS"})

    def test_merge_refuses_without_assurance_packet(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            run_mock = merge.run
            stack.enter_context(
                patch.object(sys, "argv", ["merge.py", "--actor", "Owner", "--pr", "1"])
            )
            result = merge.main()
        self.assertEqual(result, 2)
        self.assertEqual(run_mock.call_count, 1)

    def test_spoofed_human_owner_label_cannot_replace_authenticated_principal(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            stack.enter_context(
                patch.object(
                    merge,
                    "authorize_current_principal",
                    return_value=(
                        {
                            "actor_id": "worker",
                            "login": "worker-login",
                            "authorities": ["merge_execution"],
                            "policy_provenance": {"source": "base"},
                        },
                        [],
                    ),
                )
            )
            stack.enter_context(
                patch.object(
                    sys,
                    "argv",
                    ["merge.py", "--actor", "human-owner", "--pr", "1"],
                )
            )
            result = merge.main()
        self.assertEqual(result, 2)

    def test_untrusted_executor_surface_is_rejected(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            stack.enter_context(
                patch.object(
                    merge,
                    "_trusted_executor_surface_errors",
                    return_value=["tracked merge-executor files are modified"],
                )
            )
            stack.enter_context(patch.object(sys, "argv", ["merge.py", "--pr", "1"]))
            self.assertEqual(merge.main(), 2)


    def test_executor_surface_rejects_untracked_code(self):
        def fake_run(command, cwd=None):
            if command == ["git", "rev-parse", "HEAD"]:
                return subprocess.CompletedProcess(command, 0, stdout=BASE + "\n", stderr="")
            if command in (
                ["git", "diff", "--quiet", "--"],
                ["git", "diff", "--cached", "--quiet", "--"],
            ):
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            if command == ["git", "ls-files", "--others", "--exclude-standard"]:
                return subprocess.CompletedProcess(
                    command, 0, stdout="scripts/json.py\n", stderr=""
                )
            if command == [
                "git", "ls-files", "--others", "--ignored", "--exclude-standard"
            ]:
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            raise AssertionError(f"unexpected command: {command}")

        with (
            patch.object(merge, "_isolated_runtime_ok", return_value=True),
            patch.object(merge, "run", side_effect=fake_run),
        ):
            errors = merge._trusted_executor_surface_errors(BASE, None)
        self.assertTrue(any("untracked files" in error for error in errors))

    def test_unverified_gate_reviewer_blocks_merge(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            stack.enter_context(
                patch.object(merge, "_verify_reviewer", return_value=(None, ["stale review"]))
            )
            stack.enter_context(patch.object(sys, "argv", ["merge.py", "--pr", "1"]))
            result = merge.main()
        self.assertEqual(result, 2)

    def test_candidate_policy_drift_blocks_automated_merge(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            stack.enter_context(
                patch.object(
                    merge,
                    "_automation_policy_drift_errors",
                    return_value=["candidate changes .onecompany/ledger.json"],
                )
            )
            stack.enter_context(patch.object(sys, "argv", ["merge.py", "--pr", "1"]))
            result = merge.main()
        self.assertEqual(result, 2)

    def test_unverified_assurance_refuses_before_merge_mutation(self):
        state = self.state()
        with ExitStack() as stack:
            self.common(stack, state)
            run_mock = merge.run
            stack.enter_context(
                patch.object(
                    merge,
                    "_load_assurance_packet",
                    return_value=(self.packet(), "packet.json", None),
                )
            )
            stack.enter_context(patch.object(merge, "validate_structure", return_value=([], [])))
            stack.enter_context(
                patch.object(
                    merge,
                    "verify_trusted_packet",
                    return_value=({"verdict": "UNVERIFIED"}, ["artifact failed"]),
                )
            )
            stack.enter_context(
                patch.object(
                    sys,
                    "argv",
                    [
                        "merge.py",
                        "--actor",
                        "Owner",
                        "--pr",
                        "1",
                        "--assurance-packet",
                        "packet.json",
                    ],
                )
            )
            result = merge.main()
        self.assertEqual(result, 2)
        self.assertEqual(run_mock.call_count, 1)

    def test_pass_attestation_allows_exact_head_merge_with_platform_principal(self):
        state = self.state()

        def fake_run(command, cwd=None):
            if command[:3] == ["gh", "auth", "status"]:
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            if command[:4] == ["gh", "api", "--method", "PUT"]:
                return subprocess.CompletedProcess(
                    command,
                    0,
                    stdout=json.dumps({"merged": True, "sha": "c" * 40}),
                    stderr="",
                )
            raise AssertionError(f"unexpected command: {command}")

        attestation = {
            "verdict": "PASS",
            "policy_revision": "quality:q;required-checks:r;identity:i",
            "head_sha": HEAD,
            "base_sha": BASE,
            "review": {"review_id": 42, "reviewer_login": "review-bot"},
        }
        with ExitStack() as stack:
            self.common(stack, state, run_side_effect=fake_run)
            run_mock = merge.run
            stack.enter_context(
                patch.object(
                    merge,
                    "_load_assurance_packet",
                    return_value=(self.packet(), "packet.json", None),
                )
            )
            stack.enter_context(patch.object(merge, "validate_structure", return_value=([], [])))
            stack.enter_context(
                patch.object(merge, "verify_trusted_packet", return_value=(attestation, []))
            )
            stack.enter_context(
                patch.object(
                    sys,
                    "argv",
                    [
                        "merge.py",
                        "--actor",
                        "Owner",
                        "--pr",
                        "1",
                        "--assurance-packet",
                        "packet.json",
                    ],
                )
            )
            result = merge.main()
        self.assertEqual(result, 0)
        self.assertEqual(run_mock.call_count, 2)
        self.assertEqual(state["last_merge"]["approved_head"], HEAD)
        self.assertEqual(state["last_merge"]["approved_base"], BASE)
        self.assertEqual(state["last_merge"]["actor"], "human-owner")
        self.assertEqual(state["last_merge"]["platform_login"], "Owner")
        self.assertEqual(len(state["last_merge"]["assurance_attestation_sha256"]), 64)

    # OC-P0-06 exact-revision vectors. Each one starts from the same fixture as
    # the positive control above (which merges) and changes exactly one input.
    def run_main_with(self, *overrides) -> tuple[int, str, list[list[str]]]:
        state = self.state()

        def fake_run(command, cwd=None):
            if command[:3] == ["gh", "auth", "status"]:
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            if command[:4] == ["gh", "api", "--method", "PUT"]:
                return subprocess.CompletedProcess(
                    command, 0, stdout=json.dumps({"merged": True, "sha": "c" * 40}), stderr=""
                )
            raise AssertionError(f"unexpected command: {command}")

        attestation = {
            "verdict": "PASS",
            "policy_revision": "quality:q;required-checks:r;identity:i",
            "head_sha": HEAD,
            "base_sha": BASE,
            "review": {"review_id": 42, "reviewer_login": "review-bot"},
        }
        out = io.StringIO()
        with ExitStack() as stack:
            self.common(stack, state, run_side_effect=fake_run)
            run_mock = merge.run
            stack.enter_context(
                patch.object(
                    merge,
                    "_load_assurance_packet",
                    return_value=(self.packet(), "packet.json", None),
                )
            )
            stack.enter_context(patch.object(merge, "validate_structure", return_value=([], [])))
            stack.enter_context(
                patch.object(merge, "verify_trusted_packet", return_value=(attestation, []))
            )
            for name, value in overrides:
                stack.enter_context(patch.object(merge, name, return_value=value))
            stack.enter_context(
                patch.object(
                    sys,
                    "argv",
                    ["merge.py", "--actor", "Owner", "--pr", "1", "--assurance-packet", "packet.json"],
                )
            )
            stack.enter_context(redirect_stdout(out))
            result = merge.main()
        return result, out.getvalue(), [call.args[0] for call in run_mock.call_args_list]

    def merge_puts(self, commands: list[list[str]]) -> list[list[str]]:
        return [c for c in commands if c[:4] == ["gh", "api", "--method", "PUT"]]

    def assert_refused_without_merge(self, overrides, fragment: str) -> None:
        result, output, commands = self.run_main_with(*overrides)
        self.assertEqual(result, 2, output)
        self.assertIn(f"REFUSED: {fragment}", output)
        self.assertEqual(self.merge_puts(commands), [], "a refused merge must not issue the merge PUT")

    def test_positive_control_merges_through_run_main_with(self):
        result, output, commands = self.run_main_with()
        self.assertEqual(result, 0, output)
        self.assertEqual(len(self.merge_puts(commands)), 1)
        self.assertIn(f"sha={HEAD}", self.merge_puts(commands)[0])

    def test_stale_approval_after_new_push_refuses_before_merge(self):
        live = dict(self.live(), headRefOid="d" * 40)
        self.assert_refused_without_merge(
            [("live_pr", (live, None))],
            f"expected-head mismatch; approved={HEAD} live={'d' * 40}",
        )

    def test_branch_behind_base_drift_refuses_before_merge(self):
        live = dict(self.live(), baseRefOid="e" * 40)
        self.assert_refused_without_merge(
            [("live_pr", (live, None))],
            f"base drift invalidated gate; reviewed_base={BASE} live_base={'e' * 40}",
        )

    def test_failed_required_ci_at_approved_head_refuses_before_merge(self):
        self.assert_refused_without_merge(
            [("evaluate_required_checks", (False, ["required check validate is failure"], []))],
            "required check validate is failure",
        )

    def test_untrusted_reviewer_refuses_before_merge(self):
        self.assert_refused_without_merge(
            [("_verify_reviewer", (None, ["review author is not a trusted reviewer"]))],
            "gate reviewer is not currently platform-authorized: "
            "review author is not a trusted reviewer",
        )

    def test_reviewer_identity_not_matching_gate_login_refuses_before_merge(self):
        identity = {"actor_id": "codex", "login": "someone-else", "authorities": ["code_review"]}
        self.assert_refused_without_merge(
            [("_verify_reviewer", (identity, []))],
            "gate login does not match platform-derived reviewer identity",
        )

    def test_off_scope_diff_refuses_before_merge(self):
        self.assert_refused_without_merge(
            [("scope_errors", ["off-scope path: secrets/token.txt"])],
            "off-scope path: secrets/token.txt",
        )

    def test_missing_platform_enforcement_refuses_before_merge(self):
        self.assert_refused_without_merge(
            [("strict_merge_platform_enforcement", False)],
            "PLATFORM_ENFORCEMENT_BLOCKED",
        )


if __name__ == "__main__":
    unittest.main()
