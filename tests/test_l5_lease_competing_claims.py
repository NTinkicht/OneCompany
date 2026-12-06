#!/usr/bin/env python3
"""OC-P0-04 (#748): 100+ competing lease claims, stale generations, crash and replay.

Exercises the L5 kernel lease (`scripts/l5_kernel.py`) against its CAS store
contract. The store below forces the worst interleaving: every claimant reads
the same pre-claim snapshot before any claimant writes, so only the CAS can
keep the writers exclusive.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from l5_kernel import (  # noqa: E402
    MemoryCASStore,
    Observation,
    RepoMode,
    acquire,
    attach_intent,
    release,
    renew,
    merge_ok,
    resolve_intent,
)
from test_l5_kernel import merge_snapshot  # noqa: E402

CLAIMANTS = 120
KEY = "repo:wu:OC-P0-04:implement"


class SnapshotReadStore(MemoryCASStore):
    """Every read returns the snapshot taken when ``freeze`` was called."""

    def __init__(self):
        super().__init__()
        self._frozen = None
        self._active = False

    def freeze(self, key):
        self._frozen = self.leases.get(key)
        self._active = True

    def thaw(self):
        self._active = False

    def read(self, key):
        return self._frozen if self._active else super().read(key)


class CompetingLeaseClaimTests(unittest.TestCase):
    def setUp(self):
        self.store = SnapshotReadStore()
        self.assertTrue(self.store.cas_repo_mode("repo", None, RepoMode.NORMAL))
        self.obs = Observation("a" * 40, "b" * 40, "wu", "t")

    def claim_all(self, now):
        self.store.freeze(KEY)
        try:
            results = [
                acquire(self.store, KEY, f"claimant-{i}", self.obs, now_srv=now)
                for i in range(CLAIMANTS)
            ]
        finally:
            self.store.thaw()
        return [r for r in results if r is not None]

    def test_exactly_one_of_120_simultaneous_claims_wins(self):
        winners = self.claim_all(now=1)
        self.assertEqual(len(winners), 1)
        stored = self.store.read(KEY)
        self.assertEqual(stored, winners[0])
        self.assertEqual((stored.epoch, stored.version), (1, 1))

    def test_fresh_claims_while_lease_live_all_refused_then_one_wins_after_expiry(self):
        first = self.claim_all(now=1)[0]
        # Positive control for the refusal: the same call shape succeeds once expired.
        self.assertEqual(self.claim_all(now=first.expires_at - 1), [])
        after = self.claim_all(now=first.expires_at)
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0].epoch, first.epoch + 1)

    def test_stale_generation_cannot_write_after_takeover(self):
        old = self.claim_all(now=1)[0]
        new = self.claim_all(now=old.expires_at)[0]
        self.assertGreater(new.epoch, old.epoch)
        self.assertIsNone(renew(self.store, old, now_srv=old.expires_at))
        self.assertIsNone(attach_intent(self.store, old, "repo", "i", "merge", now_srv=old.expires_at))
        self.assertIsNone(release(self.store, old, now_srv=old.expires_at))
        self.assertIsNone(resolve_intent(self.store, old, "DONE"))
        self.assertEqual(self.store.read(KEY), new)
        # Positive control: the current generation can still act.
        self.assertIsNotNone(attach_intent(self.store, new, "repo", "i", "merge", now_srv=new.acquired_at + 1))

    def test_crash_with_pending_intent_blocks_all_claims_until_resolved(self):
        winner = self.claim_all(now=1)[0]
        pending = attach_intent(self.store, winner, "repo", "i", "merge", now_srv=2)
        self.assertIsNotNone(pending)
        # Crash and restart: no in-memory handles survive, only the durable store.
        restarted = self.store.read(KEY)
        self.assertEqual(restarted, pending)
        self.assertEqual(self.claim_all(now=winner.expires_at + 1000), [])
        # Replay of the same intent on the same lease is refused (one pending intent).
        self.assertIsNone(attach_intent(self.store, pending, "repo", "i", "merge", now_srv=3))
        resolved = resolve_intent(self.store, restarted, "ABORTED")
        self.assertIsNotNone(resolved)
        self.assertIsNone(resolve_intent(self.store, restarted, "DONE"))
        released = release(self.store, resolved, now_srv=winner.expires_at + 1)
        self.assertIsNotNone(released)
        reclaimed = self.claim_all(now=winner.expires_at + 2)
        self.assertEqual(len(reclaimed), 1)
        self.assertEqual(reclaimed[0].epoch, winner.epoch + 1)

    def test_intent_pins_expected_head_and_base_of_its_generation(self):
        winner = self.claim_all(now=1)[0]
        pending = attach_intent(self.store, winner, "repo", "i", "merge", now_srv=2)
        self.assertEqual(pending.intent.expected_head, "a" * 40)
        self.assertEqual(pending.intent.expected_base, "b" * 40)
        self.assertEqual(pending.intent.epoch, winner.epoch)

    def test_expected_head_cas_refuses_moved_head_with_positive_control(self):
        snap = merge_snapshot()
        self.assertEqual(merge_ok(snap), (True, ()))
        moved = {**snap, "expected_head_sha": "c" * 40}
        ok, failures = merge_ok(moved)
        self.assertFalse(ok)
        self.assertIn("EXPECTED_HEAD_MISMATCH", failures)


if __name__ == "__main__":
    unittest.main()
