"""Synthetic-snapshot regression tests (no Dupaco crawl data).

These use tiny made-up pages under the Dupaco host so extractors run, but every
number and date is invented. Failures here mean the temporal / qualifier /
expiry / refusal logic is wrong — not that a public-eval fixture changed.
"""
from __future__ import annotations

import re
import unittest

from helpers import assert_grounded, assert_refusal, build, numbers, snapshot


RATES_MD = """
# Rates

Special Certificates

| Certificate | Dividend Rate | Annual Percentage Yield (APY) | Min. to Earn |
| --- | --- | --- | --- |
| 17 Month Fixed Jumbo Certificate Special | 4.15% | 4.20% | $100,000.00 |
| 17 Month Fixed Certificate Special | 4.06% | 4.10% | $1,000.00 |
| 10 Month Fixed Jumbo Certificate Special | 3.96% | 4.00% | $100,000.00 |

Rates are effective as of 09/01/2026 and are subject to change without notice.

Share Savings

| Account Type | Balance Tier | Dividend Rate | Annual Percentage Yield (APY) | Min. to Open | Min. to Earn |
| --- | --- | --- | --- | --- | --- |
| Share Savings | $25,000+ | 0.20% | 0.20% | $25.00 | $25,000.00 |
| Share Savings | $10,000 – $24,999.99 | 0.15% | 0.15% | $25.00 | $10,000.00 |
| Share Savings | $2,500 – $9,999.99 | 0.10% | 0.10% | $25.00 | $2,500.00 |
| Share Savings | $0 – $99.99 | 0.00% | 0.00% | $25.00 | $0.00 |

Auto & Motorcycle Loans

| Loan Program | Term | Annual Percentage Rate (As Low As) |
| --- | --- | --- |
| 2024-27 Model Year | 60 Months | 5.39% APR |
| 2024-27 Model Year | 84 Months | 5.59% APR |
| 2021-23 Model Year | 60 Months | 5.64% APR |

Home Loans - Purchase

| Program | Rate | Points | APR | Payment Example |
| --- | --- | --- | --- | --- |
| Purchase: 30-Year Fixed Conventional $832,750 or less | 7.25% | 0 | 7.29% | $5,680.83 |
| Purchase: 30-Year Fixed Conventional $300,000 or less | 7.25% | 0 | 7.32% | $2,046.53 |
| Purchase: 30-Year Fixed Conventional $100,000 or less | 7.13% | 0 | 7.27% | $673.80 |

Rates are effective as of 09/25/2026.

Home Loans - Refinance

| Program | Rate | Points | APR | Payment Example |
| --- | --- | --- | --- | --- |
| Refinance: 30-Year Fixed Conventional $832,750 or less | 7.25% | 0 | 7.30% | $5,680.83 |
| Refinance: 30-Year Fixed Conventional $300,000 or less | 7.25% | 0 | 7.33% | $2,046.53 |
| Refinance: 30-Year Fixed Conventional $100,000 or less | 7.13% | 0 | 7.28% | $673.80 |

Rates are effective as of 09/25/2026.
"""

PROMO_MD = """
# Promo

Summer special: 6-month certificate APY 2.95% (offer ended 2025-09-30)
"""

CERTS_V1 = """
# Certificates

| Certificate | Dividend Rate | Annual Percentage Yield (APY) | Min. to Earn |
| --- | --- | --- | --- |
| 6 Month Fixed Certificate Special | 2.90% | 2.95% | $1,000.00 |

Rates are effective as of 01/05/2026.
"""

CERTS_V2 = """
# Certificates

| Certificate | Dividend Rate | Annual Percentage Yield (APY) | Min. to Earn |
| --- | --- | --- | --- |
| 6 Month Fixed Certificate Special | 3.45% | 3.50% | $1,000.00 |

Rates are effective as of 03/01/2026.
"""

RETIREMENT_ONLY = """
# Retirement rates (only on this page)

| Certificate | Dividend Rate | Annual Percentage Yield (APY) | Min. to Earn |
| --- | --- | --- | --- |
| Traditional: 10 Month Fixed Jumbo Special | 3.50% | 3.55% | $100,000.00 |
"""


class QualifiersAndMetrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ks = build(snapshot("s1", "2026-09-28", {
            "/rates": ("Rates", RATES_MD),
            "/personal/savings-account": ("Savings", RATES_MD),
            "/personal/loans/home-loans": ("Home Loans", RATES_MD),
            "/personal/loans/auto-motorcycle-loans": ("Auto", RATES_MD),
        }))

    def test_dividend_rate_not_apy_for_jumbo_cd(self):
        a = self.ks.answer("What is the dividend rate on the 17-month jumbo special certificate?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.15", a.text)
        self.assertNotIn("4.20", a.text)
        assert_grounded(self, self.ks, a)

    def test_apy_still_available_when_asked(self):
        a = self.ks.answer("What is the APY on the 17-month jumbo special certificate?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.20", a.text)
        self.assertNotIn("4.15%", a.text.replace("4.15% dividend", ""))  # apy answer shouldn't lead with dividend

    def test_refinance_apr_amount_tier(self):
        a = self.ks.answer("What's the APR on a $300,000 30-year refinance mortgage?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("7.33", a.text)
        self.assertNotIn("7.32", a.text)  # purchase APR for same amount
        self.assertNotIn("7.27", a.text)
        assert_grounded(self, self.ks, a)

    def test_purchase_rate_not_confused_with_refi(self):
        a = self.ks.answer("What is the interest rate on a $100,000 30-year purchase mortgage?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("7.13", a.text)

    def test_unsupported_model_year_refuses(self):
        a = self.ks.answer("What's the APR for a 60-month auto loan on a 2030 model-year vehicle?")
        assert_refusal(self, a, "What's the APR for a 60-month auto loan on a 2030 model-year vehicle?")

    def test_matching_model_year_works(self):
        a = self.ks.answer("What's the APR for a 60-month auto loan on a 2025 model-year vehicle?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("5.39", a.text)

    def test_balance_15000_is_share_savings_tier(self):
        a = self.ks.answer("What dividend rate do I earn on Share Savings with a $15,000 balance?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("0.15", a.text)
        self.assertNotIn("0.20", a.text)

    def test_balance_boundary_24999_50(self):
        a = self.ks.answer(
            "What dividend rate do I earn on Share Savings with a balance of $24,999.50?"
        )
        self.assertTrue(a.confident, a.text)
        self.assertIn("0.15", a.text)
        self.assertNotIn("0.20", a.text)

    def test_zero_balance_tier(self):
        a = self.ks.answer("What APY do I earn on Share Savings with a $0 balance?")
        self.assertTrue(a.confident, a.text)
        self.assertTrue("0.00" in a.text or "0%" in a.text, a.text)
        self.assertNotIn("0.20", a.text)
        self.assertNotIn("0.15", a.text)

    def test_source_value_change_changes_answer(self):
        """Guard against hard-coded 4.15 / 4.20 answers."""
        md = RATES_MD.replace("4.15%", "9.11%").replace("4.20%", "9.22%")
        ks = build(snapshot("alt", "2026-09-28", {"/rates": ("Rates", md)}))
        a = ks.answer("What is the dividend rate on the 17-month jumbo special certificate?")
        self.assertIn("9.11", a.text)
        self.assertNotIn("4.15", a.text)


class TemporalSemantics(unittest.TestCase):
    def test_deleted_page_not_carried_forward(self):
        """A retirement-only rate present in August must not appear in September
        when that page is gone from the September snapshot."""
        aug = snapshot("04", "2026-08-27", {
            "/rates": ("Rates", CERTS_V2),
            "/personal/retirement": ("Retirement", RETIREMENT_ONLY),
        })
        sep = snapshot("05", "2026-09-28", {
            "/rates": ("Rates", CERTS_V2),
            # retirement page deliberately absent
        })
        ks = build(aug, sep)
        a = ks.answer("What is the APY on the 10-month jumbo special certificate?")
        # September rates page has no 10-month jumbo; retirement page is gone
        self.assertFalse(
            a.confident and "3.55" in a.text,
            f"carried deleted retirement rate into current view: {a.text}",
        )

    def test_as_of_uses_snapshot_on_or_before_date(self):
        ks = build(
            snapshot("01", "2026-01-05", {"/rates": ("Rates", CERTS_V1)}),
            snapshot("02", "2026-03-01", {"/rates": ("Rates", CERTS_V2)}),
        )
        a = ks.answer("What is the 6-month certificate APY?", as_of="2026-01-31")
        self.assertTrue(a.confident, a.text)
        self.assertIn("2.95", a.text)
        self.assertNotIn("3.50", a.text)

        b = ks.answer("What is the 6-month certificate APY?", as_of="2026-03-15")
        self.assertTrue(b.confident, b.text)
        self.assertIn("3.50", b.text)
        self.assertNotIn("2.95", b.text)

    def test_as_of_before_all_snapshots_refuses(self):
        ks = build(snapshot("01", "2026-05-12", {"/rates": ("Rates", CERTS_V1)}))
        a = ks.answer("What is the 6-month certificate APY?", as_of="2020-01-01")
        assert_refusal(self, a, "What is the 6-month certificate APY?")

    def test_as_of_after_newest_uses_latest(self):
        ks = build(
            snapshot("01", "2026-01-05", {"/rates": ("Rates", CERTS_V1)}),
            snapshot("02", "2026-03-01", {"/rates": ("Rates", CERTS_V2)}),
        )
        a = ks.answer("What is the 6-month certificate APY?", as_of="2026-12-01")
        self.assertTrue(a.confident, a.text)
        self.assertIn("3.50", a.text)

    def test_historical_conflict_and_current_winner_agree(self):
        ks = build(
            snapshot("01", "2026-01-05", {"/rates": ("Rates", CERTS_V1)}),
            snapshot("02", "2026-03-01", {"/rates": ("Rates", CERTS_V2)}),
        )
        a = ks.answer("What is the 6-month certificate APY?")
        conflicts = ks.conflicts()
        cd = [c for c in conflicts if "6" in c.topic and ("APY" in c.topic or "apy" in c.topic.lower()
                                                         or "certificate" in c.topic.lower())]
        self.assertTrue(cd, f"expected CD conflict, got {[c.topic for c in conflicts[:10]]}")
        # winner in conflicts should match current answer value
        nums_ans = numbers(a.text)
        self.assertTrue(any(numbers(c.resolution or "") & nums_ans for c in cd),
                        f"conflict winner {[c.resolution for c in cd]} != answer {a.text}")


class Expiration(unittest.TestCase):
    def test_expired_only_evidence_refuses_current(self):
        ks = build(snapshot("01", "2026-01-05", {
            "/promo": ("Promo", PROMO_MD),
        }))
        a = ks.answer("What is the 6-month certificate APY?")
        assert_refusal(self, a, "What is the 6-month certificate APY?")

    def test_expired_promo_loses_to_current_table(self):
        ks = build(snapshot("01", "2026-03-01", {
            "/rates": ("Rates", CERTS_V2),
            "/promo": ("Promo", PROMO_MD),
        }))
        a = ks.answer("What is the 6-month certificate APY?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("3.50", a.text)
        self.assertNotIn("2.95", a.text)

    def test_expired_fact_retained_for_conflicts(self):
        ks = build(snapshot("01", "2026-03-01", {
            "/rates": ("Rates", CERTS_V2),
            "/promo": ("Promo", PROMO_MD),
        }))
        conflicts = ks.conflicts()
        # promo vs current table should surface as a conflict with current winner
        hits = [c for c in conflicts if "2.95" in " ".join(c.values) or "3.50" in " ".join(c.values)
                or "3.5" in " ".join(c.values)]
        self.assertTrue(hits, f"expected promo conflict, got {[c.topic for c in conflicts]}")
        self.assertTrue(any(c.resolution and "3.5" in c.resolution for c in hits))


class RefusalAndGrounding(unittest.TestCase):
    def test_unrelated_quantity_refuses(self):
        ks = build(snapshot("01", "2026-09-28", {
            "/about/disclosures/privacy-policy": (
                "Privacy Policy",
                "# Privacy\n\nWe protect your personal information and share it only as described here.\n",
            ),
            "/rates": ("Rates", CERTS_V2),
        }))
        q = "What is the daily ATM withdrawal limit?"
        a = ks.answer(q)
        assert_refusal(self, a, q)

    def test_confident_answers_have_sources(self):
        ks = build(snapshot("01", "2026-09-28", {"/rates": ("Rates", RATES_MD)}))
        a = ks.answer("What is the APY on the 17-month jumbo special certificate?")
        self.assertTrue(a.confident)
        self.assertTrue(a.sources)
        assert_grounded(self, ks, a)

    def test_paraphrase_consistency(self):
        ks = build(snapshot("01", "2026-09-28", {"/rates": ("Rates", RATES_MD)}))
        a = ks.answer("What is the APY on Dupaco's 17-month special jumbo certificate?")
        b = ks.answer("Current APY for a seventeen month jumbo CD special?")
        self.assertEqual(numbers(a.text), numbers(b.text))

    def test_repeat_consistency(self):
        ks = build(snapshot("01", "2026-09-28", {"/rates": ("Rates", RATES_MD)}))
        q = "What is the dividend rate on the 17-month jumbo special certificate?"
        a = ks.answer(q)
        b = ks.answer(q)
        self.assertEqual(a.text, b.text)
        self.assertEqual(numbers(a.text), numbers(b.text))


class PassageExpiry(unittest.TestCase):
    """Expired / not-yet-effective offers must not leak through raw-text paths."""

    EXPIRED_BONUS = """# Student Loans

Get a $500 bonus with a student loan. Offer ended 2026-08-01.

Our student loans offer flexible repayment options for tuition and fees.
"""

    LIVE_BONUS = """# Student Loans

Get a $500 bonus with a student loan. Offer ended 2026-12-31.

Our student loans offer flexible repayment options for tuition and fees.
"""

    FUTURE_BONUS = """# Student Loans

Starting 2026-10-15: Get a $200 bonus with a student loan.

Our student loans offer flexible repayment options for tuition and fees.
"""

    def test_expired_offer_not_presented_as_current(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.EXPIRED_BONUS),
        }))
        a = ks.answer("Can I get a bonus with a student loan?")
        self.assertFalse(a.confident and "500" in a.text,
                         f"expired bonus presented as current: {a.text}")
        self.assertFalse(a.confident and re.search(r"\byes\b", a.text, re.I)
                         and "bonus" in a.text.lower(),
                         f"confident yes on expired offer: {a.text}")

    def test_historical_as_of_keeps_then_valid_offer(self):
        ks = build(snapshot("03", "2026-07-15", {
            "/personal/loans/student-loans": ("Student Loans", self.EXPIRED_BONUS),
        }))
        a = ks.answer("Can I get a bonus with a student loan?", as_of="2026-07-15")
        self.assertTrue(a.confident, a.text)
        self.assertIn("500", a.text)
        assert_grounded(self, ks, a)

    def test_future_effective_offer_hidden_until_start(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.FUTURE_BONUS),
        }))
        a = ks.answer("Can I get a bonus with a student loan?")
        self.assertFalse(a.confident and "200" in a.text,
                         f"future bonus presented early: {a.text}")

        b = ks.answer("Can I get a bonus with a student loan?", as_of="2026-10-20")
        self.assertTrue(b.confident, b.text)
        self.assertIn("200", b.text)

    def test_expiry_between_crawls_uses_ref_date(self):
        july = snapshot("03", "2026-07-15", {
            "/personal/loans/student-loans": ("Student Loans", self.EXPIRED_BONUS),
        })
        sep = snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.EXPIRED_BONUS),
        })
        ks = build(july, sep)
        cur = ks.answer("Can I get a bonus with a student loan?")
        self.assertFalse(cur.confident and "500" in cur.text, cur.text)
        hist = ks.answer("Can I get a bonus with a student loan?", as_of="2026-07-15")
        self.assertTrue(hist.confident, hist.text)
        self.assertIn("500", hist.text)

    def test_unrelated_valid_section_still_usable(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.EXPIRED_BONUS),
        }))
        a = ks.answer("What repayment options do student loans have?")
        self.assertTrue(a.confident, a.text)
        self.assertRegex(a.text.lower(), r"flexible|repay|tuition")
        self.assertNotIn("500", a.text)
        assert_grounded(self, ks, a)

    def test_live_offer_still_answers(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.LIVE_BONUS),
        }))
        a = ks.answer("Can I get a bonus with a student loan?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("500", a.text)


class ProductEvidence(unittest.TestCase):
    """Product-page title match is not enough for specific property questions."""

    THIN = """# Student Loans

Our student loans offer flexible repayment options. Contact us to learn more.
"""

    WITH_MAX = """# Student Loans

Our student loans offer flexible repayment options.

The maximum amount you can borrow with a student loan is $50,000.
"""

    def test_unsupported_maximum_refuses(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.THIN),
        }))
        q = "What is the maximum amount I can borrow with a student loan?"
        a = ks.answer(q)
        assert_refusal(self, a, q)
        self.assertNotRegex(a.text, r"(?i)\byes\b")

    def test_supported_maximum_answers(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.WITH_MAX),
        }))
        a = ks.answer("What is the maximum amount I can borrow with a student loan?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("50,000", a.text.replace("50000", "50,000"))
        self.assertTrue("50000" in numbers(a.text) or "50" in a.text)
        assert_grounded(self, ks, a)

    def test_maximum_value_is_evidence_driven(self):
        md = self.WITH_MAX.replace("$50,000", "$77,000")
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", md),
        }))
        a = ks.answer("What is the maximum amount I can borrow with a student loan?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("77,000", a.text.replace("77000", "77,000"))
        self.assertNotIn("50,000", a.text)
        self.assertNotIn("50000", "".join(ch for ch in a.text if ch.isdigit() or ch == ","))

    def test_product_availability_still_yes(self):
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", self.THIN),
        }))
        a = ks.answer("Do you offer student loans?")
        self.assertTrue(a.confident, a.text)
        self.assertRegex(a.text, r"(?i)\byes\b")
        self.assertRegex(a.text, r"(?i)student loan")

    def test_descriptive_flexibility_question(self):
        """Availability + description must still surface the product (public dup-101 shape)."""
        md = """# Student Loans

Whether you need to fill the funding gap for college or simplify repayment after
graduation, we have flexible options to help you succeed. No origination fees.
"""
        ks = build(snapshot("05", "2026-09-28", {
            "/personal/loans/student-loans": ("Student Loans", md),
        }))
        a = ks.answer(
            "I'm a student going to a new university - do you have any loan options with flexibility?"
        )
        self.assertTrue(a.confident, a.text)
        self.assertRegex(a.text, r"(?i)student loan")
        self.assertRegex(a.text.lower(), r"flexib")
        assert_grounded(self, ks, a)


class NonJumboAndMetricNegation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ks = build(snapshot("s1", "2026-09-28", {
            "/rates": ("Rates", RATES_MD),
        }))

    def test_non_jumbo_selects_standard_apy(self):
        a = self.ks.answer("What is the APY on the 17-month non-jumbo special certificate?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.10", a.text)
        self.assertNotIn("4.20", a.text)

    def test_non_jumbo_space_and_standard_aliases(self):
        for q in (
            "What is the APY on the 17-month non jumbo special certificate?",
            "What is the APY on the 17-month standard special certificate?",
            "What is the APY on the 17-month not jumbo special certificate?",
        ):
            a = self.ks.answer(q)
            self.assertIn("4.10", a.text, q)
            self.assertNotIn("4.20", a.text, q)

    def test_affirmative_jumbo_preserved(self):
        a = self.ks.answer("What is the APY on the 17-month jumbo special certificate?")
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.20", a.text)
        self.assertNotIn("4.10", a.text)

    def test_ambiguous_jumbo_vs_standard_clarifies(self):
        a = self.ks.answer("What is the APY on the 17-month jumbo or standard special certificate?")
        self.assertFalse(a.confident and "4.20" in a.text and "4.10" not in a.text,
                         f"arbitrarily picked jumbo: {a.text}")
        # Either clarifies, or reports both / asks — must not silently pick one tier
        if a.confident:
            self.assertTrue(
                ("4.10" in a.text and "4.20" in a.text)
                or re.search(r"standard|jumbo|which|clarify|tier", a.text, re.I),
                a.text,
            )

    def test_dividend_not_apy(self):
        a = self.ks.answer(
            "What is the dividend rate, not APY, on the 17-month jumbo certificate?"
        )
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.15", a.text)
        self.assertNotIn("4.20", a.text)

    def test_apy_not_dividend(self):
        a = self.ks.answer(
            "What is the APY, not dividend rate, on the 17-month jumbo certificate?"
        )
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.20", a.text)
        self.assertNotIn("4.15", a.text)

    def test_both_metrics_still_together(self):
        a = self.ks.answer(
            "What are the dividend rate and APY on the 17-month jumbo special certificate?"
        )
        self.assertTrue(a.confident, a.text)
        self.assertIn("4.15", a.text)
        self.assertIn("4.20", a.text)

    def test_negated_metric_values_are_evidence_driven(self):
        md = RATES_MD.replace("4.15%", "8.01%").replace("4.20%", "8.08%")
        ks = build(snapshot("alt", "2026-09-28", {"/rates": ("Rates", md)}))
        a = ks.answer(
            "What is the dividend rate, not APY, on the 17-month jumbo certificate?"
        )
        self.assertIn("8.01", a.text)
        self.assertNotIn("8.08", a.text)
        self.assertNotIn("4.15", a.text)


if __name__ == "__main__":
    unittest.main()
