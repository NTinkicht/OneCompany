"""#760: guided-app --serve --interactive revises the saved Product Brief and previews the change with `brief-diff`."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_guided_app_approval as base  # noqa: E402
from test_guided_app_approval import ANSWERS, GOOD, ROOT, guided_app  # noqa: E402


class ReviseTests(base.Harness):
    def revise(self, **over):
        fields = {**ANSWERS, **over}
        return self.req("POST", "/brief/revise", self.form({k: v for k, v in fields.items() if v is not None}))

    def test_revise_control_only_after_a_save_and_never_in_read_only_mode(self):
        self.assertNotIn("/brief/revise", self.req("GET")[2])
        status, _, text = self.revise()
        self.assertEqual((status, "REFUSED" in text), (422, True))
        self.save_brief()
        self.assertIn('action="/brief/revise"', self.req("GET")[2])
        static = guided_app.build_page(None, None, None)
        self.assertNotIn("/brief/revise", static)

    def test_revision_shows_the_cli_diff_and_replaces_the_current_draft(self):
        self.save_brief()
        before = self.brief_path.read_text(encoding="utf-8")
        copy = self.brief_path.parent / "before.json"
        copy.write_text(before, encoding="utf-8")
        status, headers, _ = self.revise(problem="<b>Setup</b> is slow & costly")
        self.assertEqual((status, headers["location"]), (303, "/"))
        after = self.brief_path.read_text(encoding="utf-8")
        self.assertNotEqual(before, after)
        cli = json.loads(subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "brief-diff", "--json", str(copy), str(self.brief_path)],
                                        cwd=ROOT, check=True, capture_output=True, text=True).stdout)
        self.assertEqual([c["field"] for c in cli["changed_fields"]], ["problem"])
        page = self.req("GET")[2]
        self.assertIn("what changed", page)
        self.assertIn("problem: Keep track of small tasks -&gt; ", page)  # the CLI before/after, escaped
        self.assertIn("&lt;b&gt;Setup&lt;/b&gt; is slow &amp; costly", page)  # escaped, never raw markup
        self.assertNotIn("<b>Setup</b>", page)
        self.assertIn("approval is always explicit", page.lower())  # still only a draft; no approval wording added
        self.assertNotIn("complete", page.lower())

    def test_unchanged_revision_is_accepted_and_reports_no_change(self):
        self.save_brief()
        self.assertEqual(self.revise()[0], 303)
        self.assertIn("No answers changed.", self.req("GET")[2])

    def test_long_answers_keep_both_sides_of_the_change_visible(self):
        self.save_brief()
        self.assertEqual(self.revise(problem="P" * 300)[0], 303)
        self.assertEqual(self.revise(problem="Q" * 300)[0], 303)
        page = self.req("GET")[2]
        line = re.search(r"<li>(problem: [^<]*)</li>", page).group(1)
        self.assertIn("P", line.split(" -&gt; ")[0])
        self.assertIn("Q", line.split(" -&gt; ")[1])
        self.assertIn("…", line)
        self.assertLessEqual(len(line.replace("&gt;", ">")), guided_app.MAX_DETAIL_CHARS)

    def test_null_optional_answer_prefills_empty_not_the_word_none(self):
        form = guided_app.revise_form("t", {**ANSWERS, "constraints": None}, [])
        self.assertIn("></textarea>", re.search(r'<textarea name="constraints".*?</textarea>', form, re.S).group(0))
        self.assertNotIn(">None<", form)

    def test_refused_revision_leaves_the_previous_draft_current(self):
        self.save_brief()
        before = self.brief_path.read_text(encoding="utf-8")
        files = sorted(p.name for p in self.brief_path.parent.iterdir())
        status, _, text = self.revise(audience="")
        self.assertEqual(status, 422)
        self.assertIn("REFUSED", text)
        self.assertEqual(self.brief_path.read_text(encoding="utf-8"), before)
        self.assertEqual(sorted(p.name for p in self.brief_path.parent.iterdir()), files)  # no half-written revision left
        self.assertNotIn("what changed", self.req("GET")[2])

    def test_failing_diff_or_status_leaves_the_previous_draft_current(self):
        self.save_brief()
        before = self.brief_path.read_text(encoding="utf-8")
        for name in ("run_brief_diff", "run_brief_status"):
            with mock.patch.object(guided_app, name, side_effect=ValueError("boom")):
                self.assertEqual(self.revise(problem="Changed")[0], 422)
            self.assertEqual(self.brief_path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.revise(problem="Changed")[0], 303)  # positive control: the same revision works unmocked

    def test_preview_ticket_from_before_a_revision_is_refused_at_confirm(self):
        self.save_brief()
        _, _, page = self.preview()
        self.assertEqual(self.revise(outcome="Running in two days")[0], 303)
        status, _, text = self.confirm(page)
        self.assertEqual(status, 422)
        self.assertIn("REFUSED", text)
        self.assertEqual(json.loads(self.queue.read_text())["work_units"], [])

    def test_a_new_preview_after_a_revision_can_be_confirmed(self):
        self.save_brief()
        self.assertEqual(self.revise(outcome="Running in two days")[0], 303)
        self.assertEqual(self.confirm(self.preview()[2])[0], 200)
        self.assertEqual([w["id"] for w in json.loads(self.queue.read_text())["work_units"]], [GOOD["wu_id"]])

    def test_same_refusals_as_the_other_forms_run_nothing(self):
        self.save_brief()
        with mock.patch.object(guided_app, "run_brief") as run:
            cases = {
                "bad token": (self.req("POST", "/brief/revise", self.form(ANSWERS, csrf="x" * 43))[0], 403),
                "bad host": (self.req("POST", "/brief/revise", self.form(ANSWERS), host="evil.example:80")[0], 403),
                "bad origin": (self.req("POST", "/brief/revise", self.form(ANSWERS), headers={"Origin": "http://evil.example"})[0], 403),
                "wrong type": (self.req("POST", "/brief/revise", self.form(ANSWERS), headers={"Content-Type": "application/json"})[0], 415),
                "duplicate": (self.req("POST", "/brief/revise", self.form(ANSWERS) + b"&audience=x")[0], 400),
                "retarget": (self.revise(target="/tmp")[0], 400),
                "repository": (self.revise(repository="a/b")[0], 400),
            }
            for name, (got, want) in cases.items():
                self.assertEqual(got, want, name)
            run.assert_not_called()

    def test_get_and_put_are_not_a_write_path(self):
        self.save_brief()
        self.assertEqual(self.req("GET", "/brief/revise")[0], 404)
        self.assertEqual(self.req("PUT", "/brief/revise")[0], 405)


class ReadOnlyTests(base.Harness):
    interactive = False

    def test_read_only_server_refuses_revise(self):
        self.assertEqual(self.req("POST", "/brief/revise", self.form(ANSWERS, csrf="x"))[0], 405)


if __name__ == "__main__":
    unittest.main()
