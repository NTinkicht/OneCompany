"""OC-P0-06: each fresh-review ruleset flag is required on its own.

`strict_merge_platform_enforcement` only accepts a branch whose pull_request
rule dismisses stale approvals on push, requires approval of the last push,
requires review threads (conversations) to be resolved and requires at least
one approval. The existing ruleset tests toggle these flags together; these
vectors drop each one independently so no single check can be removed
unnoticed.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from github_controls import _pull_request_rule_is_fresh_review

FLAGS = (
    "dismiss_stale_reviews_on_push",
    "require_last_push_approval",
    "required_review_thread_resolution",
)


def rule(**parameters) -> dict:
    params = {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": True,
        "require_last_push_approval": True,
        "required_review_thread_resolution": True,
    }
    params.update(parameters)
    return {"type": "pull_request", "parameters": params}


class FreshReviewRuleVectors(unittest.TestCase):
    def test_positive_control_is_fresh(self):
        self.assertTrue(_pull_request_rule_is_fresh_review(rule()))
        self.assertTrue(_pull_request_rule_is_fresh_review(rule(required_approving_review_count=2)))

    def test_each_flag_false_or_missing_is_not_fresh(self):
        for flag in FLAGS:
            with self.subTest(flag=flag, value=False):
                self.assertFalse(_pull_request_rule_is_fresh_review(rule(**{flag: False})))
            with self.subTest(flag=flag, value="missing"):
                missing = rule()
                del missing["parameters"][flag]
                self.assertFalse(_pull_request_rule_is_fresh_review(missing))

    def test_truthy_non_bool_flags_are_not_fresh(self):
        for flag in FLAGS:
            for value in ("true", 1, [True], {"enabled": True}):
                with self.subTest(flag=flag, value=value):
                    self.assertFalse(_pull_request_rule_is_fresh_review(rule(**{flag: value})))

    def test_conversation_resolution_alone_missing_is_not_fresh(self):
        # Required conversations resolved is part of the OC-P0-06 row text.
        self.assertFalse(
            _pull_request_rule_is_fresh_review(rule(required_review_thread_resolution=False))
        )

    def test_approval_count_must_be_an_exact_positive_int(self):
        for value in (0, -1, True, 1.0, "1", None):
            with self.subTest(value=value):
                self.assertFalse(
                    _pull_request_rule_is_fresh_review(rule(required_approving_review_count=value))
                )

    def test_wrong_type_or_malformed_parameters_are_not_fresh(self):
        self.assertFalse(
            _pull_request_rule_is_fresh_review(dict(rule(), type="required_status_checks"))
        )
        self.assertFalse(_pull_request_rule_is_fresh_review({"type": "pull_request"}))
        self.assertFalse(
            _pull_request_rule_is_fresh_review({"type": "pull_request", "parameters": []})
        )


if __name__ == "__main__":
    unittest.main()
