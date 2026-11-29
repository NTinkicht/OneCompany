"""Keep docs/GUIDED-APP.md in step with scripts/guided_app.py (OC-P1-12 slice, #663)."""
import argparse
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import guided_app  # noqa: E402

DOC = ROOT / "docs" / "GUIDED-APP.md"
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


def parser_flags() -> set[str]:
    """Collect the real argparse flags by running main() against a capturing parser."""
    captured: list[argparse.ArgumentParser] = []
    original = argparse.ArgumentParser.parse_args

    def spy(self, *args, **kwargs):
        captured.append(self)
        raise SystemExit(0)

    with mock.patch.object(argparse.ArgumentParser, "parse_args", spy):
        try:
            guided_app.main([])
        except SystemExit:
            pass
    assert original and captured, "guided_app.main did not build a parser"
    return {opt for action in captured[0]._actions for opt in action.option_strings if opt.startswith("--") and opt != "--help"}


class GuidedAppDocsTests(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_every_cli_flag_is_documented(self):
        flags = parser_flags()
        self.assertGreaterEqual(len(flags), 12)  # sanity: the real parser was inspected
        self.assertEqual(sorted(f for f in flags if f"`{f}" not in self.text), [])

    def test_removing_a_flag_from_the_doc_is_detected(self):
        flags = parser_flags()
        stripped = self.text.replace("`--onboard`", "").replace("`--onboard ", "")
        self.assertEqual([f for f in flags if f"`{f}" not in stripped], ["--onboard"])

    def test_every_screen_and_its_command_is_registered(self):
        registry = (ROOT / "onecompany.py").read_text(encoding="utf-8")
        body = registry.split("COMMANDS = {", 1)[1].split("\n}\n", 1)[0]
        for _key, title, _blurb, command in guided_app.SCREENS:
            self.assertIn(title, self.text)
            self.assertIn(f'"{command}":', body, command)

    def test_producing_commands_exist_in_the_repository(self):
        for script in ("local_preview_evidence.py", "mission_truth.py"):
            self.assertIn(f"scripts/{script}", self.text)
            self.assertTrue((ROOT / "scripts" / script).is_file())
        for command in ("onboard --json", "journey --json", "brief-status", "team --declare", "ac-coverage --json"):
            self.assertIn(f"python onecompany.py {command}", self.text)

    def test_honesty_rules_are_stated(self):
        for phrase in ("No screen ever says \"complete\"", "cannot be combined", "literal loopback address", "re-reads the input files on every request"):
            self.assertIn(phrase, self.text)

    def test_relative_links_resolve(self):
        for target in LINK.findall(self.text):
            if "://" in target:
                continue
            self.assertTrue((DOC.parent / target.split("#", 1)[0]).is_file(), target)


if __name__ == "__main__":
    unittest.main()
