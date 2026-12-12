"""OC-P0-10 (#796): an out-of-band emergency stop freezes the write gates end to end.

These tests export the real stop signal (environment value or sentinel file)
and run the actual entry points. ``emergency_stop_active`` is never mocked, so
a gate that stopped consulting the signal would fail here. Each refusal has a
positive control in which the same input without the stop gets past the stop
check, so the refusal is attributable to the stop alone.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import dispatch

CLEAR = {"ONECOMPANY_EMERGENCY_STOP": "", "ONECOMPANY_EMERGENCY_STOP_FILE": ""}
GATE_ARGS = ["gate", "--review-id", "1", "--sha", "a" * 40,
             "--verdict", "PASS — MERGE_READY", "--pr", "1"]
GATE_STOP = "external emergency stop is active; binding gates are frozen"
MERGE_STOP = "external emergency stop is active; autonomous merge is frozen"


def run_cli(args: list[str], **env: str) -> subprocess.CompletedProcess:
    full = {**os.environ, **CLEAR, **env}
    return subprocess.run(
        [sys.executable, str(ROOT / "onecompany.py"), *args],
        cwd=ROOT, env=full, capture_output=True, text=True, timeout=120,
    )


class CliWriteGatesHonorStop(unittest.TestCase):
    def test_gate_and_merge_refuse_under_environment_stop(self):
        done = run_cli(GATE_ARGS, ONECOMPANY_EMERGENCY_STOP="1")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(GATE_STOP, done.stdout)

    def test_gate_and_merge_refuse_under_sentinel_file_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            sentinel = Path(tmp) / "STOP"
            sentinel.write_text("incident containment\n", encoding="utf-8")
            done = run_cli(GATE_ARGS, ONECOMPANY_EMERGENCY_STOP_FILE=str(sentinel))
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn(GATE_STOP, done.stdout)

    def test_ambiguous_environment_value_also_freezes_gates(self):
        done = run_cli(GATE_ARGS, ONECOMPANY_EMERGENCY_STOP="maybe")
        self.assertEqual(done.returncode, 2)
        self.assertIn(GATE_STOP, done.stdout)

    def test_positive_control_without_stop_gets_past_the_stop_check(self):
        done = run_cli(GATE_ARGS)
        self.assertNotIn(GATE_STOP, done.stdout + done.stderr)
        # Still refused (no authenticated platform in the test run), but for a
        # different, later reason: the stop was not the cause.
        self.assertNotEqual(done.returncode, 0)


class MergeHonorsStop(unittest.TestCase):
    """merge.main is called in process: its first gate precedes any platform call."""

    def run_main(self, **env: str) -> tuple[int, str]:
        import io
        from contextlib import redirect_stdout
        import merge
        out = io.StringIO()
        with (patch.dict(os.environ, {**CLEAR, **env}),
              patch.object(sys, "argv", ["merge.py", "--pr", "1"]),
              patch.object(merge, "command_exists", return_value=False),
              redirect_stdout(out)):
            code = merge.main()
        return code, out.getvalue()

    def test_environment_and_sentinel_stop_refuse_before_any_platform_call(self):
        code, text = self.run_main(ONECOMPANY_EMERGENCY_STOP="1")
        self.assertEqual(code, 2)
        self.assertIn(MERGE_STOP, text)
        with tempfile.TemporaryDirectory() as tmp:
            sentinel = Path(tmp) / "STOP"
            sentinel.write_text("x\n", encoding="utf-8")
            code, text = self.run_main(ONECOMPANY_EMERGENCY_STOP_FILE=str(sentinel))
        self.assertEqual(code, 2)
        self.assertIn(MERGE_STOP, text)

    def test_positive_control_without_stop_reaches_the_next_check(self):
        code, text = self.run_main()
        self.assertEqual(code, 2)
        self.assertNotIn(MERGE_STOP, text)
        self.assertIn("authenticated gh CLI is required", text)


class DispatchStopMidRun(unittest.TestCase):
    ACTOR = "onecompany-local"

    def reasons(self, capability: str, unattended: bool = False) -> list[str]:
        return dispatch.resolve_dispatch(self.ACTOR, capability, unattended=unattended)["reasons"]

    def test_sentinel_created_mid_run_blocks_the_next_write_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            sentinel = Path(tmp) / "STOP"
            with patch.dict(os.environ, {**CLEAR, "ONECOMPANY_EMERGENCY_STOP_FILE": str(sentinel)}):
                before = self.reasons("implementation")
                self.assertNotIn("emergency_stop_active", before)  # positive control
                sentinel.write_text("stop now\n", encoding="utf-8")
                after = self.reasons("implementation")
                self.assertIn("emergency_stop_active", after)
                sentinel.unlink()
                self.assertNotIn("emergency_stop_active", self.reasons("implementation"))

    def test_stop_blocks_every_write_capability_and_unattended_work(self):
        with patch.dict(os.environ, {**CLEAR, "ONECOMPANY_EMERGENCY_STOP": "true"}):
            for capability in sorted(dispatch.WRITE_CAPABILITIES):
                with self.subTest(capability=capability):
                    self.assertIn("emergency_stop_active", self.reasons(capability))
            self.assertIn("emergency_stop_active", self.reasons("independent_review", unattended=True))

    def test_stop_does_not_block_attended_read_only_work(self):
        with patch.dict(os.environ, {**CLEAR, "ONECOMPANY_EMERGENCY_STOP": "true"}):
            self.assertNotIn("emergency_stop_active", self.reasons("independent_review"))


if __name__ == "__main__":
    unittest.main()
