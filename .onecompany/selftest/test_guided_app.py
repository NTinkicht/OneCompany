import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import guided_app  # noqa: E402


def tokens():
    return json.loads(guided_app.TOKENS.read_text(encoding="utf-8"))


class GuidedAppTests(unittest.TestCase):
    def test_all_screens_and_states_render(self):
        for state in guided_app.STATES:
            page = guided_app.render({k: state for k, *_ in guided_app.SCREENS})
            for key, title, _, _ in guided_app.SCREENS:
                self.assertIn(f'id="{key}"', page)
                self.assertIn(f'href="#{key}"', page)
                self.assertIn(f'data-state="{state}"', page)

    def test_default_is_not_started_and_never_claims_completion(self):
        for statuses in ({}, {k: s for k, *_ in guided_app.SCREENS for s in ["ready"]}):
            page = guided_app.render(statuses).lower()
            for word in ("complete", "done", "success", "passed", "all set"):
                self.assertNotIn(word, re.sub(r"<style>.*?</style>", "", page, flags=re.S))
        self.assertEqual(guided_app.render().count("Not started"), len(guided_app.SCREENS))

    def test_commands_are_registered(self):
        text = (ROOT / "onecompany.py").read_text(encoding="utf-8")
        for *_, cmd in guided_app.SCREENS:
            self.assertIn(f'"{cmd}":', text)

    def test_steps_needing_arguments_show_them_and_help(self):
        page = guided_app.render()
        self.assertNotIn("onecompany.py team</code>", page)
        self.assertIn("onecompany.py team --declare ", page)
        self.assertIn("onecompany.py start --repository ", page)
        for *_, cmd in guided_app.SCREENS:
            self.assertIn(f"python onecompany.py {cmd} --help", page)
        self.assertIn("onecompany.py brief</code>", page)  # positive control: no-arg step unchanged

    def test_responsive_a11y_structure(self):
        page = guided_app.render()
        for needle in ('name="viewport"', 'class="skip"', '<nav aria-label="Steps">', "<main", "min-width:768px",
                       "min-width:1024px", "prefers-color-scheme:dark", ":focus-visible", "min-height:24px",
                       'lang="en"', "default-src 'none'"):
            self.assertIn(needle, page)
        self.assertNotIn("<script", page)
        self.assertIn("@media (forced-colors:active)", page)
        for rule in ("border-color:CanvasText", "color:LinkText", "outline-color:Highlight"):
            self.assertIn(rule, page.split("@media (forced-colors:active)")[1])
        self.assertNotIn("transition", page)
        self.assertNotIn("animation", page)
        self.assertIn('dir="rtl"', guided_app.render(rtl=True))
        self.assertIn('dir="ltr"', page)

    def test_low_contrast_tokens_refused_with_positive_control(self):
        self.assertTrue(guided_app.render(tokens=tokens()))
        bad = copy.deepcopy(tokens())
        for pair in bad["themes"]["light"]["pairs"]:
            if pair["name"] == "muted-on-surface":
                pair["fg"] = "#CCCCCC"  # valid hex, unreadable on white
        with self.assertRaisesRegex(ValueError, "accessibility gate"):
            guided_app.render(tokens=bad)

    def test_link_colour_must_contrast_with_page_background(self):
        bad = copy.deepcopy(tokens())
        for pair in bad["themes"]["light"]["pairs"]:
            if pair["name"] == "action-label":
                pair["bg"] = "#FFFF00"  # label stays 4.5:1 on yellow with black, links on white do not
                pair["fg"] = "#000000"
        with self.assertRaisesRegex(ValueError, "link colour"):
            guided_app.render(tokens=bad)

    def test_deterministic(self):
        self.assertEqual(guided_app.render({"team": "error"}), guided_app.render({"team": "error"}))
        self.assertNotEqual(guided_app.render({"team": "error"}), guided_app.render())

    def test_unknown_screen_or_state_refused_with_positive_control(self):
        self.assertTrue(guided_app.render({"team": "slow"}))
        for bad in ({"nope": "ready"}, {"team": "complete"}, {"team": None}):
            with self.assertRaises(ValueError):
                guided_app.render(bad)

    def test_malformed_tokens_refused_with_positive_control(self):
        self.assertTrue(guided_app.render(tokens=tokens()))
        bad = copy.deepcopy(tokens()); bad["themes"]["dark"]["pairs"][0]["fg"] = "red"
        with self.assertRaises(ValueError):
            guided_app.render(tokens=bad)
        bad = copy.deepcopy(tokens()); bad["min_target_px"] = 8
        with self.assertRaises(ValueError):
            guided_app.render(tokens=bad)
        bad = copy.deepcopy(tokens()); del bad["themes"]["light"]
        with self.assertRaises(ValueError):
            guided_app.render(tokens=bad)
        with self.assertRaises(ValueError):
            guided_app.render(tokens=[])

    def test_cli_out_status_and_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            status = d / "s.json"; status.write_text('{"build": "slow"}')
            out = d / "o.html"
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                            capture_output=True, text=True)
            self.assertEqual(run("--status", str(status), "--out", str(out)).returncode, 0)
            self.assertIn('data-state="slow"', out.read_text())
            status.write_text('{"build": "bogus"}')
            self.assertEqual(run("--status", str(status)).returncode, 2)
            status.write_text("[]")
            self.assertEqual(run("--status", str(status)).returncode, 2)
            link = d / "l.html"; link.symlink_to(out)
            self.assertEqual(run("--out", str(link)).returncode, 2)
            r = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "guided-app"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn("<!doctype html>", r.stdout)

    def test_journey_stage_maps_to_conservative_statuses(self):
        def journey(stage, **extra):
            return {"schema": "onecompany.first-run-journey.v1", "read_only": True,
                    "approval": "NOT_GRANTED", "stage": stage, **extra}
        expected = {
            "BLOCKED": {"discovery": "error"},
            "NEEDS_PRODUCT_BRIEF": {"discovery": "ready"},
            "NEEDS_OWNER_ANSWERS": {"discovery": "ready", "brief": "ready"},
            "PROPOSAL_READY_NOT_APPROVED": {"discovery": "ready", "brief": "ready", "build": "ready"},
        }
        for stage, statuses in expected.items():
            self.assertEqual(guided_app.statuses_from_journey(journey(stage)), statuses)
            page = re.sub(r"<style>.*?</style>", "", guided_app.render(guided_app.statuses_from_journey(journey(stage))), flags=re.S).lower()
            for word in ("complete", "done", "success", "passed", "all set", "approved"):
                self.assertNotIn(word, page)
            self.assertEqual(page.count('data-state="empty"'), len(guided_app.SCREENS) - len(statuses))
        bad = [journey("DONE"), journey(None), journey("BLOCKED", read_only=False),
               journey("BLOCKED", approval="GRANTED"), {**journey("BLOCKED"), "schema": "x"}, [], "BLOCKED"]
        for item in bad:
            with self.assertRaises(ValueError):
                guided_app.statuses_from_journey(item)

    def test_cli_journey_file_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        good = {"schema": "onecompany.first-run-journey.v1", "read_only": True,
                "approval": "NOT_GRANTED", "stage": "BLOCKED"}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            j = d / "j.json"; j.write_text(json.dumps(good))
            r = run("--journey", str(j))
            self.assertEqual(r.returncode, 0)
            self.assertIn('data-state="error"', r.stdout)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--journey", str(j), "--status", str(status)).returncode, 2)
            self.assertEqual(run("--journey", str(d / "missing.json")).returncode, 2)
            j.write_text("not json")
            self.assertEqual(run("--journey", str(j)).returncode, 2)
            j.write_text(json.dumps({**good, "stage": "DONE"}))
            self.assertEqual(run("--journey", str(j)).returncode, 2)
            j.write_text(json.dumps({**good, "pad": "x" * guided_app.MAX_JOURNEY_BYTES}))
            self.assertEqual(run("--journey", str(j)).returncode, 2)
            j.write_text(json.dumps(good))
            link = d / "l.json"; link.symlink_to(j)
            self.assertEqual(run("--journey", str(link)).returncode, 2)

    def test_mission_truth_maps_conservatively(self):
        def doc(*states, **extra):
            return {"schema": "onecompany.mission-truth.v1", "authority_granted": False,
                    "work_units": [{"id": f"W{i}", "state": st} for i, st in enumerate(states)], **extra}
        f = guided_app.statuses_from_mission_truth
        self.assertEqual(f(doc("OPEN", "BLOCKED", "VERIFIED_MERGED")), {"mission-control": "ready"})
        self.assertEqual(f(doc("VERIFIED_MERGED", "DRIFT")), {"mission-control": "error"})
        self.assertEqual(f(doc("OPEN", "UNABLE_TO_VERIFY")), {"mission-control": "error"})
        self.assertEqual(f(doc()), {})
        verified = f(doc("VERIFIED_MERGED", all_verified=True))
        page = guided_app.render(verified).lower()
        for word in ("complete", "done", "success", "passed"):
            self.assertNotIn(word, re.sub(r"<style>.*?</style>", "", page, flags=re.S))
        good = doc("OPEN")
        bad = [None, [], {**good, "schema": "x"}, {**good, "authority_granted": True},
               {k: v for k, v in good.items() if k != "authority_granted"},
               {**good, "work_units": {}}, {**good, "work_units": ["OPEN"]},
               {**good, "work_units": [{"id": "a", "state": "DONE"}]},
               {**good, "work_units": [{"id": "a"}]}]
        for item in bad:
            with self.assertRaises(ValueError):
                f(item)

    def test_cli_mission_truth_file_combined_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        good = {"schema": "onecompany.mission-truth.v1", "authority_granted": False,
                "work_units": [{"id": "a", "state": "DRIFT"}]}
        journey = {"schema": "onecompany.first-run-journey.v1", "read_only": True,
                   "approval": "NOT_GRANTED", "stage": "NEEDS_PRODUCT_BRIEF"}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            m = d / "m.json"; m.write_text(json.dumps(good))
            r = run("--mission-truth", str(m))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="mission-control".{0,200}?data-state="error"')
            j = d / "j.json"; j.write_text(json.dumps(journey))
            both = run("--journey", str(j), "--mission-truth", str(m))
            self.assertEqual(both.returncode, 0)
            self.assertEqual(both.stdout.count('data-state="error"'), 1)
            self.assertEqual(both.stdout.count('data-state="ready"'), 1)
            status = d / "s.json"; status.write_text("{}")
            self.assertIn("not both", run("--mission-truth", str(m), "--status", str(status)).stderr)
            self.assertEqual(run("--mission-truth", str(m), "--status", str(status)).returncode, 2)
            self.assertEqual(run("--mission-truth", str(d / "missing.json")).returncode, 2)
            m.write_text("not json")
            self.assertIn("not valid JSON", run("--mission-truth", str(m)).stderr)
            m.write_text(json.dumps({**good, "authority_granted": True}))
            self.assertIn("authority_granted", run("--mission-truth", str(m)).stderr)
            m.write_text(json.dumps({**good, "pad": "x" * guided_app.MAX_JOURNEY_BYTES}))
            self.assertIn("too large", run("--mission-truth", str(m)).stderr)
            m.write_text(json.dumps(good))
            link = d / "l.json"; link.symlink_to(m)
            self.assertIn("symlink", run("--mission-truth", str(link)).stderr)

    def test_journey_rejects_non_regular_files_without_blocking(self):
        import os
        script = str(ROOT / "scripts" / "guided_app.py")
        with tempfile.TemporaryDirectory() as d:
            fifo = Path(d) / "j.fifo"
            os.mkfifo(fifo)
            r = subprocess.run([sys.executable, script, "--journey", str(fifo)],
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 2)
            self.assertIn("regular file", r.stderr)
        if os.path.exists("/dev/zero"):
            r = subprocess.run([sys.executable, script, "--journey", "/dev/zero"],
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 2)

    def test_ac_coverage_maps_only_quality_and_refuses_bad_reports(self):
        good = {"approved": 6, "covered": 2, "declarations": {}, "uncovered": ["a", "b", "c", "d"],
                "uncovered_negative": [], "unknown": []}
        f = guided_app.statuses_from_ac_coverage
        self.assertEqual(f(good), {"quality": "ready"})
        self.assertEqual(f({**good, "approved": 0, "covered": 0, "uncovered": []}), {})
        page = guided_app.render(f({**good, "covered": 6, "uncovered": []})).lower()
        for word in ("complete", "done", "success", "passed"):
            self.assertNotIn(word, re.sub(r"<style>.*?</style>", "", page, flags=re.S))
        bad = [None, [], {**good, "unknown": ["AC-9"]}, {**good, "covered": 3},
               {**good, "approved": True}, {**good, "approved": "6"}, {**good, "covered": -1},
               {**good, "uncovered": "a"}, {**good, "uncovered": [1, 2, 3, 4]},
               {k: v for k, v in good.items() if k != "unknown"}]
        for item in bad:
            with self.assertRaises(ValueError):
                f(item)

    def test_cli_ac_coverage_file_combined_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        good = {"approved": 1, "covered": 0, "uncovered": ["a"], "unknown": []}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            c = d / "c.json"; c.write_text(json.dumps(good))
            r = run("--ac-coverage", str(c))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="quality".{0,200}?data-state="ready"')
            self.assertEqual(r.stdout.count('data-state="ready"'), 1)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--ac-coverage", str(c), "--status", str(status)).returncode, 2)
            c.write_text(json.dumps({**good, "unknown": ["x"]}))
            bad = run("--ac-coverage", str(c))
            self.assertEqual(bad.returncode, 2)
            self.assertIn("unknown criteria", bad.stderr)
            self.assertEqual(run("--ac-coverage", str(d / "missing.json")).returncode, 2)
    def test_team_maps_only_team_and_refuses_bad_proposals(self):
        import team_wizard
        f = guided_app.statuses_from_team
        plan = team_wizard.build_plan(["claude", "chatgpt"])
        self.assertEqual(f(plan), {"team": "ready"})
        solo = team_wizard.build_plan(["claude"])
        self.assertEqual(f(solo), {"team": "ready"})
        blocked = {**plan, "assignments": [{**plan["assignments"][0], "actor": team_wizard.BLOCKED}]}
        self.assertEqual(f(blocked), {"team": "error"})
        self.assertEqual(f({**plan, "assignments": []}), {})
        page = guided_app.render(f(plan)).lower()
        for word in ("complete", "done", "success", "passed"):
            self.assertNotIn(word, re.sub(r"<style>.*?</style>", "", page, flags=re.S))
        row = plan["assignments"][0]
        bad = [None, [], {**plan, "authorization": "GRANTED"}, {**plan, "proposal_only": False},
               {**plan, "proposal_only": 1}, {**plan, "additional_spend": 5}, {**plan, "additional_spend": False},
               {**plan, "assignments": "x"}, {**plan, "assignments": [{**row, "status": "QUALIFIED"}]},
               {**plan, "assignments": [{**row, "actor": 7}]}, {**plan, "assignments": ["x"]},
               {k: v for k, v in plan.items() if k != "authorization"}]
        for item in bad:
            with self.assertRaises(ValueError):
                f(item)

    def test_cli_team_file_combined_and_refusals(self):
        import team_wizard
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        plan = team_wizard.build_plan(["claude", "chatgpt"])
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            t = d / "t.json"; t.write_text(json.dumps(plan))
            r = run("--team", str(t))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="team".{0,200}?data-state="ready"')
            self.assertEqual(r.stdout.count('data-state="ready"'), 1)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--team", str(t), "--status", str(status)).returncode, 2)
            t.write_text(json.dumps({**plan, "authorization": "GRANTED"}))
            bad = run("--team", str(t))
            self.assertEqual(bad.returncode, 2)
            self.assertIn("NOT_GRANTED", bad.stderr)
            t.write_text('{"proposal_only": true, "proposal_only": true}')
            self.assertEqual(run("--team", str(t)).returncode, 2)
            self.assertEqual(run("--team", str(d / "missing.json")).returncode, 2)

    def test_brief_status_maps_only_brief_and_refuses_bad_summaries(self):
        import brief_status
        f = guided_app.statuses_from_brief_status
        blocked = brief_status._blocked("unsafe_or_malformed_brief", "recreate_saved_brief")
        self.assertEqual(f(blocked), {"brief": "error"})
        incomplete = {"stage": "DRAFT_INCOMPLETE", "missing": ["problem"], "blockers": [],
                      "next_action": "collect_owner_answers", "approved": False}
        self.assertEqual(f(incomplete), {"brief": "ready"})
        full = {**incomplete, "stage": "DRAFT_COMPLETE_NOT_APPROVED", "missing": []}
        self.assertEqual(f(full), {"brief": "ready"})
        page = re.sub(r"<style>.*?</style>", "", guided_app.render(f(full)), flags=re.S).lower()
        for word in ("complete", "done", "success", "approved"):
            self.assertNotIn(word, page)
        bad = [None, [], {**full, "approved": True}, {**full, "approved": None},
               {k: v for k, v in full.items() if k != "approved"}, {**full, "stage": "APPROVED"},
               {**full, "stage": 3}, {**full, "missing": "x"}, {**full, "blockers": [1]},
               {**blocked, "blockers": []}, {**full, "blockers": ["x"]}]
        for item in bad:
            with self.assertRaises(ValueError):
                f(item)

    def test_cli_brief_status_file_combined_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        good = {"stage": "DRAFT_INCOMPLETE", "missing": ["problem"], "blockers": [],
                "next_action": "collect_owner_answers", "approved": False}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            b = d / "b.json"; b.write_text(json.dumps(good))
            r = run("--brief-status", str(b))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="brief".{0,200}?data-state="ready"')
            self.assertEqual(r.stdout.count('data-state="ready"'), 1)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--brief-status", str(b), "--status", str(status)).returncode, 2)
            b.write_text(json.dumps({**good, "approved": True}))
            bad = run("--brief-status", str(b))
            self.assertEqual(bad.returncode, 2)
            self.assertIn("approved must be false", bad.stderr)
            b.write_text('{"stage": "BLOCKED", "stage": "BLOCKED"}')
            self.assertEqual(run("--brief-status", str(b)).returncode, 2)
            self.assertEqual(run("--brief-status", str(d / "missing.json")).returncode, 2)


    PREVIEW = {"schema": "onecompany.local-preview-evidence.v1", "revision": "a" * 40,
               "url": "http://127.0.0.1:8123/", "health": "PASS", "scope": "local_disposable",
               "deployable": False}

    def test_preview_evidence_maps_only_preview_and_refuses_bad_evidence(self):
        f = guided_app.statuses_from_preview_evidence
        self.assertEqual(f(self.PREVIEW), {"preview": "ready"})
        self.assertEqual(f({**self.PREVIEW, "url": "http://localhost:80/"}), {"preview": "ready"})
        page = re.sub(r"<style>.*?</style>", "", guided_app.render(f(self.PREVIEW)), flags=re.S).lower()
        for word in ("complete", "done", "success", "approved", "deployed"):
            self.assertNotIn(word, page)
        bad = [None, [], {**self.PREVIEW, "schema": "x"}, {**self.PREVIEW, "revision": "A" * 40},
               {**self.PREVIEW, "revision": "abc"}, {**self.PREVIEW, "revision": 7},
               {**self.PREVIEW, "health": "FAIL"}, {**self.PREVIEW, "scope": "production"},
               {**self.PREVIEW, "deployable": True}, {**self.PREVIEW, "deployable": 0},
               {k: v for k, v in self.PREVIEW.items() if k != "deployable"},
               {**self.PREVIEW, "url": "http://example.com:80/"}, {**self.PREVIEW, "url": "http://127.0.0.1:8123"},
               {**self.PREVIEW, "url": "https://127.0.0.1:8123/"}, {**self.PREVIEW, "url": 5}]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                f(item)

    def test_cli_preview_evidence_file_combined_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            e = d / "e.json"; e.write_text(json.dumps(self.PREVIEW))
            r = run("--preview-evidence", str(e))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="preview".{0,200}?data-state="ready"')
            self.assertEqual(r.stdout.count('data-state="ready"'), 1)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--preview-evidence", str(e), "--status", str(status)).returncode, 2)
            e.write_text(json.dumps({**self.PREVIEW, "deployable": True}))
            bad = run("--preview-evidence", str(e))
            self.assertEqual(bad.returncode, 2)
            self.assertIn("non-deployable", bad.stderr)
            e.write_text('{"schema": "x", "schema": "x"}')
            self.assertEqual(run("--preview-evidence", str(e)).returncode, 2)
            self.assertEqual(run("--preview-evidence", str(d / "missing.json")).returncode, 2)

    ONBOARD = {"journey": {"source": "read_only_onboard_assessment", "proposed_only": True,
                           "application_authorized": False, "actor_qualified": False,
                           "write_lease_granted": False, "path": "adopt", "safety_blockers": []}}

    def _onboard(self, **over):
        return {"journey": {**self.ONBOARD["journey"], **over}}

    def test_onboard_maps_only_welcome_and_discovery_and_refuses_bad_reports(self):
        f = guided_app.statuses_from_onboard
        self.assertEqual(f(self.ONBOARD), {"welcome": "ready", "discovery": "ready"})
        self.assertEqual(f(self._onboard(path="create")), {"welcome": "ready", "discovery": "ready"})
        self.assertEqual(f(self._onboard(safety_blockers=["collision"])), {"welcome": "ready", "discovery": "error"})
        self.assertEqual(f(self._onboard(path="blocked", safety_blockers=["x"])), {"welcome": "error", "discovery": "error"})
        page = re.sub(r"<style>.*?</style>", "", guided_app.render(f(self.ONBOARD)), flags=re.S).lower()
        for word in ("complete", "done", "success", "approved"):
            self.assertNotIn(word, page)
        bad = [None, [], {}, {"journey": []}, self._onboard(source="x"), self._onboard(proposed_only=False),
               self._onboard(application_authorized=True), self._onboard(actor_qualified=True),
               self._onboard(write_lease_granted=1), self._onboard(path="start"), self._onboard(path=None),
               self._onboard(safety_blockers="none"), self._onboard(safety_blockers=[3])]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                f(item)

    def test_cli_onboard_file_combined_and_refusals(self):
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                        capture_output=True, text=True)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            e = d / "o.json"; e.write_text(json.dumps(self.ONBOARD))
            r = run("--onboard", str(e))
            self.assertEqual(r.returncode, 0)
            self.assertRegex(r.stdout, r'id="welcome".{0,200}?data-state="ready"')
            self.assertRegex(r.stdout, r'id="discovery".{0,200}?data-state="ready"')
            self.assertEqual(r.stdout.count('data-state="ready"'), 2)
            status = d / "s.json"; status.write_text("{}")
            self.assertEqual(run("--onboard", str(e), "--status", str(status)).returncode, 2)
            e.write_text(json.dumps(self._onboard(application_authorized=True)))
            bad = run("--onboard", str(e))
            self.assertEqual(bad.returncode, 2)
            self.assertIn("application_authorized must be false", bad.stderr)
            e.write_text('{"journey": {}, "journey": {}}')
            self.assertEqual(run("--onboard", str(e)).returncode, 2)
            self.assertEqual(run("--onboard", str(d / "missing.json")).returncode, 2)


if __name__ == "__main__":
    unittest.main()
