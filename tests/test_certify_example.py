import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import certify_check  # noqa: E402

EXAMPLE = ROOT / "examples" / "certify-manifest.json"
DOC = ROOT / "docs" / "CERTIFY-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "certify-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(manifest):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "m.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return run(str(path))


class CertifyExampleTests(unittest.TestCase):
    def test_example_is_go(self):
        r = run(str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GO (7 scenarios)", r.stdout)

    def test_example_mutations_are_rejected_proving_the_check_reads_it(self):
        manifest = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        manifest["scenarios"][0]["result"] = "fail"
        manifest["certifier"] = manifest["authors"][0]
        r = run_mutated(manifest)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NO-GO", r.stdout)
        self.assertIn("FAILED create-fresh", r.stdout)
        self.assertIn(f"INDEPENDENCE {manifest['authors'][0]}", r.stdout)

    def test_malformed_manifest_is_unable_to_verify(self):
        manifest = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        manifest["revision"] = "short"
        self.assertEqual(run_mutated(manifest).returncode, 2)

    def test_doc_names_every_scenario_label_and_budget(self):
        doc = DOC.read_text(encoding="utf-8")
        self.assertGreaterEqual(len(certify_check.SCENARIOS), 7)
        for scenario in certify_check.SCENARIOS:
            self.assertIn(f"`{scenario}`", doc)
        for label in certify_check.LABELS:
            self.assertIn(f"`{label.upper()}`", doc)
        self.assertIn(str(certify_check.MAX_ERROR_RATE), doc)
        self.assertIn(str(certify_check.MAX_P95_MS), doc)
        self.assertEqual(len(re.findall(r"^\| `[A-Z_]+` \|", doc, re.M)), len(certify_check.LABELS))


if __name__ == "__main__":
    unittest.main()
