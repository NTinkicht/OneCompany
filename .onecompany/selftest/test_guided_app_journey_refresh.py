"""#816: guided-app --serve --interactive --target refreshes the read-only journey from the browser (POST /journey)."""

from __future__ import annotations

import http.client
import json
import os
import urllib.parse
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import guided_app  # noqa: E402

FORM = "application/x-www-form-urlencoded"


def state(page: str, screen: str) -> str:
    return re.search(rf'id="{screen}".{{0,300}}?data-state="([a-z]+)"', page, re.S).group(1)


class JourneyRefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "proj"
        self.target.mkdir()
        (self.target / "README.md").write_text("# existing\n")
        self.port, self.token = self._start(interactive=True, target=str(self.target))

    def _start(self, **kw):
        server = guided_app.make_server("127.0.0.1", 0, **kw)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        found = re.search(r'name="csrf" value="([^"]+)"', self._req("GET", port=port)[1])
        return port, found.group(1) if found else None

    def _req(self, method, path="/", body=b"", port=None):
        port = port or self.port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            conn.request(method, path, body=body if method == "POST" else None,
                         headers={"Host": f"127.0.0.1:{port}", "Content-Type": FORM})
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8")
        finally:
            conn.close()

    def _journey(self, body=None, port=None):
        return self._req("POST", "/journey", (f"csrf={self.token}" if body is None else body).encode(), port=port)

    def _screens(self, port=None):
        page = self._req("GET", port=port)[1]
        return state(page, "discovery"), state(page, "brief"), state(page, "build"), page

    def _cli(self, brief=None, repository=None):
        argv = [sys.executable, str(ROOT / "onecompany.py"), "journey", "--target=" + str(self.target), "--json"]
        argv += (["--brief", str(brief)] if brief else []) + (["--repository=" + repository] if repository else [])
        return json.loads(subprocess.run(argv,
                                         capture_output=True, text=True, check=False).stdout)

    def _save_brief(self):
        answers = {"audience": "Families", "problem": "Keep track of small tasks", "outcome": "See a local checklist",
                   "first_feature": "Add and finish a checklist item", "target": str(self.target), "repository": "acme/proj",
                   "csrf": self.token}
        self.assertEqual(self._req("POST", "/brief", urllib.parse.urlencode(answers).encode())[0], 303)

    def test_post_runs_the_read_only_journey_for_the_served_target(self):
        before = self._screens()
        self.assertIn('action="/journey"', before[3])
        files = sorted(p.name for p in self.target.rglob("*"))
        self.assertEqual(self._journey()[0], 303)
        expected = guided_app.statuses_from_journey(self._cli())
        after = self._screens()
        for i, screen in enumerate(("discovery", "brief", "build")):
            if screen in expected:
                self.assertEqual(after[i], expected[screen], screen)
        self.assertNotEqual(after[:3], before[:3])  # the POST really changed the screens
        self.assertEqual(sorted(p.name for p in self.target.rglob("*")), files)  # nothing written to the project

    def test_saved_brief_is_passed_and_build_becomes_ready(self):
        self._save_brief()
        self.assertNotEqual(self._screens()[2], "ready")
        seen = []
        real_run = guided_app.subprocess.run

        def spy(argv, *a, **kw):
            if "journey" in argv:
                seen.append(list(argv))
            return real_run(argv, *a, **kw)

        with mock.patch.object(guided_app.subprocess, "run", spy):
            self.assertEqual(self._journey()[0], 303)
        self.assertEqual(len(seen), 1)
        self.assertIn("--target=" + str(self.target.resolve()), seen[0])
        self.assertNotIn("--emit-proposal", seen[0])
        self.assertIn("--repository=acme/proj", seen[0])  # the repository the brief was assessed against
        brief = Path(seen[0][seen[0].index("--brief") + 1])
        self.assertEqual(self._cli(brief, "acme/proj")["stage"], "PROPOSAL_READY_NOT_APPROVED")
        self.assertEqual(self._screens()[2], "ready")

    def test_journey_after_discovery_supersedes_the_cached_discovery_report(self):
        self.assertEqual(self._req("POST", "/discovery", f"csrf={self.token}".encode())[0], 303)
        self._save_brief()
        seen = []
        real_run = guided_app.subprocess.run

        def spy(argv, *a, **kw):
            if "journey" in argv:
                seen.append(list(argv))
            return real_run(argv, *a, **kw)

        with mock.patch.object(guided_app.subprocess, "run", spy):
            self.assertEqual(self._journey()[0], 303)
        brief = Path(seen[0][seen[0].index("--brief") + 1])
        expected = guided_app.statuses_from_journey(self._cli(brief, "acme/proj"))
        self.assertEqual(self._screens()[0], expected["discovery"])  # the journey's assessment, not the stale Discovery report
        self.assertEqual(self._req("POST", "/discovery", f"csrf={self.token}".encode())[0], 303)
        onboard = guided_app.statuses_from_onboard(guided_app.run_onboard(str(self.target.resolve())))
        self.assertEqual(self._screens()[0], onboard["discovery"])  # a newer Discovery run wins again

    def test_brief_assessed_against_another_target_is_refused(self):
        other = self.target.parent / "other"
        other.mkdir()
        answers = {"audience": "Families", "problem": "Keep track of small tasks", "outcome": "See a local checklist",
                   "first_feature": "Add and finish a checklist item", "target": str(other), "repository": "acme/proj",
                   "csrf": self.token}
        self.assertEqual(self._req("POST", "/brief", urllib.parse.urlencode(answers).encode())[0], 303)
        before = self._screens()[:3]
        status, body = self._journey()
        self.assertEqual((status, body), (422, "REFUSED: the saved brief was not assessed against the served target\n"))
        self.assertEqual(self._screens()[:3], before)

    def test_brief_with_a_relative_target_is_refused(self):
        launch = os.getcwd()
        os.chdir(self.target.parent)
        self.addCleanup(os.chdir, launch)
        with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "{}", "")), \
                mock.patch.object(guided_app, "run_brief_status", return_value={}):
            answers = {"audience": "a", "problem": "b", "outcome": "c", "first_feature": "d", "target": "proj", "csrf": self.token}
            self.assertEqual(self._req("POST", "/brief", urllib.parse.urlencode(answers).encode())[0], 303)
        status, body = self._journey()  # "proj" resolves to the served target here, but not where the brief CLI ran
        self.assertEqual((status, body), (422, "REFUSED: the saved brief was not assessed against the served target\n"))

    def test_csrf_is_required_with_positive_control(self):
        before = self._screens()[:3]
        self.assertEqual(self._journey(body="")[0], 400)
        self.assertEqual(self._journey(body="csrf=" + "x" * len(self.token))[0], 403)
        self.assertEqual(self._screens()[:3], before)
        self.assertEqual(self._journey()[0], 303)  # same request, right token
        self.assertNotEqual(self._screens()[:3], before)

    def test_form_cannot_choose_a_target(self):
        before = self._screens()[:3]
        self.assertEqual(self._journey(body=f"csrf={self.token}&target=/")[0], 400)
        self.assertEqual(self._screens()[:3], before)

    def test_output_that_is_not_read_only_or_unknown_is_refused(self):
        report = self._cli()
        before = self._screens()[:3]
        for key, value in (("read_only", False), ("approval", "GRANTED"), ("stage", "DONE"), ("schema", "other")):
            bad = dict(report, **{key: value})
            with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(bad), "")):
                status, body = self._journey()
            self.assertEqual(status, 422, key)
            self.assertIn("REFUSED: journey:", body)
            self.assertEqual(self._screens()[:3], before, key)
        with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(report), "")):
            self.assertEqual(self._journey()[0], 303)  # positive control: the unmodified output is accepted

    def test_journey_refusal_is_shown_and_changes_nothing(self):
        before = self._screens()[:3]
        with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 2, "", "REFUSED: boom\n")):
            status, body = self._journey()
        self.assertEqual((status, body), (422, "REFUSED: REFUSED: boom\n"))
        self.assertEqual(self._screens()[:3], before)

    def test_without_target_there_is_no_journey_write(self):
        port, token = self._start(interactive=True)
        self.assertNotIn('action="/journey"', self._req("GET", port=port)[1])
        status, body = self._req("POST", "/journey", f"csrf={token}".encode(), port=port)
        self.assertEqual((status, body), (422, "REFUSED: start the app with --target to run the journey\n"))

    def test_target_owns_the_journey_input(self):
        with self.assertRaisesRegex(ValueError, "owns the journey input"):
            guided_app.make_server("127.0.0.1", 0, journey="x.json", interactive=True, target=str(self.target))

    def test_saving_a_brief_drops_a_journey_assessed_without_it(self):
        self.assertEqual(self._journey()[0], 303)
        self.assertIn("Answer still needed", self._screens()[3])  # the journey ran before any brief existed
        self._save_brief()
        brief_state, page = self._screens()[1], self._screens()[3]
        self.assertEqual(brief_state, "ready")
        self.assertNotIn("Answer still needed", page)  # the stale journey reasons are gone with the saved complete brief

    def test_revising_the_brief_drops_a_journey_assessed_against_the_old_draft(self):
        self._save_brief()
        self.assertEqual(self._journey()[0], 303)
        self.assertEqual(self._screens()[2], "ready")
        revised = {"audience": "Families", "problem": "Keep track of small chores", "outcome": "See a local checklist",
                   "first_feature": "Add and finish a checklist item", "csrf": self.token}
        self.assertEqual(self._req("POST", "/brief/revise", urllib.parse.urlencode(revised).encode())[0], 303)
        self.assertNotEqual(self._screens()[2], "ready")  # Build no longer rests on a journey of the old draft
        self.assertEqual(self._journey()[0], 303)
        self.assertEqual(self._screens()[2], "ready")  # positive control: a refreshed journey of the new draft restores it

    def test_brief_status_replaces_the_journey_brief_reasons(self):
        tmp = Path(tempfile.mkdtemp(dir=self.target.parent))
        journey = tmp / "journey.json"
        journey.write_text(json.dumps(self._cli()), encoding="utf-8")
        self.assertIn("Answer still needed", guided_app.build_page(None, str(journey), None))  # control: the journey alone
        brief = tmp / "brief.json"
        guided_app.run_brief({"audience": "Families", "problem": "Keep track of small tasks", "outcome": "See a local checklist",
                              "first_feature": "Add and finish a checklist item", "target": str(self.target),
                              "repository": "acme/proj"}, brief)
        status = tmp / "brief-status.json"
        status.write_text(json.dumps(guided_app.run_brief_status(brief)), encoding="utf-8")
        page = guided_app.build_page(None, str(journey), None, brief_status=str(status))
        self.assertEqual(state(page, "brief"), "ready")
        self.assertNotIn("Answer still needed", page)


if __name__ == "__main__":
    unittest.main()
