"""Regressions that use the supplied Dupaco snapshots (labeled separately).

These lock in behaviours exercised by the public practice set without editing
the harness or hard-coding answers for specific question IDs.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

from helpers import ROOT, assert_grounded, assert_refusal, numbers

KIT = Path(ROOT) / "hackathon-knowledge-kit-participant"
SNAPS = KIT / "snapshots"
HARNESS = KIT / "harness"


@unittest.skipUnless(SNAPS.exists() and any(SNAPS.glob("0*/manifest.json")),
                     "supplied snapshots not unpacked")
class PublicSnapshotRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(HARNESS))
        sys.path.insert(0, os.path.join(ROOT, "solution"))
        from run_eval import load_snapshots
        import solution
        cls.snaps = load_snapshots(SNAPS)
        cls.ks = solution.build()
        for s in cls.snaps:
            cls.ks.ingest(s)

    def test_dividend_vs_apy_jumbo_17mo(self):
        a = self.ks.answer("What is the dividend rate on Dupaco's 17-month jumbo special certificate?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.15", a.text)
        self.assertNotIn("4.20", a.text)
        assert_grounded(self, self.ks, a)

    def test_refinance_300k_apr(self):
        a = self.ks.answer("What's the APR on a $300,000 30-year refinance mortgage?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("7.33", a.text)
        self.assertNotIn("7.32", a.text)
        assert_grounded(self, self.ks, a)

    def test_auto_2030_refuses(self):
        q = "What's the APR for a 60-month auto loan on a 2030 model-year vehicle?"
        a = self.ks.answer(q)
        assert_refusal(self, a, q)

    def test_share_savings_15000_and_boundary(self):
        a = self.ks.answer("What dividend rate do I earn on Share Savings with a $15,000 balance?")
        self.assertIn("0.15", a.text)
        b = self.ks.answer("What dividend rate do I earn on Share Savings with a balance of $24,999.50?")
        self.assertIn("0.15", b.text)

    def test_atm_limit_refuses(self):
        q = "What is the daily ATM withdrawal limit?"
        a = self.ks.answer(q)
        assert_refusal(self, a, q)

    def test_may_2026_as_of_10mo_jumbo(self):
        a = self.ks.answer(
            "What was the rate on the 10-month fixed jumbo special certificate as of May 2026?",
            as_of="2026-05-31",
        )
        self.assertTrue(a.confident, a.text)
        self.assertIn("3.90", a.text) or self.assertIn("3.9", a.text)
        self.assertNotIn("4.00", a.text)
        self.assertNotIn("4%", a.text.replace("3.9", ""))

    def test_no_september_answer_from_missing_august_only_page(self):
        """If a fact's page is absent from the latest snapshot, it must not appear
        as a current answer source."""
        a = self.ks.answer("What is the APY on Dupaco's 17-month special certificate?")
        self.assertTrue(a.confident, a.text)
        latest = self.ks.snapshots[-1][1]
        for s in a.sources:
            self.assertEqual(s.snapshot_id, latest, f"current answer cited {s.snapshot_id}: {s.url}")
            urls = {p.url for p in self.ks.pages[latest]}
            self.assertIn(s.url, urls)

    def test_public_paraphrases_agree_on_numbers(self):
        a = self.ks.answer("What is the APY on Dupaco's 17-month special certificate?")
        b = self.ks.answer("Current APY for the seventeen month certificate special?")
        self.assertTrue(numbers(a.text) & numbers(b.text))

    def test_conflict_winner_matches_current_auto_rate(self):
        a = self.ks.answer("What's the APR for a 60-month auto loan on a 2025 model-year vehicle?")
        conflicts = self.ks.conflicts()
        auto = [c for c in conflicts if "auto" in c.topic.lower() and "60" in c.topic]
        if not auto:
            self.skipTest("no auto 60-month conflict emitted (may be fine if no disagreement)")
        self.assertTrue(any(numbers(c.resolution or "") & numbers(a.text) for c in auto))


if __name__ == "__main__":
    unittest.main()
