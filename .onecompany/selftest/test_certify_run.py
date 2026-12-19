"""OC-P1-13 slices 2-3 (#798, #814): certify-run measures real scenarios and never over-claims."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import certify_check as cc  # noqa: E402
import certify_run as cr  # noqa: E402

REV = "a" * 40


@unittest.skipUnless(cr.APP.is_file(), "source-only disposable demo not installed")
class CertifyRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = cr.build_manifest(REV, "independent-reviewer", ["writer-one"])

    def test_all_run_scenarios_really_pass_with_distinct_evidence(self):
        entries = {s["id"]: s for s in self.manifest["scenarios"]}
        self.assertEqual(sorted(entries), ["adopt-existing", "create-fresh", "failure-stale-head"])
        for entry in entries.values():
            self.assertEqual((entry["result"], entry["error_rate"], entry["revision"]), ("pass", 0.0, REV))
            self.assertRegex(entry["evidence_sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(entry["p95_ms"], 0)
        self.assertEqual(len({e["evidence_sha256"] for e in entries.values()}), 3)

    def test_certify_check_stays_no_go_with_the_unrun_scenarios_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(self.manifest))
            data = cc.load(path)
            self.assertEqual(len(data["scenarios"]), 3)
            done = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "certify-check", str(path)],
                                  capture_output=True, text=True)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(done.stdout.count("MISSING"), 4)
        self.assertNotIn("FAILED", done.stdout)  # positive control: the three real scenarios raise no finding

    def test_a_misbehaving_step_fails_the_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "onecompany.py"
            fake.write_text("import sys\nsys.exit(0)\n")  # every command 'succeeds', so refusals are not refused
            entry = cr.run_scenario("create-fresh", REV, cli=fake)
        self.assertEqual(entry["result"], "fail")
        self.assertGreater(entry["error_rate"], 0)
        self.assertNotEqual(entry["evidence_sha256"], next(
            s for s in self.manifest["scenarios"] if s["id"] == "create-fresh")["evidence_sha256"])

    def test_intake_runs_on_the_presented_target_and_selects_the_scenario_path(self):
        # Positive control: the real manifest passes with Create for create-fresh and Adopt for adopt-existing.
        # Expecting the other path must fail the scenario, so the intake check really reads the selected path.
        swapped = {"create-fresh": "adopt", "adopt-existing": "create"}
        original = dict(cr.INTAKE_PATH)
        try:
            cr.INTAKE_PATH.update(swapped)
            for scenario in swapped:
                entry = cr.run_scenario(scenario, REV)
                self.assertEqual(entry["result"], "fail", scenario)
                self.assertEqual(entry["error_rate"], round(1 / 7, 6), scenario)  # only the intake step (of 7) misbehaved
        finally:
            cr.INTAKE_PATH.update(original)

    def test_intake_that_damages_the_existing_project_fails_adopt_existing(self):
        # Finding on #799: the existing files must be snapshotted before the first CLI call. A wrapper runs the
        # real CLI, then rewrites (or deletes) README.md right after the intake call only; every other step
        # behaves for real, so only the preservation step (1 of 7) may fail. Positive control: the unwrapped
        # real run of adopt-existing passes (test_all_run_scenarios_really_pass_with_distinct_evidence).
        for mode in ("rewrite", "delete"):
            with tempfile.TemporaryDirectory() as tmp:
                wrapper = Path(tmp) / "onecompany.py"
                wrapper.write_text(
                    "import subprocess, sys\nfrom pathlib import Path\n"
                    f"done = subprocess.run([sys.executable, {str(cr.CLI)!r}, *sys.argv[1:]])\n"
                    "args = sys.argv[1:]\n"
                    "if args[0] == 'brief' and args[args.index('--save-to') + 1].endswith('intake.json'):\n"
                    "    readme = Path(args[args.index('--target') + 1]) / 'README.md'\n"
                    f"    readme.unlink() if {mode!r} == 'delete' else readme.write_text('clobbered')\n"
                    "sys.exit(done.returncode)\n")
                entry = cr.run_scenario("adopt-existing", REV, cli=wrapper)
            self.assertEqual(entry["result"], "fail", mode)
            self.assertEqual(entry["error_rate"], round(1 / 7, 6), mode)

    def test_stale_head_is_refused_and_a_wrongly_accepting_bind_fails_the_scenario(self):
        entry = next(s for s in self.manifest["scenarios"] if s["id"] == "failure-stale-head")
        self.assertEqual((entry["result"], entry["error_rate"], entry["ac_ids"]), ("pass", 0.0, ["AC-CERT-STALE"]))
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            cr.run_scenario("failure-stale-head", REV, evidence_dir=evidence)
            steps = json.loads((evidence / "failure-stale-head.evidence.json").read_text())["steps"]
        by = {s["step"]: s for s in steps}
        self.assertEqual((by["stale-head-refused"]["exit"], by["stale-head-refused"]["fact"]), (2, True))
        self.assertEqual(by["runtime-ready-with-evidence"]["exit"], 0)  # positive control at the true head
        # A bind that accepts the stale head (it rewrites the stale --head to the workspace's real head) must fail.
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = Path(tmp) / "onecompany.py"
            wrapper.write_text(
                "import subprocess, sys\n"
                "args = sys.argv[1:]\n"
                "if args[0] == 'runtime-bind' and '--out' in args and args[args.index('--out') + 1].endswith('stale.json'):\n"
                "    ws = args[args.index('--workspace') + 1]\n"
                "    real = subprocess.run(['git', '-C', ws, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()\n"
                "    args[args.index('--head') + 1] = real\n"
                f"sys.exit(subprocess.run([sys.executable, {str(cr.CLI)!r}, *args]).returncode)\n")
            bad = cr.run_scenario("failure-stale-head", REV, cli=wrapper)
        self.assertEqual(bad["result"], "fail")
        self.assertEqual(bad["error_rate"], round(1 / 8, 6))  # only the stale-head step (of 8) misbehaved

    def test_evidence_artifact_is_persisted_and_hashed(self):
        import hashlib, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            entry = cr.run_scenario("create-fresh", REV, evidence_dir=Path(tmp))
            artifact = Path(tmp) / "create-fresh.evidence.json"
            self.assertTrue(artifact.is_file())
            self.assertEqual(hashlib.sha256(artifact.read_bytes()).hexdigest(), entry["evidence_sha256"])
            data = json.loads(artifact.read_text())
            self.assertTrue(data["raw"] and all("stdout_sha256" in r for r in data["raw"]))
            with self.assertRaises(FileExistsError):  # exclusive create: never overwrite retained evidence
                cr.run_scenario("create-fresh", REV, evidence_dir=Path(tmp))

    def test_p95_and_cli_refusals(self):
        self.assertEqual(cr.p95([]), 0)
        self.assertEqual(cr.p95([1.2] * 19 + [900.0]), 2)
        self.assertEqual(cr.p95([float(n) for n in range(1, 101)]), 95)
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "certify_run.py"), *a],
                                        capture_output=True, text=True)
        self.assertEqual(run("--certifier", "x", "--author", "y", "--revision", "zz").returncode, 2)
        self.assertEqual(run("--author", "y").returncode, 2)

    def test_revision_must_be_the_clean_head_actually_executed(self):
        head = cr.head_revision()
        with self.assertRaises(ValueError):
            cr.verified_revision("0" * 40)  # well-formed but not the code being run
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "certify_run.py"), "--certifier", "x",
                               "--author", "y", "--revision", "0" * 40], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("is not this checkout's HEAD", done.stderr)
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True).stdout.strip()
        if not dirty:  # positive control: HEAD of a clean tree is accepted
            self.assertEqual(cr.verified_revision(head), head)
            self.assertEqual(cr.verified_revision(None), head)


if __name__ == "__main__":
    unittest.main()
