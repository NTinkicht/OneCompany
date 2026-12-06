"""#738: guided-app --serve --interactive adds exactly one CSRF-protected write (POST /team)."""

from __future__ import annotations

import http.client
import re
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import guided_app  # noqa: E402

FORM = "application/x-www-form-urlencoded"


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        self.server = guided_app.make_server("127.0.0.1", 0, interactive=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.token = re.search(r'name="csrf" value="([^"]+)"', self._req("GET")[2]).group(1)

    def _req(self, method, path="/", body=b"", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            h = {"Host": host or f"127.0.0.1:{self.port}", "Content-Type": FORM, **(headers or {})}
            h = {k: v for k, v in h.items() if v is not None}
            conn.request(method, path, body=body if method == "POST" else None, headers=h)
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read().decode("utf-8")
        finally:
            conn.close()

    def _post(self, declare="claude,chatgpt", token=None, **kw):
        token = self.token if token is None else token
        return self._req("POST", "/team", f"csrf={token}&declare={declare}".encode(), **kw)

    def test_valid_post_updates_team_screen_without_approval(self):
        self.assertNotIn('id="team" aria-labelledby="h-team"><h2 id="h-team">Team</h2><p class="state" data-state="ready"', self._req("GET")[2])
        status, headers, _ = self._post()
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], "/")
        self.assertIn("form-action 'self'", headers["content-security-policy"])
        page = self._req("GET")[2]
        self.assertRegex(page, r'id="team".{0,200}?data-state="ready"')
        self.assertNotIn("complete", page.lower())

    def test_overlapping_submissions_both_succeed_with_valid_json(self):
        # Codex P2 on #741: both handlers shared team.json.new. Hold both mid-write so they overlap.
        barrier = threading.Barrier(2)
        real_dump = guided_app.json.dump

        def synced_dump(obj, handle, *a, **kw):
            try:
                barrier.wait(timeout=5)
            except threading.BrokenBarrierError:
                pass
            return real_dump(obj, handle, *a, **kw)

        results = []
        with mock.patch.object(guided_app, "run_team", return_value={"actors": ["claude"]}), mock.patch.object(guided_app.json, "dump", synced_dump):
            threads = [threading.Thread(target=lambda: results.append(self._post()[0])) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(15)
        self.assertEqual(sorted(results), [303, 303])
        self.assertFalse(barrier.broken)  # proves both requests were in the write section together

    def test_refusals_never_run_the_command(self):
        cases = {
            "bad token": dict(token="x" * 43),
            "empty token": dict(token=""),
            "bad host": dict(host="evil.example:80"),
            "bad origin": dict(headers={"Origin": "http://evil.example"}),
            "wrong type": dict(headers={"Content-Type": "application/json"}),
        }
        for name, kw in cases.items():
            with self.subTest(name), mock.patch.object(guided_app.subprocess, "run") as run:
                self.assertIn(self._post(**kw)[0], (403, 415))
                run.assert_not_called()
        for name, body, want in (
            ("extra field", f"csrf={self.token}&declare=claude&x=1".encode(), 400),
            ("duplicate", f"csrf={self.token}&csrf={self.token}&declare=claude".encode(), 400),
            ("missing declare", f"csrf={self.token}".encode(), 400),
            ("oversize", b"csrf=" + b"a" * 2048, 413),
        ):
            with self.subTest(name), mock.patch.object(guided_app.subprocess, "run") as run:
                self.assertEqual(self._req("POST", "/team", body)[0], want)
                run.assert_not_called()
        with mock.patch.object(guided_app.subprocess, "run") as run:
            self.assertEqual(self._req("POST", "/team", b"csrf=a&declare=b", headers={"Content-Length": "x"})[0] in (400, 411), True)
            run.assert_not_called()
        self.assertNotRegex(self._req("GET")[2], r'id="team".{0,200}?data-state="ready"')

    def test_positive_control_for_origin_and_token(self):
        self.assertEqual(self._post(headers={"Origin": f"http://127.0.0.1:{self.port}"})[0], 303)

    def test_declare_injection_and_unknown_actor_refused(self):
        for value in ("claude;id", "claude%0Aid", "$(id)", "a" * 201, "claude,,x", "Claude", "nobody-here"):
            with self.subTest(value=value):
                self.assertIn(self._post(declare=value)[0], (400, 422))
        self.assertNotRegex(self._req("GET")[2], r'id="team".{0,200}?data-state="ready"')

    def test_other_routes_and_methods_still_refused(self):
        self.assertEqual(self._req("POST", "/other", b"x=1")[0], 405)
        for method in ("PUT", "DELETE", "PATCH"):
            self.assertEqual(self._req(method)[0], 405)

    def test_default_server_has_no_form_and_refuses_post(self):
        server = guided_app.make_server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        conn.request("GET", "/")
        self.assertNotIn("<form", conn.getresponse().read().decode())
        conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        conn.request("POST", "/team", body=b"x=1", headers={"Content-Type": FORM})
        self.assertEqual(conn.getresponse().status, 405)
        conn.close()

    def test_cli_option_conflicts_exit_2(self):
        self.assertEqual(guided_app.main(["--interactive"]), 2)
        for extra in (["--status", "x.json"], ["--team", "t.json"], ["--out", "o.html"]):
            self.assertEqual(guided_app.main(["--serve", "--interactive", "--port", "0", *extra]), 2)


if __name__ == "__main__":
    unittest.main()
