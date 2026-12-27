"""Unit tests for the QA techniques engine. Run: python3 -m unittest -v"""
import csv
import datetime as dt
import os
import unittest

import qa_sentinel as qs
import qa_techniques as qt

HERE = os.path.dirname(os.path.abspath(__file__))
TODAY = dt.date(2026, 12, 28)
with open(os.path.join(HERE, "examples", "brotherhood-listings.csv"),
          encoding="utf-8") as fh:
    ROWS = list(csv.DictReader(fh))


def audit_rules(rows, today):
    rep = qs.Report(generated_at="t")
    qs.check_listings(rows, "test", rep, today)
    return {f.rule for f in rep.findings}


class TestDesign(unittest.TestCase):
    def test_boundary_values(self):
        cases = qt.boundary_values("seats_left")
        self.assertEqual(len(cases), 7)
        by_case = {c["case"]: c for c in cases}
        self.assertEqual(by_case["min-1"]["partition"], "invalid")
        self.assertEqual(by_case["min"]["partition"], "valid")
        self.assertEqual(by_case["max+1"]["partition"], "invalid")

    def test_equivalence_partitions(self):
        parts = qt.equivalence_partitions("hours_week")
        self.assertEqual(len(parts), 5)
        self.assertIn("non-numeric text", {p["partition"] for p in parts})

    def test_domain_check_flags_out_of_range(self):
        rows = [dict(ROWS[0], hours_week="100")]
        findings = qt.check_field_domains(rows, "x")
        self.assertEqual(findings[0]["rule"], "domain-boundary")
        self.assertEqual(qt.check_field_domains(ROWS, "x"), [])

    def test_pairwise_full_coverage_fewer_cases(self):
        factors = {"a": [1, 2, 3], "b": ["x", "y", "z"],
                   "c": [True, False], "d": ["m", "n", "o"]}
        cases = qt.pairwise_cases(factors)
        cov = qt.pairwise_coverage(factors, cases)
        self.assertEqual(cov["coverage_pct"], 100.0)
        self.assertLess(len(cases), cov["full_cartesian_cases"] // 3)

    def test_decision_table(self):
        table = qt.decision_table()
        self.assertEqual(len(table), 16)
        publish = [r for r in table if r["expected"] == "publish"]
        self.assertEqual(len(publish), 1)  # all conditions true

    def test_state_transitions(self):
        self.assertEqual(len(qt.transition_tests()), 16)
        bad = qt.check_transitions([("Role A", "archived", "published")], "x")
        self.assertEqual(bad[0]["rule"], "invalid-transition")
        self.assertEqual(
            qt.check_transitions([("Role A", "draft", "published")], "x"), [])


class TestExecution(unittest.TestCase):
    def test_metamorphic_relations_hold(self):
        results = qt.metamorphic_checks(ROWS, audit_rules, TODAY)
        self.assertTrue(all(r["passed"] for r in results), results)

    def test_fuzzing_no_crashes_deterministic(self):
        result = qt.fuzz_listings(ROWS, audit_rules, TODAY, iterations=200)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["crashes"], 0)

    def test_mutation_score(self):
        result = qt.mutation_score(ROWS, audit_rules, TODAY)
        self.assertGreaterEqual(result["score_pct"], 85.0, result)

    def test_differential_snapshot(self):
        diff = qt.diff_snapshots("386 members\n31 open roles",
                                 "387 members\n31 open roles")
        self.assertEqual(diff["changed"],
                         [{"claim": "members", "before": 386, "after": 387}])

    def test_temporal_boundaries(self):
        cases = {c["case"]: c for c in qt.temporal_cases(TODAY)}
        self.assertEqual(cases["yesterday"]["expected"], "auto-archived")
        self.assertEqual(cases["today"]["apply_by"], "2026-12-28")


class TestAnalysis(unittest.TestCase):
    def test_profile(self):
        profile = qt.profile_rows(ROWS)
        self.assertEqual(profile["rows"], 6)
        self.assertEqual(profile["columns"]["title"]["distinct"], 6)
        self.assertEqual(profile["columns"]["stipend_inr_month"]["distinct"], 1)

    def test_outliers(self):
        self.assertEqual(qt.iqr_outliers([10, 11, 10, 12, 11, 10, 500]), [500])
        self.assertEqual(qt.iqr_outliers([1, 1, 1, 1]), [])

    def test_fuzzy_duplicates(self):
        rows = [{"title": "Graphic Design Intern"},
                {"title": "Graphic Design Interns"},
                {"title": "Hardware Engineering Intern"}]
        findings = qt.fuzzy_duplicates(rows, "x")
        self.assertEqual(len(findings), 1)
        self.assertEqual(qt.levenshtein("kitten", "sitting"), 3)

    def test_contrast_ratio_wcag(self):
        self.assertEqual(qt.contrast_ratio("#000000", "#ffffff"), 21.0)
        self.assertLess(qt.contrast_ratio("#aaaaaa", "#ffffff"), 4.5)

    def test_deep_html_checks(self):
        raw = ('<html><head></head><body style="color:#aaaaaa;background:#ffffff">'
               '<a href="http://x.example" target="_blank">x</a>'
               '<div tabindex="3">y</div></body></html>')
        rules = {f["rule"] for f in qt.check_html_deep(raw, "x")}
        self.assertTrue({"wcag-contrast", "security-noopener",
                         "security-mixed-content", "focus-tabindex",
                         "seo-canonical", "seo-og"} <= rules)

    def test_risk_prioritisation_orders_by_rpn(self):
        findings = [{"rule": "singular-grammar"}, {"rule": "expired-deadline"}]
        backlog = qt.prioritise(findings)
        self.assertEqual(backlog[0]["rule"], "expired-deadline")
        self.assertGreater(backlog[0]["rpn"], backlog[1]["rpn"])

    def test_run_all_orchestration(self):
        rep = qs.audit([os.path.join(HERE, "examples", "brotherhood-listings.csv")],
                       TODAY)
        from dataclasses import asdict
        result = qt.run_all(rep.listing_rows, [], [asdict(f) for f in rep.findings],
                            audit_rules, TODAY, fuzz_iterations=50)
        self.assertEqual(len(result["techniques_applied"]), 20)
        self.assertEqual(result["pairwise"]["coverage_pct"], 100.0)
        self.assertGreater(len(result["test_design_cases"]), 50)
        self.assertTrue(result["fuzzing"]["passed"])


if __name__ == "__main__":
    unittest.main()
