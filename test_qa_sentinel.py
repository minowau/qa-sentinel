"""Unit tests for QA Sentinel. Run: python3 -m unittest -v"""
import datetime as dt
import os
import unittest

import qa_sentinel as qs

HERE = os.path.dirname(os.path.abspath(__file__))
EX = os.path.join(HERE, "examples")
TODAY = dt.date(2026, 12, 28)


def rules(rep):
    return {f.rule for f in rep.findings}


class TestContent(unittest.TestCase):
    def test_brotherhood_snapshot_real_findings(self):
        rep = qs.audit([os.path.join(EX, "brotherhood-homepage-snapshot.txt")], TODAY)
        self.assertIn("undated-count", rules(rep))       # 31 roles / 387 members
        self.assertIn("singular-grammar", rules(rep))    # 1 posts
        self.assertIn("identical-terms", rules(rep))     # same stipend/seats ×6
        self.assertNotIn("expired-deadline", rules(rep))  # 31 Jan 2027 is future

    def test_expired_deadline(self):
        rep = qs.Report(generated_at="t")
        qs.check_content("Apply by 1 Jan 2020", "x", rep, TODAY)
        self.assertIn("expired-deadline", rules(rep))

    def test_dated_count_is_clean(self):
        rep = qs.Report(generated_at="t")
        qs.check_content("42 members as of 28 Dec 2026\n1 post", "x", rep, TODAY)
        self.assertEqual(rep.findings, [])


class TestHtml(unittest.TestCase):
    def test_broken_page(self):
        rep = qs.audit([os.path.join(EX, "broken-page.fixture")], TODAY)
        for expected in ("a11y-lang", "seo-title", "heading-h1", "heading-order",
                         "a11y-img-alt", "dead-link", "a11y-link-text",
                         "a11y-button-name", "a11y-input-label", "duplicate-id",
                         "placeholder-text", "expired-deadline"):
            self.assertIn(expected, rules(rep), expected)

    def test_clean_page_no_findings(self):
        rep = qs.audit([os.path.join(EX, "clean-page.fixture")], TODAY)
        self.assertEqual(rep.findings, [])


class TestListings(unittest.TestCase):
    def test_brotherhood_listings(self):
        rep = qs.audit([os.path.join(EX, "brotherhood-listings.csv")], TODAY)
        self.assertIn("identical-terms", rules(rep))
        self.assertIn("entity-mismatch", rules(rep))  # Intelligence → Consulting
        self.assertNotIn("csv-missing-field", rules(rep))

    def test_missing_field_and_past_deadline(self):
        rep = qs.Report(generated_at="t")
        qs.check_listings([{"title": "X", "venture": "V", "operating_entity": "",
                            "stipend_inr_month": "1", "location": "R",
                            "duration": "3m", "hours_week": "20",
                            "seats_left": "0", "apply_by": "2020-01-01"}],
                          "x", rep, TODAY)
        self.assertIn("csv-missing-field", rules(rep))
        self.assertIn("expired-deadline", rules(rep))
        self.assertIn("csv-seats", rules(rep))


class TestCli(unittest.TestCase):
    def test_gate_exit_codes(self):
        clean = os.path.join(EX, "clean-page.fixture")
        broken = os.path.join(EX, "broken-page.fixture")
        self.assertEqual(qs.main([clean]), 0)
        self.assertEqual(qs.main([broken]), 1)               # high findings gate
        self.assertEqual(qs.main([broken, "--fail-on", "critical"]), 0)


if __name__ == "__main__":
    unittest.main()
