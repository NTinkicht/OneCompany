import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import guided_app  # noqa: E402


def journey(stage="BLOCKED", **extra):
    return {"schema": "onecompany.first-run-journey.v1", "read_only": True, "approval": "NOT_GRANTED",
            "stage": stage, **extra}


def brief(stage="DRAFT_INCOMPLETE", **extra):
    return {"stage": stage, "approved": False, "missing": [], "blockers": [], **extra}


def team(*rows, **extra):
    return {"proposal_only": True, "authorization": "NOT_GRANTED", "additional_spend": 0,
            "assignments": [{"role": r, "actor": a, "status": "UNQUALIFIED"} for r, a in rows], **extra}


class TeamDetailTests(unittest.TestCase):
    def test_count_and_blocked_roles_and_bounds(self):
        data = team(("implementer", "codex"), ("independent_reviewer", "BLOCKED: no reviewer"))
        self.assertEqual(guided_app.details_from_team(data),
                         {"team": ["2 proposed assignments, none qualified", "Blocked role: independent_reviewer"]})
        many = team(*[(f"r{i}", "BLOCKED") for i in range(20)])
        self.assertEqual(len(guided_app.details_from_team(many)["team"]), 1 + guided_app.MAX_DETAIL_ITEMS)
        self.assertEqual(guided_app.details_from_team(team()), {})  # positive control: nothing proposed

    def test_escaped_and_wired_and_bad_proposal_refused(self):
        page = guided_app.render(details=guided_app.details_from_team(team(("<b>x</b>\x1b", "BLOCKED"))))
        self.assertNotIn("<b>x", page)
        self.assertIn("&lt;b&gt;", page)
        self.assertNotIn("\x1b", page)
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "t.json"
            good.write_text(json.dumps(team(("implementer", "codex"))), encoding="utf-8")
            details: dict = {}
            self.assertEqual(guided_app.collect_statuses(None, None, None, team=str(good), details=details), {"team": "ready"})
            self.assertEqual(details["team"], ["1 proposed assignments, none qualified"])
            good.write_text(json.dumps(team(("implementer", "codex"), authorization="GRANTED")), encoding="utf-8")
            with self.assertRaises(ValueError):
                guided_app.collect_statuses(None, None, None, team=str(good), details={})


class BriefStatusDetailTests(unittest.TestCase):
    def test_blockers_then_missing_are_listed_and_bounded(self):
        data = brief("BLOCKED", blockers=["Brief file unreadable"], missing=["outcome"])
        self.assertEqual(guided_app.details_from_brief_status(data),
                         {"brief": ["Blocked: Brief file unreadable", "Still needed: outcome"]})
        many = brief(missing=[f"m{i}" for i in range(20)])
        self.assertEqual(len(guided_app.details_from_brief_status(many)["brief"]), guided_app.MAX_DETAIL_ITEMS)
        self.assertEqual(guided_app.details_from_brief_status(brief()), {})  # positive control: nothing to say

    def test_text_is_escaped_and_control_chars_dropped(self):
        details = guided_app.details_from_brief_status(brief(missing=["<script>x</script>\x1b[31m" + "A" * 500]))
        self.assertLessEqual(len(details["brief"][0]), len("Still needed: ") + guided_app.MAX_DETAIL_CHARS)
        page = guided_app.render(details=details)
        self.assertNotIn("<script", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("\x1b", page)

    def test_collect_statuses_wires_details_and_still_refuses_bad_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "b.json"
            good.write_text(json.dumps(brief(missing=["audience"])), encoding="utf-8")
            details: dict = {}
            self.assertEqual(guided_app.collect_statuses(None, None, None, brief_status=str(good), details=details),
                             {"brief": "ready"})
            self.assertEqual(details["brief"], ["Still needed: audience"])
            self.assertIn("<li>Still needed: audience</li>", guided_app.build_page(None, None, None, brief_status=str(good)))
            bad = Path(tmp) / "x.json"
            bad.write_text(json.dumps(brief(approved=True, missing=["audience"])), encoding="utf-8")
            with self.assertRaises(ValueError):
                guided_app.collect_statuses(None, None, None, brief_status=str(bad), details={})


class JourneyDetailTests(unittest.TestCase):
    def test_blockers_and_missing_answers_become_reasons(self):
        data = journey(blockers=["Cannot onboard the source repo"], missing_required_answers=["outcome", "audience"])
        details = guided_app.details_from_journey(data)
        self.assertEqual(details["discovery"], ["Cannot onboard the source repo"])
        self.assertEqual(details["brief"], ["Answer still needed: audience", "Answer still needed: outcome"])
        page = guided_app.render(guided_app.statuses_from_journey(data), details=details)
        self.assertIn("<li>Cannot onboard the source repo</li>", page)
        self.assertIn("<li>Answer still needed: first feature</li>", guided_app.render(
            details=guided_app.details_from_journey(journey(missing_required_answers=["first_feature"]))))
        self.assertNotIn('class="reasons"', guided_app.render())  # positive control: none without input

    def test_reason_text_is_escaped_bounded_and_allow_listed(self):
        evil = '<script>alert(1)</script>\x1b[31m' + "A" * 500
        details = guided_app.details_from_journey(journey(
            blockers=[evil] + [f"b{i}" for i in range(20)], missing_required_answers=["<img src=x>", "problem"]))
        self.assertEqual(len(details["discovery"]), guided_app.MAX_DETAIL_ITEMS)
        self.assertLessEqual(len(details["discovery"][0]), guided_app.MAX_DETAIL_CHARS)
        self.assertEqual(details["brief"], ["Answer still needed: problem"])
        page = guided_app.render(details=details)
        self.assertNotIn("<script", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("\x1b", page)
        self.assertNotIn("<img", page)

    def test_build_shows_bounded_next_action_only_when_build_is_ready(self):
        ready = journey("PROPOSAL_READY_NOT_APPROVED", next_action="Approve one\x1b[0m <b>WU</b>\n" + "x" * 300)
        got = guided_app.details_from_journey(ready)["build"]
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("Next: Approve one"))
        self.assertNotIn("\x1b", got[0])
        self.assertLessEqual(len(got[0]), len("Next: ") + guided_app.MAX_DETAIL_CHARS)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "j.json"
            f.write_text(json.dumps(ready), encoding="utf-8")
            page = guided_app.build_page(None, str(f), None)
            self.assertIn("&lt;b&gt;WU&lt;/b&gt;", page)
            self.assertNotIn("<b>WU</b>", page)
        self.assertNotIn("build", guided_app.details_from_journey(journey("BLOCKED", next_action="Resolve it")))
        self.assertNotIn("build", guided_app.details_from_journey(journey("PROPOSAL_READY_NOT_APPROVED", next_action="  ")))
        with self.assertRaises(ValueError):
            guided_app.details_from_journey(journey("PROPOSAL_READY_NOT_APPROVED", next_action=["x"]))

    def test_malformed_detail_fields_are_refused(self):
        for extra in ({"blockers": "nope"}, {"blockers": [1]}, {"missing_required_answers": {"a": 1}},
                      {"missing_required_answers": [None]}):
            with self.assertRaises(ValueError):
                guided_app.details_from_journey(journey(**extra))

    def test_cli_and_serve_path_show_reasons_and_refuse_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "j.json"
            good.write_text(json.dumps(journey(blockers=["Needs a target copy"])), encoding="utf-8")
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "guided_app.py"), *a],
                                            capture_output=True, text=True)
            ok = run("--journey", str(good))
            self.assertEqual(ok.returncode, 0)
            self.assertIn("<li>Needs a target copy</li>", ok.stdout)
            self.assertIn("<li>Needs a target copy</li>", guided_app.build_page(None, str(good), None))
            bad = Path(tmp) / "b.json"
            bad.write_text(json.dumps(journey(blockers="nope")), encoding="utf-8")
            self.assertEqual(run("--journey", str(bad)).returncode, 2)
            page = guided_app.build_page(None, str(bad), None)  # served: every screen errors, no reasons
            self.assertEqual(page.count('data-state="error"'), len(guided_app.SCREENS))
            self.assertNotIn('class="reasons"', page)


class AcCoverageDetailTests(unittest.TestCase):
    REPORT = {"approved": 3, "covered": 1, "uncovered": ["AC-1", "<b>AC-2</b>\x1b[0m"], "unknown": []}

    def test_quality_shows_counts_and_escaped_bounded_ids(self):
        details = guided_app.details_from_ac_coverage(self.REPORT)
        self.assertEqual(details["quality"][0], "Covered 1 of 3 approved acceptance criteria")
        self.assertEqual(details["quality"][1], "Not covered: AC-1")
        page = guided_app.render(guided_app.statuses_from_ac_coverage(self.REPORT), details=details)
        self.assertIn("<li>Covered 1 of 3 approved acceptance criteria</li>", page)
        self.assertIn("&lt;b&gt;AC-2&lt;/b&gt;", page)
        self.assertNotIn("<b>AC-2", page)
        self.assertNotIn("\x1b", page)
        many = {**self.REPORT, "approved": 30, "covered": 0, "uncovered": [f"AC-{i}" for i in range(30)]}
        self.assertEqual(len(guided_app.details_from_ac_coverage(many)["quality"]), 1 + guided_app.MAX_DETAIL_ITEMS)
        long_id = guided_app.details_from_ac_coverage({**many, "uncovered": ["A" * 500]})["quality"][1]
        self.assertEqual(len(long_id), len("Not covered: ") + guided_app.MAX_DETAIL_CHARS)

    def test_no_approved_criteria_shows_nothing_and_bad_reports_stay_refused(self):
        self.assertEqual(guided_app.details_from_ac_coverage({"approved": 0, "covered": 0, "uncovered": [], "unknown": []}), {})
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.json"
            good.write_text(json.dumps(self.REPORT), encoding="utf-8")
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({**self.REPORT, "uncovered": ["AC-1", 7]}), encoding="utf-8")
            cmd = [sys.executable, str(ROOT / "scripts" / "guided_app.py"), "--ac-coverage"]
            ok = subprocess.run(cmd + [str(good)], capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0)
            self.assertIn("Covered 1 of 3 approved acceptance criteria", ok.stdout)
            refused = subprocess.run(cmd + [str(bad)], capture_output=True, text=True)
            self.assertEqual(refused.returncode, 2)
            self.assertNotIn("Covered", refused.stdout)




def truth(*rows):
    return {"schema": guided_app.MISSION_SCHEMA, "authority_granted": False,
            "work_units": [{"id": i, "state": s} for i, s in rows]}


class MissionTruthDetailTests(unittest.TestCase):
    def test_counts_and_unverified_ids_listed_and_bounded(self):
        data = truth(("a-1", "OPEN"), ("a-2", "OPEN"), ("b-1", "DRIFT"), ("c-1", "BLOCKED"), ("d-1", "UNABLE_TO_VERIFY"))
        lines = guided_app.details_from_mission_truth(data)["mission-control"]
        self.assertEqual(lines[0], "Work units: 1 blocked, 1 drift, 2 open, 1 unable to verify")
        self.assertEqual(lines[1:], ["Blocked: c-1", "Drift: b-1", "Unable to verify: d-1"])
        many = truth(*[(f"w{i}", "DRIFT") for i in range(20)])
        self.assertEqual(len(guided_app.details_from_mission_truth(many)["mission-control"]), 1 + guided_app.MAX_DETAIL_ITEMS)
        self.assertEqual(guided_app.details_from_mission_truth(truth(("a", "VERIFIED_MERGED"))),
                         {"mission-control": ["Work units: 1 verified merged"]})  # positive control: no ids
        self.assertEqual(guided_app.details_from_mission_truth(truth()), {})

    def test_malformed_id_ignored_not_echoed_and_no_complete_wording(self):
        data = truth(("<script>x</script>", "DRIFT"), ("ok-1", "DRIFT"), ("x\x1b[31m", "BLOCKED"))
        details = guided_app.details_from_mission_truth(data)
        self.assertEqual(details["mission-control"][1:], ["Drift: ok-1"])
        page = guided_app.render(guided_app.statuses_from_mission_truth(data), details=details)
        self.assertNotIn("<script", page)
        self.assertNotIn("\x1b", page)
        self.assertIn("<li>Drift: ok-1</li>", page)
        self.assertNotIn("complete", "".join(details["mission-control"]).lower())

    def test_collect_statuses_wires_details_and_still_refuses_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "m.json"
            good.write_text(json.dumps(truth(("b-1", "DRIFT"))), encoding="utf-8")
            details: dict = {}
            self.assertEqual(guided_app.collect_statuses(None, None, str(good), details=details), {"mission-control": "error"})
            self.assertEqual(details["mission-control"], ["Work units: 1 drift", "Drift: b-1"])
            bad = Path(tmp) / "x.json"
            bad.write_text(json.dumps(truth(("b-1", "NOPE"))), encoding="utf-8")
            with self.assertRaises(ValueError):
                guided_app.collect_statuses(None, None, str(bad), details={})


def onboard(**over):
    j = {"source": "read_only_onboard_assessment", "proposed_only": True, "application_authorized": False,
         "actor_qualified": False, "write_lease_granted": False, "path": "create", "safety_blockers": []}
    return {"journey": {**j, **over}}


PREVIEW = {"schema": "onecompany.local-preview-evidence.v1", "revision": "b" * 40, "health": "PASS",
           "scope": "local_disposable", "deployable": False, "url": "http://127.0.0.1:8000/"}


class OnboardPreviewDetailTests(unittest.TestCase):
    def test_onboard_path_and_bounded_blockers(self):
        self.assertEqual(guided_app.details_from_onboard(onboard()), {"welcome": ["Path: create"]})  # positive control
        data = onboard(path="blocked", safety_blockers=["a\x1b<b>", "", *[f"b{i}" for i in range(9)]])
        out = guided_app.details_from_onboard(data)
        self.assertEqual(out["welcome"], ["Path: blocked"])
        self.assertEqual(len(out["discovery"]), guided_app.MAX_DETAIL_ITEMS)
        self.assertEqual(out["discovery"][0], "Safety blocker: a <b>")
        page = guided_app.render(details=out)
        self.assertIn("&lt;b&gt;", page)
        self.assertNotIn("\x1b", page)

    def test_preview_revision_and_local_only_wording(self):
        out = guided_app.details_from_preview_evidence(PREVIEW)
        self.assertEqual(out, {"preview": ["Revision: " + "b" * 40, "Local disposable preview, not deployable"]})
        page = guided_app.render({"preview": "ready"}, details=out)
        self.assertIn("Revision: " + "b" * 40, page)
        self.assertNotIn("complete", page.lower().replace("not complete", ""))

    def test_collect_statuses_merges_with_journey_and_refuses_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            j, o, p = (Path(tmp) / n for n in ("j.json", "o.json", "p.json"))
            j.write_text(json.dumps(journey(blockers=["from journey"])), encoding="utf-8")
            o.write_text(json.dumps(onboard(safety_blockers=["from onboard"])), encoding="utf-8")
            p.write_text(json.dumps(PREVIEW), encoding="utf-8")
            details: dict = {}
            guided_app.collect_statuses(None, str(j), None, preview_evidence=str(p), onboard=str(o), details=details)
            self.assertEqual(details["discovery"], ["from journey", "Safety blocker: from onboard"])
            self.assertEqual(details["welcome"], ["Path: create"])
            self.assertEqual(details["preview"][0], "Revision: " + "b" * 40)
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({**PREVIEW, "deployable": True}), encoding="utf-8")
            with self.assertRaises(ValueError):
                guided_app.collect_statuses(None, None, None, preview_evidence=str(bad), details={})
            bad.write_text(json.dumps(onboard(path="start")), encoding="utf-8")
            with self.assertRaises(ValueError):
                guided_app.collect_statuses(None, None, None, onboard=str(bad), details={})


if __name__ == "__main__":
    unittest.main()
