import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "graph-report.json"
DOC = ROOT / "docs" / "PRODUCT-GRAPH.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "graph-check", *args],
                          capture_output=True, text=True, timeout=60)


class GraphExampleTests(unittest.TestCase):
    def test_example_is_clean_and_has_a_critical_path(self):
        r = run(str(EXAMPLE), "--forecast", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["critical_path"], ["WU-1", "WU-2"])
        slack = {row["id"]: row["slack"] for row in out["forecast"]["work_units"]}
        self.assertEqual(slack, {"WU-1": 0, "WU-2": 0, "WU-3": 2})

    def test_example_mutations_are_rejected_proving_the_check_reads_it(self):
        report = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        report["change_base"] = "2" * 40
        for n in report["nodes"]:
            if n["id"] == "WU-1":
                del n["test"]
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            r = run(str(path))
        self.assertEqual(r.returncode, 1)
        self.assertIn("STALE_CHANGE", r.stdout)
        self.assertIn("UNRECONCILED_DONE WU-1", r.stdout)

    def test_doc_names_every_problem_code_the_check_can_emit(self):
        source = (ROOT / "scripts" / "graph_check.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'problems\.append\(f"([A-Z_]+) ', source))
        self.assertGreaterEqual(len(codes), 8)
        doc = DOC.read_text(encoding="utf-8")
        for code in sorted(codes):
            self.assertIn(f"`{code}`", doc)


if __name__ == "__main__":
    unittest.main()
