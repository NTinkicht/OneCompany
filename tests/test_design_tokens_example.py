import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "design-tokens.json"
DOC = ROOT / "docs" / "DESIGN-TOKENS-CHECK.md"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "design-tokens-check", *args],
                          capture_output=True, text=True, timeout=60)


def run_mutated(data):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "t.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return run("--tokens", str(p))


def load():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class DesignTokensExampleTests(unittest.TestCase):
    def test_example_passes(self):
        r = run("--tokens", str(EXAMPLE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("design-tokens: ok", r.stdout)
        self.assertEqual(r.stdout.count(":1 (>="), 6)

    def test_json_output(self):
        r = run("--tokens", str(EXAMPLE), "--json")
        out = json.loads(r.stdout)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["pairs"]), 6)

    def test_low_contrast_fails_as_documented(self):
        data = load()
        data["themes"]["light"]["pairs"][0]["fg"] = "#DDDDDD"
        r = run_mutated(data)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("PROBLEM light/text-on-surface: contrast 1.36 < 4.5", r.stdout)

    def test_missing_rtl_fails(self):
        data = load()
        data["dir_support"] = ["ltr"]
        self.assertEqual(run_mutated(data).returncode, 1)

    def test_missing_focus_pair_fails(self):
        data = load()
        data["themes"]["dark"]["pairs"] = data["themes"]["dark"]["pairs"][:2]
        r = run_mutated(data)
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing focus-ring pair", r.stdout)

    def test_unreadable_file_is_two(self):
        self.assertEqual(run("--tokens", str(ROOT / "examples" / "nope.json")).returncode, 2)

    def test_duplicate_key_is_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.json"
            p.write_text('{"version": 1, "version": 2}', encoding="utf-8")
            self.assertEqual(run("--tokens", str(p)).returncode, 2)

    def test_doc_names_example_and_is_linked(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("examples/design-tokens.json", text)
        self.assertIn("DESIGN-TOKENS-CHECK.md", (ROOT / "docs" / "INDEX.md").read_text(encoding="utf-8"))
        self.assertIn("DESIGN-TOKENS-CHECK.md", (ROOT / "docs" / "EXAMPLES.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
