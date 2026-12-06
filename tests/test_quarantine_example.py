import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUARANTINE = ROOT / "examples" / "quarantine.json"
RUN = ROOT / "examples" / "quarantine-run.json"
DOC = ROOT / "docs" / "QUARANTINE-CHECK.md"
TEST = "tests.test_sync.test_retry_window"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "quarantine-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(quarantine, results, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        q, r = Path(tmp) / "q.json", Path(tmp) / "r.json"
        q.write_text(json.dumps(quarantine), encoding="utf-8")
        r.write_text(json.dumps(results), encoding="utf-8")
        return run(str(q), str(r), *extra)


def load():
    return (json.loads(QUARANTINE.read_text(encoding="utf-8")), json.loads(RUN.read_text(encoding="utf-8")))


class QuarantineExampleTests(unittest.TestCase):
    def test_example_passes_with_one_quarantined(self):
        r = run(str(QUARANTINE), str(RUN))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 quarantined (never counted as passes)", r.stdout)

    def test_stale_entry_fails(self):
        q, res = load()
        res["results"][TEST] = "pass"
        r = run_mutated(q, res)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"STALE_ENTRY {TEST}", r.stdout)

    def test_missing_fails(self):
        q, res = load()
        del res["results"][TEST]
        r = run_mutated(q, res)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"MISSING {TEST}", r.stdout)

    def test_unregistered_skip_fails(self):
        q, res = load()
        res["results"]["tests.test_auth.test_login"] = "skip"
        r = run_mutated(q, res)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNREGISTERED_SKIP tests.test_auth.test_login", r.stdout)

    def test_json_output(self):
        r = run(str(QUARANTINE), str(RUN), "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["quarantined"], [TEST])
        self.assertEqual(data["stale_entry"] + data["missing"] + data["unregistered_skip"], [])

    def test_malformed_is_unable_to_verify(self):
        q, res = load()
        q["quarantined"][0]["reason"] = " "
        self.assertEqual(run_mutated(q, res).returncode, 2)
        q, res = load()
        q["quarantined"].append(dict(q["quarantined"][0]))
        self.assertEqual(run_mutated(q, res).returncode, 2)
        q, res = load()
        res["results"][TEST] = "bogus"
        self.assertEqual(run_mutated(q, res).returncode, 2)

    def test_doc_names_every_line_and_outcome(self):
        doc = DOC.read_text(encoding="utf-8")
        for token in ("STALE_ENTRY", "MISSING", "UNREGISTERED_SKIP", "pass", "fail", "error", "skip", "--json"):
            self.assertIn(f"`{token}", doc)


if __name__ == "__main__":
    unittest.main()
