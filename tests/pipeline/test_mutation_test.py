import unittest

from verify_questions.mutation_test import errors_for, mutated, report, verdict


class MutationTest(unittest.TestCase):
    def test_query_reads_the_changed_table_and_only_one_column_changes(self):
        sql = mutated("SELECT * FROM pop.a JOIN pop.ab USING (id) WHERE a.x < 0", "a", ["id", "x"], "x", "-x", 50)
        self.assertIn("FROM pop.a)", sql)                       # the CTE itself reads the real table
        self.assertIn("SELECT * FROM a JOIN pop.ab USING (id)", sql)
        self.assertIn('SELECT "id", CASE WHEN abs(hashtext(ctid::text)::bigint) % 50 = 0 THEN -x ELSE "x" END AS "x"', sql)

    def test_control_changes_nothing(self):
        self.assertNotIn("CASE", mutated("SELECT 1 FROM pop.a", "a", ["id", "x"], None, None, 1))

    def test_every_type_can_go_missing(self):
        for pg_type in ("numeric", "integer", "date", "timestamp without time zone", "text", "boolean", "jsonb"):
            self.assertEqual(errors_for("x", pg_type)["變成空值"], f"NULL::{pg_type}")
        self.assertIn("+ 1)", errors_for("x", "integer")["差一成"])      # 1 * 1.1 would round back to 1
        self.assertIn("+ 0)", errors_for("x", "numeric")["差一成"])

    def test_verdict(self):
        self.assertEqual(verdict([(0, 0), (3, 4)]), "抓到")
        self.assertEqual(verdict([(3, 3)]), "漏掉")
        self.assertEqual(verdict([(0, "DivisionByZero")]), "抓到")
        self.assertEqual(verdict([(0, 0), (0, "timeout")]), "不明")
        self.assertEqual(verdict([]), "漏掉")

    def test_report_lists_missed_errors_but_not_missing_values(self):
        row = {"table": "a", "column": "x", "by": None, "checks": 1}
        text = report([row | {"error": "差一成", "result": "漏掉"}, row | {"error": "變成空值", "result": "漏掉"}])
        self.assertIn("| `a` | x（差一成） |", text)


if __name__ == "__main__":
    unittest.main()
