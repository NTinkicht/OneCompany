"""#749: guided-app --serve --interactive admits one owner-confirmed WU through the existing `approve-brief` command."""

from __future__ import annotations

import http.client
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import guided_app  # noqa: E402

FORM = "application/x-www-form-urlencoded"
ANSWERS = {"audience": "Families", "problem": "Keep track of small tasks", "outcome": "See a local checklist",
           "first_feature": "Add and finish a checklist item", "constraints": "No personal data"}
HEAD, BASE = "a" * 40, "b" * 40
GOOD = {"wu_id": "WU-APP-001", "head": HEAD, "base": BASE, "planning_ref": "EPIC-9", "write_scope": "src/**\ntests/**"}


class Harness(unittest.TestCase):
    interactive = True

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = Path(self.tmp.name) / "proj"
        (self.target / ".onecompany").mkdir(parents=True)
        self.queue = self.target / ".onecompany" / "queue.json"
        self.portfolio = self.target / ".onecompany" / "portfolio.json"
        self.queue.write_text(json.dumps({"schema_version": "1.1", "work_units": []}))
        self.portfolio.write_text(json.dumps({"entities": [{"id": "EPIC-9"}], "links": []}))
        self.server = guided_app.make_server("127.0.0.1", 0, interactive=self.interactive)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        match = re.search(r'name="csrf" value="([^"]+)"', self.req("GET")[2])
        self.token = match.group(1) if match else ""

    def req(self, method, path="/", body=b"", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=90)
        try:
            h = {"Host": host or f"127.0.0.1:{self.port}", "Content-Type": FORM, **(headers or {})}
            conn.request(method, path, body=body if method == "POST" else None, headers=h)
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read().decode("utf-8")
        finally:
            conn.close()

    def form(self, fields, csrf=None):
        data = {"csrf": self.token if csrf is None else csrf, **fields}
        return urllib.parse.urlencode(data).encode()

    def save_brief(self):
        """Save the brief through the page's own form; capture the private session file for tamper tests."""
        paths = []
        real = guided_app.run_brief_status

        def spy(path):
            paths.append(Path(path))
            return real(path)

        body = self.form({"target": str(self.target), "repository": "demo/proj", **ANSWERS})
        with mock.patch.object(guided_app, "run_brief_status", spy):
            status = self.req("POST", "/brief", body)[0]
        self.assertEqual(status, 303)
        self.brief_path = paths[0]

    def preview(self, **over):
        return self.req("POST", "/approve/preview", self.form({**GOOD, **over}))

    def confirm(self, preview_page, **over):
        ticket = re.search(r'name="ticket" value="([^"]+)"', preview_page).group(1)
        return self.req("POST", "/approve/confirm", self.form({"ticket": ticket, **over}))

    def state(self):
        return self.queue.read_text(), self.portfolio.read_text()


class ApprovalFlowTests(Harness):
    def test_no_approval_control_before_a_brief_is_saved(self):
        self.assertNotIn("/approve/preview", self.req("GET")[2])
        status, _, text = self.preview()
        self.assertEqual(status, 422)
        self.assertIn("REFUSED", text)
        self.assertEqual(json.loads(self.queue.read_text())["work_units"], [])

    def test_preview_writes_nothing_and_names_the_exact_work_unit(self):
        self.save_brief()
        self.assertIn("/approve/preview", self.req("GET")[2])
        before = self.state()
        status, _, page = self.preview()
        self.assertEqual(status, 200)
        self.assertIn("WU-APP-001", page)
        self.assertIn("Deliver first feature: Add and finish a checklist item", page)
        self.assertIn("/approve/confirm", page)
        self.assertEqual(self.state(), before)

    def test_confirmed_admission_matches_the_cli_for_the_same_inputs(self):
        self.save_brief()
        snapshot = Path(self.tmp.name) / "snapshot"
        shutil.copytree(self.target, snapshot)
        _, _, page = self.preview()
        status, _, done = self.confirm(page)
        self.assertEqual(status, 200)
        self.assertIn("admitted", done)
        via_app = self.state()
        self.assertEqual(len(json.loads(via_app[0])["work_units"]), 1)
        shutil.rmtree(self.target)
        shutil.copytree(snapshot, self.target)
        cli = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "approve-brief", f"--target={self.target}",
                              "--repository=demo/proj", f"--brief={self.brief_path}", f"--head={HEAD}", f"--base={BASE}",
                              "--approve-wu=WU-APP-001", "--planning-ref=EPIC-9", "--write-scope=src/**",
                              "--write-scope=tests/**", "--owner-ack"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(self.state(), via_app)

    def test_confirmation_is_one_time(self):
        self.save_brief()
        _, _, page = self.preview()
        self.assertEqual(self.confirm(page)[0], 200)
        after = self.state()
        status, _, text = self.confirm(page)
        self.assertEqual(status, 422)
        self.assertIn("no matching preview", text)
        self.assertEqual(self.state(), after)

    def test_confirm_without_a_preview_is_refused_and_a_newer_preview_replaces_the_older(self):
        self.save_brief()
        before = self.state()
        status, _, text = self.req("POST", "/approve/confirm", self.form({"ticket": "forged"}))
        self.assertEqual((status, "no matching preview" in text), (422, True))
        _, _, first = self.preview()
        _, _, second = self.preview(wu_id="WU-APP-002")
        self.assertEqual(self.confirm(first)[0], 422)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.confirm(second)[0], 200)  # positive control: the newest ticket still works
        self.assertEqual(json.loads(self.queue.read_text())["work_units"][0]["id"], "WU-APP-002")

    def test_brief_changed_since_preview_is_refused(self):
        self.save_brief()
        _, _, page = self.preview()
        before = self.state()
        data = json.loads(self.brief_path.read_text(encoding="utf-8"))
        data["answers"]["outcome"] = "Something else entirely"
        self.brief_path.write_text(json.dumps(data), encoding="utf-8")
        status, _, text = self.confirm(page)
        self.assertEqual(status, 422)
        self.assertIn("the brief changed since the preview", text)
        self.assertEqual(self.state(), before)

    def test_brief_that_is_not_ready_is_refused_with_the_cli_text(self):
        self.save_brief()
        data = json.loads(self.brief_path.read_text(encoding="utf-8"))
        data["answers"].pop("problem")
        self.brief_path.write_text(json.dumps(data), encoding="utf-8")
        before = self.state()
        status, _, text = self.preview()
        self.assertEqual(status, 422)
        self.assertIn("REFUSED", text)
        self.assertEqual(self.state(), before)

    def test_invalid_inputs_are_refused_and_a_valid_one_then_works(self):
        self.save_brief()
        before = self.state()
        bad = (dict(wu_id="nope"), dict(wu_id="WU-X --owner-ack"), dict(head="abc"), dict(base=HEAD),
               dict(planning_ref="EPIC-404"), dict(planning_ref=""), dict(write_scope=""), dict(write_scope="**"),
               dict(write_scope="../etc"), dict(write_scope="/abs"))
        for over in bad:
            status, _, text = self.preview(**over)
            self.assertEqual(status, 422, over)
            self.assertIn("REFUSED", text, over)
            self.assertEqual(self.state(), before, over)
        self.assertEqual(self.preview()[0], 200)

    def test_csrf_origin_host_and_form_shape_are_enforced_on_both_steps(self):
        self.save_brief()
        before = self.state()
        _, _, page = self.preview()
        ticket = re.search(r'name="ticket" value="([^"]+)"', page).group(1)
        confirm = self.form({"ticket": ticket})
        for path, body in (("/approve/preview", self.form(GOOD, csrf="wrong")), ("/approve/confirm", self.form({"ticket": ticket}, csrf="wrong"))):
            self.assertEqual(self.req("POST", path, body)[0], 403)
        origin = {"Origin": "http://evil.example"}
        self.assertEqual(self.req("POST", "/approve/confirm", confirm, headers=origin)[0], 403)
        self.assertEqual(self.req("POST", "/approve/confirm", confirm, host="evil.example")[0], 403)
        self.assertEqual(self.req("POST", "/approve/confirm", confirm, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.req("POST", "/approve/confirm", confirm + b"&ticket=x")[0], 400)
        self.assertEqual(self.req("POST", "/approve/confirm", confirm + b"&extra=1")[0], 400)
        self.assertEqual(self.req("POST", "/approve/preview", urllib.parse.urlencode({"csrf": self.token}).encode())[0], 400)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.req("POST", "/approve/confirm", confirm)[0], 200)  # positive control: the ticket was never spent


def mission_section(page):
    """The Mission Control screen's section of the page."""
    start = page.index('<section id="mission-control"')
    return page[start:page.index("</section>", start)]


def preview_section(page):
    """The Preview screen's section of the page."""
    start = page.index('<section id="preview"')
    return page[start:page.index("</section>", start)]


def quality_section(page):
    """The Quality screen's section of the page."""
    start = page.index('<section id="quality"')
    return page[start:page.index("</section>", start)]


def build_section(page):
    """The Build screen's section of the page (up to the next screen heading)."""
    start = page.index('<section id="build"')
    return page[start:page.index("</section>", start)]


class BuildScreenAfterAdmissionTests(Harness):
    """#758: the Build screen shows what this session admitted, never a started or finished build."""

    def test_confirmed_admission_is_shown_on_build_without_changing_its_state(self):
        self.save_brief()
        before = build_section(self.req("GET")[2])
        self.assertNotIn("Admitted:", before)
        _, _, page = self.preview()
        self.assertNotIn("Admitted:", build_section(self.req("GET")[2]))  # a preview alone admits nothing
        self.assertEqual(self.confirm(page)[0], 200)
        after = build_section(self.req("GET")[2])
        self.assertIn("Admitted: WU-APP-001: Deliver first feature: Add and finish a checklist item", after)
        self.assertIn("Not started: no worker, lease or merge was started.", after)
        state = re.compile(r'data-state="[a-z]+"')
        self.assertEqual(state.findall(after), state.findall(before))  # admission adds text, never a state
        self.assertNotIn("omplete", after)

    def test_confirmed_admission_is_shown_on_mission_control_without_changing_its_state(self):
        self.save_brief()
        before = mission_section(self.req("GET")[2])
        self.assertNotIn("Admitted this session", before)
        _, _, page = self.preview()
        self.assertNotIn("Admitted this session", mission_section(self.req("GET")[2]))  # a preview alone admits nothing
        self.assertEqual(self.confirm(page)[0], 200)
        after = mission_section(self.req("GET")[2])
        self.assertIn("Admitted this session: 1 work unit<", after)
        self.assertIn("Next: a worker must take a lease; nothing has started.", after)
        state = re.compile(r'data-state="[a-z]+"')
        self.assertEqual(state.findall(after), state.findall(before))
        self.assertNotIn("omplete", after)

    def test_confirmed_admission_is_shown_on_preview_without_changing_its_state(self):
        line = "No preview of the admitted work yet: nothing has been built."
        self.save_brief()
        before = preview_section(self.req("GET")[2])
        self.assertNotIn(line, before)
        _, _, page = self.preview()
        self.assertNotIn(line, preview_section(self.req("GET")[2]))  # a preview alone admits nothing
        self.assertEqual(self.confirm(page)[0], 200)
        after = preview_section(self.req("GET")[2])
        self.assertIn(line, after)
        state = re.compile(r'data-state="[a-z]+"')
        self.assertEqual(state.findall(after), state.findall(before))  # admission adds text, never a state
        for word in ("omplete", "eployable", "Ready"):
            self.assertNotIn(word, after)

    def test_confirmed_admission_is_shown_on_quality_without_changing_its_state(self):
        line = "No test evidence for the admitted work yet: nothing has been built."
        self.save_brief()
        before = quality_section(self.req("GET")[2])
        self.assertNotIn(line, before)
        _, _, page = self.preview()
        self.assertNotIn(line, quality_section(self.req("GET")[2]))  # a preview alone admits nothing
        self.assertEqual(self.confirm(page)[0], 200)
        after = quality_section(self.req("GET")[2])
        self.assertIn(line, after)
        state = re.compile(r'data-state="[a-z]+"')
        self.assertEqual(state.findall(after), state.findall(before))  # admission adds text, never a state
        for word in ("omplete", "Ready", "Covered"):
            self.assertNotIn(word, after)

    def test_quality_line_survives_a_full_ac_coverage_list(self):
        line = "No test evidence for the admitted work yet: nothing has been built."
        report = {"approved": 9, "covered": 3, "uncovered": [f"AC-{i}" for i in range(6)]}
        details = guided_app.details_from_ac_coverage(report)
        guided_app.merge_details(details, guided_app.admitted_lines([("WU-1", "t")]), first=guided_app.SESSION_FIRST)
        self.assertEqual(details["quality"][0], line)
        self.assertEqual(details["quality"][1], "Covered 3 of 9 approved acceptance criteria")
        self.assertEqual(len(details["quality"]), guided_app.MAX_DETAIL_ITEMS)
        page = guided_app.build_page(None, None, None, session_details=guided_app.admitted_lines([("WU-1", "t")]))
        self.assertIn(line, quality_section(page))

    def test_preview_line_follows_preview_evidence_lines(self):
        details = {"preview": ["Revision: " + "a" * 40, "Local disposable preview, not deployable"]}
        guided_app.merge_details(details, guided_app.admitted_lines([("WU-1", "t")]), first=("mission-control",))
        self.assertEqual(details["preview"], ["Revision: " + "a" * 40, "Local disposable preview, not deployable",
                                              "No preview of the admitted work yet: nothing has been built."])

    def test_mission_control_lines_survive_a_full_reason_list(self):
        lines = guided_app.admitted_lines([("WU-1", "t"), ("WU-2", "t")])["mission-control"]
        self.assertEqual(lines[0], "Admitted this session: 2 work units")
        page = guided_app.build_page(None, None, None, session_details={"mission-control": lines})
        self.assertIn("Admitted this session: 2 work units", page)
        details = {"mission-control": [f"r{i}" for i in range(guided_app.MAX_DETAIL_ITEMS)]}
        guided_app.merge_details(details, {"mission-control": lines}, first=("mission-control",))
        self.assertEqual(details["mission-control"][:2], lines)
        self.assertEqual(len(details["mission-control"]), guided_app.MAX_DETAIL_ITEMS)
        plain = {"build": ["a"] * guided_app.MAX_DETAIL_ITEMS}
        guided_app.merge_details(plain, {"build": ["z"]})
        self.assertNotIn("z", plain["build"])  # default order keeps existing lines first

    def test_refused_confirmation_shows_nothing(self):
        self.save_brief()
        _, _, page = self.preview()
        data = json.loads(self.brief_path.read_text(encoding="utf-8"))
        data["answers"]["outcome"] = "Something else entirely"
        self.brief_path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.confirm(page)[0], 422)
        self.assertNotIn("Admitted:", self.req("GET")[2])
        self.assertNotIn("No test evidence for the admitted work", self.req("GET")[2])
        status, _, _ = self.req("POST", "/approve/confirm", self.form({"ticket": "forged"}))
        self.assertEqual(status, 422)
        self.assertNotIn("Admitted:", self.req("GET")[2])
        self.assertNotIn("Admitted this session", self.req("GET")[2])
        self.assertNotIn("No preview of the admitted work", self.req("GET")[2])

    def test_lines_are_bounded_and_escaped(self):
        lines = guided_app.admitted_lines([(f"WU-{i}", "<b>x</b>\n" + "y" * 400) for i in range(6)])["build"]
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[0][:10], "Admitted: ")
        self.assertIn("WU-3", lines[0])  # the three newest
        self.assertTrue(all(len(line) <= guided_app.MAX_DETAIL_CHARS for line in lines))
        self.assertEqual(lines[-1], "Not started: no worker, lease or merge was started.")
        self.assertEqual(guided_app.admitted_lines([]), {})
        page = guided_app.build_page(None, None, None, session_details={"build": lines})
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
        self.assertNotIn("<b>x</b>", page)


class ReadOnlyTests(Harness):
    interactive = False

    def test_read_only_mode_exposes_no_approval_control_and_refuses_posts(self):
        page = self.req("GET")[2]
        self.assertNotIn("/approve/", page)
        self.assertNotIn("Admit", page)
        for path in ("/approve/preview", "/approve/confirm"):
            self.assertEqual(self.req("POST", path, self.form(GOOD))[0], 405)
        self.assertNotIn("Admitted:", self.req("GET")[2])
        self.assertEqual(json.loads(self.queue.read_text())["work_units"], [])


if __name__ == "__main__":
    unittest.main()
