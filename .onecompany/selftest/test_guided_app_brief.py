"""#739: guided-app --serve --interactive saves the Product Brief through the existing `brief --save-to` command."""

from __future__ import annotations

import http.client
import json
import re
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
ANSWERS = {"audience": "Founders", "problem": "Setup is slow", "outcome": "Running in a day",
           "first_feature": "Guided brief", "constraints": "No telemetry"}
BRIEF_STATE = r'id="brief".{0,300}?data-state="(\w+)"'


class BriefWriteTests(unittest.TestCase):
    def setUp(self):
        self.target = tempfile.TemporaryDirectory()
        self.addCleanup(self.target.cleanup)
        self.server = guided_app.make_server("127.0.0.1", 0, interactive=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.token = re.search(r'name="csrf" value="([^"]+)"', self._req("GET")[2]).group(1)

    def _req(self, method, path="/", body=b"", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            h = {"Host": host or f"127.0.0.1:{self.port}", "Content-Type": FORM, **(headers or {})}
            conn.request(method, path, body=body if method == "POST" else None, headers=h)
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read().decode("utf-8")
        finally:
            conn.close()

    def _body(self, **over):
        fields = {"csrf": self.token, "target": self.target.name, "repository": "acme/widgets", **ANSWERS, **over}
        return urllib.parse.urlencode({k: v for k, v in fields.items() if v is not None}).encode()

    def _post(self, body=None, **kw):
        return self._req("POST", "/brief", self._body() if body is None else body, **kw)

    def test_happy_path_writes_what_the_cli_writes_and_rederives_status(self):
        saved = []
        real = guided_app.run_brief_status

        def spy(path):
            saved.append(Path(path).read_text(encoding="utf-8"))
            return real(path)

        self.assertEqual(re.search(BRIEF_STATE, self._req("GET")[2]).group(1), "empty")
        with mock.patch.object(guided_app, "run_brief_status", spy):
            status, headers, _ = self._post()
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], "/")
        cli_out = Path(self.target.name) / "cli.json"
        argv = [sys.executable, str(ROOT / "onecompany.py"), "brief", f"--target={self.target.name}", "--repository=acme/widgets"]
        argv += [f"--{k.replace('_', '-')}={v}" for k, v in ANSWERS.items()] + [f"--save-to={cli_out}", "--json"]
        subprocess.run(argv, cwd=ROOT, check=True, capture_output=True)
        self.assertEqual(json.loads(saved[0]), json.loads(cli_out.read_text(encoding="utf-8")))
        page = self._req("GET")[2]
        self.assertEqual(re.search(BRIEF_STATE, page).group(1), "ready")
        self.assertNotIn("complete", page.lower())  # a saved draft is never shown as done or approved

    def test_browser_crlf_line_breaks_in_a_textarea_are_saved(self):
        saved = []
        real = guided_app.run_brief_status

        def spy(path):
            saved.append(Path(path).read_text(encoding="utf-8"))
            return real(path)

        with mock.patch.object(guided_app, "run_brief_status", spy):
            status, _, _ = self._post(self._body(problem="First line\r\nSecond line"))
        self.assertEqual(status, 303)
        self.assertIn("First line", saved[0])
        self.assertIn("Second line", saved[0])
        self.assertNotIn("\r", saved[0])

    def test_second_save_is_refused_and_keeps_the_first_file(self):
        self.assertEqual(self._post()[0], 303)
        status, _, text = self._post(self._body(audience="Someone else"))
        self.assertEqual(status, 422)
        self.assertIn("REFUSED", text)
        self.assertIn("exists", text.lower())  # the CLI's own refusal, not a guard of ours

    def test_refusals_never_run_the_command(self):
        cases = {
            "bad token": (self._body(csrf="x" * 43), {}, 403),
            "empty token": (self._body(csrf=""), {}, 403),
            "bad host": (None, {"host": "evil.example:80"}, 403),
            "bad origin": (None, {"headers": {"Origin": "http://evil.example"}}, 403),
            "wrong type": (None, {"headers": {"Content-Type": "application/json"}}, 415),
            "duplicate key": (self._body() + b"&audience=again", {}, 400),
            "unknown field": (self._body() + b"&save_to=%2Ftmp%2Fx", {}, 400),
            "no csrf field": (b"audience=a", {}, 400),
            "oversize": (b"csrf=" + b"a" * (guided_app.MAX_BRIEF_FORM_BYTES + 1), {}, 413),
            "non-utf8": (self._body() + b"&constraints=%FF", {}, 400),
        }
        for name, (body, kw, want) in cases.items():
            with self.subTest(name), mock.patch.object(guided_app.subprocess, "run") as run:
                self.assertEqual(self._post(body, **kw)[0], want)
                run.assert_not_called()
        self.assertEqual(re.search(BRIEF_STATE, self._req("GET")[2]).group(1), "empty")

    def test_cli_refusals_are_shown_and_leave_nothing_saved(self):
        for name, over in (("missing required", {"problem": ""}), ("control code", {"outcome": "a\x01b"}),
                           ("too long", {"audience": "a" * 401}), ("bad repository", {"repository": "no-slash"}),
                           ("bad target", {"target": "/nonexistent-dir-739"})):
            with self.subTest(name):
                status, _, text = self._post(self._body(**over))
                self.assertEqual(status, 422)
                self.assertTrue(text.startswith("REFUSED:"))
        self.assertEqual(re.search(BRIEF_STATE, self._req("GET")[2]).group(1), "empty")
        self.assertEqual(self._post()[0], 303)  # nothing above consumed the one new file

    def test_option_like_values_are_data_not_flags(self):
        status, _, text = self._post(self._body(audience="--save-to=/tmp/pwned-739"))
        self.assertEqual(status, 303, text)
        self.assertFalse(Path("/tmp/pwned-739").exists())

    def test_read_only_mode_has_no_brief_form_or_route(self):
        server = guided_app.make_server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/")
        self.assertNotIn('action="/brief"', conn.getresponse().read().decode())
        conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/brief", body=b"x=1", headers={"Content-Type": FORM})
        self.assertEqual(conn.getresponse().status, 405)
        conn.close()

    def test_interactive_refuses_a_second_brief_status_source_and_non_loopback_bind(self):
        with self.assertRaises(ValueError):
            guided_app.make_server("127.0.0.1", 0, interactive=True, brief_status="x.json")
        with self.assertRaises(ValueError):
            guided_app.make_server("0.0.0.0", 0, interactive=True)


if __name__ == "__main__":
    unittest.main()
