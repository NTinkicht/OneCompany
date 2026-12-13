"""#806: guided-app --serve --interactive --target runs the read-only onboard from the browser (POST /discovery)."""

from __future__ import annotations

import http.client
import json
import os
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


class DiscoveryTests(unittest.TestCase):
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

    def _discover(self, body=None, port=None):
        return self._req("POST", "/discovery", (f"csrf={self.token}" if body is None else body).encode(), port=port)

    def _screens(self, port=None):
        page = self._req("GET", port=port)[1]
        return state(page, "welcome"), state(page, "discovery"), page

    def test_post_runs_the_read_only_onboard_for_the_served_target(self):
        before = self._screens()
        self.assertIn('action="/discovery"', before[2])
        files = sorted(p.name for p in self.target.rglob("*"))
        self.assertEqual(self._discover()[0], 303)
        welcome, discovery, page = self._screens()
        cli = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "onboard", "--target=" + str(self.target), "--json"],
                             capture_output=True, text=True, check=False)
        report = json.loads(cli.stdout)
        expected = guided_app.statuses_from_onboard(report)
        self.assertEqual((welcome, discovery), (expected["welcome"], expected["discovery"]))
        self.assertNotEqual((welcome, discovery), before[:2])  # the POST really changed the screens
        self.assertIn(f"Path: {report['journey']['path']}", page)
        self.assertIn("Safety blocker: GitHub repository could not be inferred", page)
        self.assertEqual(sorted(p.name for p in self.target.rglob("*")), files)  # nothing written to the project

    def test_relative_target_is_resolved_against_the_launch_directory(self):
        launch = os.getcwd()
        os.chdir(self.target.parent)
        self.addCleanup(os.chdir, launch)
        port, token = self._start(interactive=True, target="proj")
        seen = []
        real_run = guided_app.subprocess.run

        def spy(argv, *a, **kw):
            seen.extend(x for x in argv if str(x).startswith("--target="))
            return real_run(argv, *a, **kw)

        with mock.patch.object(guided_app.subprocess, "run", spy):
            status = self._req("POST", "/discovery", f"csrf={token}".encode(), port=port)[0]
        self.assertEqual(status, 303)
        self.assertEqual(seen, ["--target=" + str(self.target.resolve())])  # the validated directory, not ROOT/proj

    def test_csrf_is_required_with_positive_control(self):
        before = self._screens()[:2]
        self.assertEqual(self._discover(body="")[0], 400)
        self.assertEqual(self._discover(body="csrf=" + "x" * len(self.token))[0], 403)
        self.assertEqual(self._screens()[:2], before)
        self.assertEqual(self._discover()[0], 303)  # same request, right token
        self.assertNotEqual(self._screens()[:2], before)

    def test_form_cannot_choose_a_target(self):
        before = self._screens()[:2]
        self.assertEqual(self._discover(body=f"csrf={self.token}&target=/")[0], 400)
        self.assertEqual(self._screens()[:2], before)

    def test_report_that_is_not_proposed_only_is_refused(self):
        report = json.loads(subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "onboard", "--target=" + str(self.target),
                                            "--json"], capture_output=True, text=True, check=False).stdout)
        before = self._screens()[:2]
        for key, value in (("proposed_only", False), ("write_lease_granted", True), ("source", "other")):
            bad = json.loads(json.dumps(report))
            bad["journey"][key] = value
            fake = subprocess.CompletedProcess([], 0, json.dumps(bad), "")
            with mock.patch.object(guided_app.subprocess, "run", return_value=fake):
                status, body = self._discover()
            self.assertEqual(status, 422, key)
            self.assertIn("REFUSED: onboard:", body)
            self.assertEqual(self._screens()[:2], before, key)
        with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(report), "")):
            self.assertEqual(self._discover()[0], 303)  # positive control: the unmodified report is accepted

    def test_onboard_refusal_is_shown_and_changes_nothing(self):
        before = self._screens()[:2]
        with mock.patch.object(guided_app.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "boom\n")):
            status, body = self._discover()
        self.assertEqual((status, body), (422, "REFUSED: boom\n"))
        self.assertEqual(self._screens()[:2], before)

    def test_without_target_or_interactive_there_is_no_discovery_write(self):
        port, token = self._start(interactive=True)
        self.assertNotIn('action="/discovery"', self._req("GET", port=port)[1])
        status, body = self._req("POST", "/discovery", f"csrf={token}".encode(), port=port)
        self.assertEqual((status, body), (422, "REFUSED: start the app with --target to run discovery\n"))
        port, _ = self._start()
        self.assertEqual(self._req("POST", "/discovery", b"csrf=x", port=port)[0], 405)
        with self.assertRaises(ValueError):
            guided_app.make_server("127.0.0.1", 0, target=str(self.target))
        with self.assertRaises(ValueError):
            guided_app.make_server("127.0.0.1", 0, interactive=True, target=str(self.target / "missing"))
        with self.assertRaises(ValueError):
            guided_app.make_server("127.0.0.1", 0, interactive=True, target=str(self.target), onboard="x.json")
        self.assertEqual(guided_app.main(["--target", str(self.target)]), 2)


if __name__ == "__main__":
    unittest.main()
