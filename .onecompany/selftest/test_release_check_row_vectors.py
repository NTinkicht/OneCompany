"""OC-P0-18 verification vectors: environment, CI-red and provider-down refusals (docs/verification/OC-P0-18.md).

Every vector starts from the passing evidence of ``ReleaseEvidenceTests.good`` (positive control) and must
produce exactly one finding.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / ".onecompany" / "selftest"))

import release_check as rc  # noqa: E402
import test_release_check as trc  # noqa: E402


class RowVectors(unittest.TestCase):
    def setUp(self):
        self.base = trc.ReleaseEvidenceTests()
        self.base.NOW = trc.ReleaseEvidenceTests.NOW

    def findings(self, mutate=None):
        return self.base.findings(mutate)

    def test_positive_control(self):
        self.assertEqual(self.findings(), [])
        for environment in ("staging", "test"):
            self.assertEqual(self.findings(lambda d, e=environment: d.update(environment=e)), [])

    def test_only_exact_staging_or_test_is_accepted(self):
        for value in ("production", "prod", "Production", "PRODUCTION", " production", "staging ", "Staging", "live",
                      "", None, 1, True, ["staging"], {"name": "staging"}):
            self.assertEqual(self.findings(lambda d, v=value: d.update(environment=v)),
                             ["ENVIRONMENT_NOT_STAGING_OR_TEST"], repr(value))
        self.assertEqual(self.findings(lambda d: d.pop("environment")), ["ENVIRONMENT_NOT_STAGING_OR_TEST"])

    def test_ci_must_be_exactly_success(self):
        for value in ("failure", "cancelled", "neutral", "skipped", "timed_out", "action_required", "Success",
                      " success", "", None, True, ["success"]):
            self.assertEqual(self.findings(lambda d, v=value: d["ci"].update(conclusion=v)), ["CI_NOT_GREEN"], repr(value))
        self.assertEqual(self.findings(lambda d: d.pop("ci")).count("CI_NOT_GREEN"), 1)

    def test_provider_must_be_exactly_up(self):
        for value in ("down", "degraded", "unknown", "Up", " up", "", None, True):
            self.assertEqual(self.findings(lambda d, v=value: d["provider"].update(status=v)),
                             ["PROVIDER_NOT_HEALTHY"], repr(value))
        self.assertEqual(self.findings(lambda d: d.pop("provider")), ["PROVIDER_NOT_HEALTHY", "SIGNAL_TIME_INVALID"])

    def test_red_ci_and_provider_down_together_report_both(self):
        def mutate(d):
            d["ci"]["conclusion"] = "failure"
            d["provider"]["status"] = "down"
        self.assertEqual(self.findings(mutate), ["CI_NOT_GREEN", "PROVIDER_NOT_HEALTHY"])

    def test_cli_exits_nonzero_for_production_and_zero_for_staging(self):
        def run(environment):
            data = self.base.good()
            data["environment"] = environment
            tmp = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, tmp, True)
            path = tmp / "evidence.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "release-check", "--json", "--evidence",
                                   str(path), "--now", "2026-11-14T12:00:00Z"], capture_output=True, text=True, check=False)
            return proc.returncode, json.loads(proc.stdout)
        self.assertEqual(run("staging"), (0, {"findings": [], "ready": True}))
        self.assertEqual(run("production"), (1, {"findings": ["ENVIRONMENT_NOT_STAGING_OR_TEST"], "ready": False}))


if __name__ == "__main__":
    unittest.main()
