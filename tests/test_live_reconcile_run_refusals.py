"""OC-P0-01 verification (#766): command-level refusals of the live-reconcile CLI.

Every vector runs the real ``live_reconcile_run.main`` against the fixture GitHub ``Server``
(no network). Each refusal is paired with a clean positive control built from the same fixture.
"""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_reconcile_run as cli  # noqa: E402
from test_github_bundle_capture import BASE, REPO, SECRET, Server, caller_fields, pull_spec  # noqa: E402
from test_github_pr_observation import NOW  # noqa: E402
from test_github_work_observation import issue  # noqa: E402
from test_live_reconcile_run import gh_runner, inputs  # noqa: E402


def server_with_issues(extra=(), drop=()):
    server = Server()
    pages = copy.deepcopy(server.routes[f"{BASE}/issues"])
    pages = [[i for i in page if i["number"] not in drop] for page in pages]
    pages[-1].extend(extra)
    server.routes[f"{BASE}/issues"] = pages
    return server


def run(server, data=None, repo=REPO):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "in.json"
        path.write_text(json.dumps(data if data is not None else inputs()), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--repo", repo, "--inputs", str(path)], runner=gh_runner(server),
                            clock=lambda: NOW)
    return code, out.getvalue(), err.getvalue()


def snapshot_findings(server, data=None):
    code, out, err = run(server, data)
    return code, json.loads(out)["findings"]["snapshot"], err


class NextAdmissionRefusals(unittest.TestCase):
    def test_clean_control_has_no_snapshot_findings(self):
        code, found, err = snapshot_findings(Server())
        self.assertEqual((0, [], ""), (code, found, err))

    def test_leased_issue_labelled_next_is_refused(self):
        # Issue 1 is leased (control: not labelled NEXT -> clean); labelling it NEXT is incorrect NEXT.
        server = server_with_issues(extra=[issue(1, "l5:next")], drop=(1,))
        code, found, _ = snapshot_findings(server)
        self.assertEqual(1, code)
        self.assertIn("ACTIVE_WORK_IN_NEXT", found)

    def test_blocked_issue_labelled_next_is_ineligible(self):
        server = server_with_issues(extra=[issue(7, "l5:next", "l5:blocked")])
        code, found, _ = snapshot_findings(server)
        self.assertEqual(1, code)
        self.assertIn("INELIGIBLE_NEXT", found)

    def test_owner_gated_issue_labelled_next_is_ineligible(self):
        server = server_with_issues(extra=[issue(8, "l5:next", "l5:owner")])
        code, found, _ = snapshot_findings(server)
        self.assertEqual(1, code)
        self.assertIn("INELIGIBLE_NEXT", found)

    def test_next_issue_with_a_live_pr_binding_is_refused(self):
        # PR 9 is bound to issue 1; making issue 1 NEXT while its PR is open admits a duplicate stream.
        server = server_with_issues(extra=[issue(1, "l5:next")], drop=(1,))
        code, found, _ = snapshot_findings(server, inputs(active_lease_issue_ids=[]))
        self.assertEqual(1, code)
        self.assertIn("ACTIVE_WORK_IN_NEXT", found)

    def test_retired_pilot_issue_labelled_next_is_refused(self):
        code, found, _ = snapshot_findings(Server(), inputs(retired_pilot_issue_ids=[2]))
        self.assertEqual(1, code)
        self.assertIn("RETIRED_PILOT_REACTIVATED", found)
        # Control: the same issue 2 is plainly NEXT and clean when it is not retired.
        code, found, _ = snapshot_findings(Server(), inputs(retired_pilot_issue_ids=[]))
        self.assertEqual((0, []), (code, found))


class DuplicateStreamAndIdentity(unittest.TestCase):
    def test_the_same_pull_listed_twice_is_refused_before_any_verdict(self):
        code, out, err = run(Server(), inputs(pulls=[pull_spec(), pull_spec()]))
        self.assertEqual((2, ""), (code, out))
        self.assertIn("UNABLE TO VERIFY", err)

    def test_repository_identity_mismatch_fails_closed_without_leaking(self):
        # Control: the matching repo passes; a different repo is not served by the fixture (404 body is SECRET).
        self.assertEqual(0, run(Server())[0])
        code, out, err = run(Server(), repo="Other/Repo")
        self.assertEqual((2, ""), (code, out))
        self.assertIn("UNABLE TO VERIFY", err)
        self.assertNotIn(SECRET, err)

    def test_malformed_repo_identity_is_refused_before_any_call(self):
        calls = []
        server = Server()

        def counting(argv):
            calls.append(argv)
            return gh_runner(server)(argv)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "in.json"
            path.write_text(json.dumps(inputs()), encoding="utf-8")
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = cli.main(["--repo", "bad repo; rm -rf /", "--inputs", str(path)], runner=counting)
        self.assertEqual(2, code)
        self.assertEqual([], calls)


class StaleCacheAdverse(unittest.TestCase):
    def test_stale_cached_main_sha_is_reported_with_positive_control(self):
        self.assertEqual(0, run(Server())[0])
        code, out, _ = run(Server(), inputs(main_sha="e" * 40))
        self.assertEqual(1, code)
        self.assertIn("STALE_MAIN", json.loads(out)["findings"]["snapshot"])

    def test_cached_head_for_wrong_pull_identity_is_stale(self):
        code, out, _ = run(Server(), inputs(pulls=[pull_spec(recorded_head_sha="0" * 40)]))
        self.assertEqual(1, code)
        self.assertIn([9, "STALE_PR_HEAD"], json.loads(out)["findings"]["pull_requests"])

    def test_caller_baseline_keys_cannot_be_smuggled(self):
        data = inputs()
        data["observed_at"] = "2099-01-01T00:00:00+00:00"
        code, out, err = run(Server(), data)
        self.assertEqual((2, ""), (code, out))
        self.assertIn("UNABLE TO VERIFY", err)
        self.assertEqual(0, run(Server())[0])  # control


if __name__ == "__main__":
    unittest.main()
