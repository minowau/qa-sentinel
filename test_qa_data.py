import datetime as dt
import unittest

import qa_data as qd

ROWS = [
    {"id": "1", "city": "Bengaluru", "score": "10", "joined": "2026-12-27"},
    {"id": "2", "city": "Chennai", "score": "20", "joined": "2026-12-26"},
    {"id": "2", "city": "", "score": "999", "joined": "2026-12-26"},
]


class TestProfile(unittest.TestCase):
    def test_types_and_completeness(self):
        p = qd.profile(ROWS)
        self.assertEqual(p["rows"], 3)
        self.assertEqual(p["columns"]["id"]["type"], "integer")
        self.assertEqual(p["columns"]["joined"]["type"], "date")
        self.assertAlmostEqual(p["columns"]["city"]["completeness_pct"], 66.67)

    def test_numeric_outlier(self):
        p = qd.profile([{"x": str(n)} for n in [1, 2, 3, 4, 5, 1000]])
        self.assertEqual(p["columns"]["x"]["numeric"]["outliers_iqr"], 1)

    def test_duplicate_rows(self):
        self.assertEqual(qd.profile([{"a": "1"}, {"a": "1"}])["duplicate_rows"], 1)


class TestContract(unittest.TestCase):
    def run_contract(self, exps):
        return qd.check_contract(ROWS, {"expectations": exps},
                                 today=dt.date(2026, 12, 28))

    def test_not_null_and_unique_fail(self):
        r = self.run_contract([{"type": "not_null", "column": "city"},
                               {"type": "unique", "column": "id"}])
        self.assertEqual([x["passed"] for x in r], [False, False])

    def test_between_and_regex(self):
        r = self.run_contract([
            {"type": "between", "column": "score", "min": 0, "max": 100},
            {"type": "regex", "column": "joined", "pattern": r"\d{4}-\d{2}-\d{2}"}])
        self.assertEqual([x["passed"] for x in r], [False, True])

    def test_freshness_and_referential(self):
        r = self.run_contract([
            {"type": "freshness", "column": "joined", "max_age_days": 7},
            {"type": "referential", "column": "city",
             "reference_values": ["Bengaluru", "Chennai"]}])
        self.assertEqual([x["passed"] for x in r], [True, True])

    def test_in_set_and_row_count(self):
        r = self.run_contract([
            {"type": "in_set", "column": "city", "values": ["Bengaluru"]},
            {"type": "row_count_between", "min": 1, "max": 10}])
        self.assertEqual([x["passed"] for x in r], [False, True])


class TestDrift(unittest.TestCase):
    def test_identical_is_stable(self):
        d = qd.drift(ROWS, ROWS)
        self.assertTrue(all(c["psi"] == 0 for c in d["columns"].values()))

    def test_shifted_distribution_flagged(self):
        base = [{"x": str(n)} for n in range(100)]
        cur = [{"x": str(n + 1000)} for n in range(100)]
        self.assertEqual(qd.drift(base, cur)["columns"]["x"]["band"], "major shift")

    def test_schema_drift(self):
        d = qd.drift([{"a": "1"}], [{"a": "x", "b": "2"}])
        self.assertEqual(d["schema"]["added_columns"], ["b"])
        self.assertIn("a", d["schema"]["retyped_columns"])


if __name__ == "__main__":
    unittest.main()
