import unittest

from verify_questions.column_coverage import collect, is_content_table, used_columns

SCHEMA = {"a": ["id", "x", "y", "label"], "b": ["id", "z"]}


class UsedColumnsTest(unittest.TestCase):
    def check(self, sql, *expected):
        self.assertEqual({f"{t}.{c}" for t, c in used_columns(sql, SCHEMA)}, set(expected))

    def test_listed_columns_do_not_count(self):
        self.check("SELECT id, label FROM pop.a WHERE x < 0 ORDER BY y", "a.x")

    def test_listed_columns_of_union_branches_do_not_count(self):
        self.check("SELECT id, label FROM pop.a WHERE x < 0 UNION ALL SELECT id, z FROM pop.b WHERE z IS NULL", "a.x", "b.z")

    def test_subquery_output_counts_only_when_used(self):
        self.check("SELECT * FROM (SELECT id, label, lag(x) OVER (ORDER BY y) AS p FROM pop.a) t WHERE p > 1", "a.x", "a.y")
        self.check("WITH t AS (SELECT id, label, y AS v FROM pop.a) SELECT id, label FROM t WHERE v > 1", "a.y")

    def test_unused_output_is_followed_through_layers(self):
        self.check("WITH t AS (SELECT id, x, y FROM pop.a), u AS (SELECT id, x, y FROM t) SELECT id, x FROM u WHERE y > 1", "a.y")

    def test_joins_aliases_and_nested_queries(self):
        self.check("SELECT m.label FROM pop.a m JOIN pop.b n USING (id) WHERE m.x <> n.z", "a.id", "b.id", "a.x", "b.z")
        self.check("SELECT 1 FROM pop.a WHERE x NOT IN (SELECT z FROM pop.b)", "a.x", "b.z")
        self.check("SELECT 1 FROM pop.a m WHERE NOT EXISTS (SELECT 1 FROM pop.b WHERE b.id = m.id)", "a.id", "b.id")

    def test_materialized_does_not_matter(self):
        for how in ("AS MATERIALIZED", "AS NOT MATERIALIZED", "AS"):
            self.check(f"WITH t {how} (SELECT id, label, y AS v FROM pop.a) SELECT id FROM t WHERE v > 1", "a.y")

    def test_whole_row_counts_every_column(self):
        self.check("SELECT 1 FROM pop.a t WHERE to_jsonb(t) IS NULL", "a.id", "a.x", "a.y", "a.label")

    def test_unreadable_assertion_is_reported(self):
        cards = [{"meta": {"id": "Q1"}, "checks": [{"id": "C1", "sql": "SELECT ((("}, {"id": "C2", "sql": "SELECT 1 FROM pop.a WHERE x > 0"}]}]
        seen, failed = collect(cards, SCHEMA)
        self.assertEqual(seen, {("a", "x"): ["Q1-C2"]})
        self.assertEqual(len(failed), 1)

    def test_content_tables(self):
        self.assertEqual([t for t in ("raw_a", "a_list", "chain_info_list", "a") if is_content_table(t)], ["chain_info_list", "a"])


if __name__ == "__main__":
    unittest.main()
