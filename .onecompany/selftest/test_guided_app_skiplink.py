import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import guided_app  # noqa: E402
from design_tokens_check import contrast  # noqa: E402


def rule(page: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\{([^}]*)\}", page)
    assert match, f"no CSS rule for {selector}"
    return match.group(1)


class SkipLinkTests(unittest.TestCase):
    def test_focused_skip_link_uses_the_contrast_gated_pair(self):
        for rtl in (False, True):
            page = guided_app.render(rtl=rtl)
            focus = rule(page, ".skip:focus")
            self.assertIn("background:var(--action-bg)", focus)
            self.assertIn("color:var(--action-fg)", focus)
            self.assertIn("outline:3px solid var(--focus)", focus)
            self.assertIn("inset-inline-start:8px", focus)  # logical property keeps RTL correct
            self.assertNotIn("left:", focus)

    def test_resting_skip_link_stays_offscreen_and_target_is_focusable(self):
        page = guided_app.render()
        self.assertIn("inset-inline-start:-999px", rule(page, ".skip"))
        self.assertIn('<main id="main" tabindex="-1">', page)
        self.assertIn('href="#main"', page)
        self.assertEqual(rule(page, "main:focus"), "outline:none")

    def test_forced_colors_has_a_skip_link_rule(self):
        forced = guided_app.render().split("@media (forced-colors:active)")[1]
        self.assertIn(".skip:focus{background:Canvas;color:LinkText}", forced)

    def test_the_pair_the_skip_link_relies_on_is_contrast_gated(self):
        # The page refuses tokens whose action-label pair fails; prove the pair really is checked.
        import json
        data = json.loads(guided_app.TOKENS.read_text(encoding="utf-8"))
        for theme in ("light", "dark"):
            pair = {p["name"]: p for p in data["themes"][theme]["pairs"]}["action-label"]
            self.assertGreaterEqual(contrast(pair["fg"], pair["bg"]), 4.5)
        data["themes"]["light"]["pairs"] = [
            dict(p, fg=p["bg"]) if p["name"] == "action-label" else p for p in data["themes"]["light"]["pairs"]]
        with self.assertRaisesRegex(ValueError, "accessibility gate failed"):
            guided_app.render(tokens=data)


if __name__ == "__main__":
    unittest.main()
