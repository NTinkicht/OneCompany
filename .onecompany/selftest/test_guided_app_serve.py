"""#647: guided-app --serve is a read-only, loopback-only server."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import sys
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import guided_app  # noqa: E402

JOURNEY = {"schema": "onecompany.first-run-journey.v1", "read_only": True,
           "approval": "NOT_GRANTED", "stage": "NEEDS_PRODUCT_BRIEF"}


def _tree(path: Path) -> dict:
    return {str(p): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


class GuidedAppServeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.journey = self.tmp / "journey.json"
        self.journey.write_text(json.dumps(JOURNEY), encoding="utf-8")

    def _serve(self, host="127.0.0.1"):
        server = guided_app.make_server(host, 0, journey=str(self.journey))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def _req(self, port, method="GET", path="/", host="127.0.0.1"):
        conn = http.client.HTTPConnection(host, port, timeout=10)
        try:
            conn.request(method, path, body=b"x=1" if method in ("POST", "PUT", "PATCH", "DELETE") else None)
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_non_loopback_hosts_refused(self):
        for host in ("0.0.0.0", "::", "192.168.1.5", "example.com", "", "10.0.0.1"):
            with self.subTest(host=host), self.assertRaises(ValueError) as ctx:
                guided_app.make_server(host, 0)
            self.assertIn("serve:", str(ctx.exception))

    def test_cli_refuses_non_loopback(self):
        self.assertEqual(guided_app.main(["--serve", "--host", "0.0.0.0", "--port", "0"]), 2)

    def test_loopback_binds_and_serves(self):
        port = self._serve()
        status, _, body = self._req(port)
        self.assertEqual(status, 200)
        self.assertIn("OneCompany guided setup", body)
        self.assertEqual(self._req(port, path="/healthz")[0], 200)

    def test_ipv6_loopback_binds_and_serves(self):
        try:
            port = self._serve("::1")
        except OSError:
            self.skipTest("IPv6 loopback unavailable")
        self.assertEqual(self._req(port, host="::1")[0], 200)

    def test_write_methods_refused_and_tree_unchanged(self):
        port = self._serve()
        before = _tree(self.tmp)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                status, headers, _ = self._req(method=method, port=port)
                self.assertEqual(status, 405)
                self.assertEqual(headers.get("allow"), "GET")
        self.assertEqual(self._req(port, path="/nope")[0], 404)
        self.assertEqual(_tree(self.tmp), before)

    def test_page_tracks_journey_changes_and_never_says_complete(self):
        port = self._serve()
        self.assertIn('data-state="ready"', self._req(port)[2])
        self.journey.write_text(json.dumps({**JOURNEY, "stage": "BLOCKED"}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertIn('id="discovery"', body)
        self.assertIn('data-state="error"', body)

    def test_bad_input_renders_unavailable_never_ready(self):
        port = self._serve()
        for text in ('{"schema": "x", "schema": "y"}', "not json", "x" * (guided_app.MAX_JOURNEY_BYTES + 1)):
            with self.subTest(text=text[:20]):
                self.journey.write_text(text, encoding="utf-8")
                body = self._req(port)[2]
                self.assertNotIn('data-state="ready"', body)
                self.assertNotIn('data-state="empty"', body)
                self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        self.journey.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_served_quality_status_tracks_ac_coverage_file(self):
        cov = self.tmp / "cov.json"
        good = {"approved": 1, "covered": 0, "uncovered": ["a"], "unknown": []}
        cov.write_text(json.dumps(good), encoding="utf-8")
        server = guided_app.make_server("127.0.0.1", 0, ac_coverage=str(cov))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = self._req(port)[2]
        self.assertEqual(body.count('data-state="ready"'), 1)
        self.assertRegex(body, r'id="quality".{0,200}?data-state="ready"')
        cov.write_text(json.dumps({**good, "unknown": ["x"]}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertNotIn('data-state="ready"', body)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        cov.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_status_input_is_bounded_regular_file_read(self):
        import os
        status = self.tmp / "status.json"
        status.write_text('{"discovery": "ready"}', encoding="utf-8")
        ok = guided_app.build_page(str(status), None, None)  # positive control
        self.assertIn('data-state="ready"', ok)
        self.assertNotIn('data-state="error"', ok)
        status.write_text('{"discovery": "ready"}' + " " * (guided_app.MAX_JOURNEY_BYTES + 1), encoding="utf-8")
        big = guided_app.build_page(str(status), None, None)
        self.assertNotIn('data-state="ready"', big)
        self.assertEqual(big.count('data-state="error"'), len(guided_app.SCREENS))
        fifo = self.tmp / "status.fifo"
        os.mkfifo(fifo)
        result = []
        worker = threading.Thread(target=lambda: result.append(guided_app.build_page(str(fifo), None, None)), daemon=True)
        worker.start()
        worker.join(10)
        if worker.is_alive():  # unblock the stuck open() so the test cannot leak a hung thread
            os.close(os.open(fifo, os.O_RDWR))
            worker.join(5)
            self.fail("build_page blocked on a FIFO status input")
        self.assertEqual(result[0].count('data-state="error"'), len(guided_app.SCREENS))
        self.assertNotIn('data-state="ready"', result[0])

    def test_non_string_status_values_render_error_page_over_http(self):
        status = self.tmp / "status.json"
        server = guided_app.make_server("127.0.0.1", 0, status=str(status))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        status.write_text('{"discovery": "ready"}', encoding="utf-8")  # positive control
        code, _, body = self._req(port)
        self.assertEqual(code, 200)
        self.assertIn('data-state="ready"', body)
        self.assertNotIn('data-state="error"', body)
        for text in ('{"discovery": []}', '{"discovery": {}}', '{"discovery": 1}', '{"discovery": null}'):
            with self.subTest(text=text):
                status.write_text(text, encoding="utf-8")
                code, _, body = self._req(port)
                self.assertEqual(code, 200)
                self.assertNotIn('data-state="ready"', body)
                self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))

    def test_security_headers_on_every_response(self):
        port = self._serve()
        for method, path in (("GET", "/"), ("GET", "/healthz"), ("GET", "/x"), ("POST", "/")):
            with self.subTest(method=method, path=path):
                headers = self._req(port, method, path)[1]
                self.assertEqual(headers["content-security-policy"], "default-src 'none'; style-src 'unsafe-inline'")
                self.assertEqual(headers["x-content-type-options"], "nosniff")
                self.assertEqual(headers["cache-control"], "no-store")

    def test_served_team_status_tracks_team_file(self):
        import team_wizard
        team = self.tmp / "team.json"
        plan = team_wizard.build_plan(["claude", "chatgpt"])
        team.write_text(json.dumps(plan), encoding="utf-8")
        server = guided_app.make_server("127.0.0.1", 0, team=str(team))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = self._req(port)[2]
        self.assertEqual(body.count('data-state="ready"'), 1)
        self.assertRegex(body, r'id="team".{0,200}?data-state="ready"')
        team.write_text(json.dumps({**plan, "additional_spend": 1}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertNotIn('data-state="ready"', body)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        team.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_served_brief_status_tracks_file(self):
        brief = self.tmp / "brief-status.json"
        good = {"stage": "DRAFT_INCOMPLETE", "missing": ["problem"], "blockers": [],
                "next_action": "collect_owner_answers", "approved": False}
        brief.write_text(json.dumps(good), encoding="utf-8")
        server = guided_app.make_server("127.0.0.1", 0, brief_status=str(brief))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = self._req(port)[2]
        self.assertEqual(body.count('data-state="ready"'), 1)
        self.assertRegex(body, r'id="brief".{0,200}?data-state="ready"')
        brief.write_text(json.dumps({**good, "approved": True}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertNotIn('data-state="ready"', body)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        brief.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_served_preview_evidence_tracks_file(self):
        ev = self.tmp / "preview.json"
        good = {"schema": "onecompany.local-preview-evidence.v1", "revision": "b" * 40,
                "url": "http://127.0.0.1:8123/", "health": "PASS", "scope": "local_disposable",
                "deployable": False}
        ev.write_text(json.dumps(good), encoding="utf-8")
        server = guided_app.make_server("127.0.0.1", 0, preview_evidence=str(ev))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = self._req(port)[2]
        self.assertEqual(body.count('data-state="ready"'), 1)
        self.assertRegex(body, r'id="preview".{0,200}?data-state="ready"')
        ev.write_text(json.dumps({**good, "deployable": True}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertNotIn('data-state="ready"', body)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        ev.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_served_onboard_tracks_file(self):
        ev = self.tmp / "onboard.json"
        good = {"journey": {"source": "read_only_onboard_assessment", "proposed_only": True,
                            "application_authorized": False, "actor_qualified": False,
                            "write_lease_granted": False, "path": "create", "safety_blockers": []}}
        ev.write_text(json.dumps(good), encoding="utf-8")
        server = guided_app.make_server("127.0.0.1", 0, onboard=str(ev))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = self._req(port)[2]
        self.assertEqual(body.count('data-state="ready"'), 2)
        self.assertRegex(body, r'id="welcome".{0,200}?data-state="ready"')
        ev.write_text(json.dumps({"journey": {**good["journey"], "write_lease_granted": True}}), encoding="utf-8")
        body = self._req(port)[2]
        self.assertNotIn('data-state="ready"', body)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))
        ev.unlink()
        self.assertEqual(self._req(port)[2].count('data-state="error"'), len(guided_app.SCREENS))

    def test_serve_refuses_status_mixed_with_derived_input(self):
        status = self.tmp / "status.json"
        status.write_text(json.dumps({"welcome": "empty"}), encoding="utf-8")
        for flag in ("--journey", "--mission-truth", "--ac-coverage", "--team", "--brief-status", "--preview-evidence", "--onboard"):
            with self.subTest(flag=flag), mock.patch.object(guided_app, "make_server") as made, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                code = guided_app.main(["--serve", "--port", "0", "--status", str(status), flag, str(self.journey)])
            self.assertEqual(code, 2)
            self.assertIn("use either --status or", err.getvalue())
            made.assert_not_called()

    def test_build_page_conflict_renders_all_error_and_matches_static_rule(self):
        status = self.tmp / "status.json"
        status.write_text(json.dumps({"welcome": "empty"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            guided_app.collect_statuses(str(status), str(self.journey), None)
        body = guided_app.build_page(str(status), str(self.journey), None)
        self.assertEqual(body.count('data-state="error"'), len(guided_app.SCREENS))


if __name__ == "__main__":
    unittest.main()
