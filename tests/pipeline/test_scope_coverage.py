import unittest

from verify_questions.scope_coverage import decade, filters, held, history_companies, score, us_industry

SCHEMA = {"dividend": ["stock_id", "reference_date", "cash"], "sec_filing": ["cik", "filing_date"], "other": ["stock_id"],
          "us_history_daily": ["security_id", "symbol", "trade_date"]}


class FiltersTest(unittest.TestCase):
    def check(self, sql, *expected):
        self.assertEqual(filters(sql, SCHEMA), list(expected))

    def test_no_filter_reads_everything(self):
        self.check("SELECT 1 FROM pop.dividend WHERE cash < 0", ("dividend", 0, 9999, None))

    def test_dates_and_companies(self):
        self.check("SELECT 1 FROM pop.dividend WHERE stock_id IN ('2330', '1101') AND reference_date >= '2024-01-01' AND reference_date < '2026-01-01'::date",
                   ("dividend", 2024, 2025, frozenset({"2330", "1101"})))
        self.check("SELECT 1 FROM pop.dividend d WHERE '2330' = d.stock_id AND d.reference_date BETWEEN DATE '2023-05-01' AND '2024-05-01'",
                   ("dividend", 2023, 2024, frozenset({"2330"})))
        self.check("SELECT 1 FROM pop.sec_filing WHERE cik = 1045810 AND '2020-06-30' > filing_date", ("sec_filing", 0, 2020, frozenset({"1045810"})))

    def test_or_does_not_narrow(self):
        self.check("SELECT 1 FROM pop.dividend WHERE stock_id = '2330' OR cash < 0", ("dividend", 0, 9999, None))

    def test_a_condition_belongs_to_its_own_table(self):
        self.check("SELECT 1 FROM pop.dividend d JOIN pop.other o ON o.stock_id = d.stock_id AND o.stock_id = '2330'", ("dividend", 0, 9999, None))
        self.check("SELECT 1 FROM pop.dividend d LEFT JOIN pop.other o ON d.stock_id = '2330'", ("dividend", 0, 9999, None))

    def test_history_prices_are_read_by_company_or_by_symbol(self):
        for column, value in (("security_id", "FB-20180102"), ("symbol", "META")):
            self.check(f"SELECT 1 FROM pop.us_history_daily WHERE {column} = '{value}'", ("us_history_daily", 0, 9999, frozenset({value})))

    def test_each_layer_is_read_on_its_own(self):
        self.check("WITH t AS MATERIALIZED (SELECT * FROM pop.dividend WHERE stock_id = '2330') SELECT 1 FROM t JOIN pop.dividend d USING (stock_id)",
                   ("dividend", 0, 9999, None), ("dividend", 0, 9999, frozenset({"2330"})))


class ScoreTest(unittest.TestCase):
    group = {c: ("chips", "1990 年代") for c in "abcd"} | {"z": ("banks", "1950")}

    def test_a_cell_needs_three_companies_or_all_of_them(self):
        rows = [("a", 2024), ("b", 2024), ("z", 2025)]
        r = score(rows, [(0, 9999, None)], self.group, 2023, 2026)
        self.assertEqual((r["cells"], r["cells_loaded"], r["cells_checked"], r["years"], r["years_checked"]), (2, 1, 1, 4, 2))
        self.assertEqual(r["missing_cells"], ["chips・1990 年代（4 家）"])
        self.assertEqual(r["missing_years"], [2023, 2026])
        self.assertEqual(score(rows + [("c", 2024)], [(0, 9999, None)], self.group, 2023, 2026)["cells_checked"], 2)

    def test_loaded_is_not_checked(self):
        r = score([(c, y) for c in "abcz" for y in (2024, 2025)], [(2025, 2025, frozenset("az"))], self.group, 2024, 2025)
        self.assertEqual((r["companies_loaded"], r["companies_checked"], r["cells_loaded"], r["cells_checked"], r["years_checked"]), (4, 2, 2, 1, 1))
        self.assertEqual(score([("a", 2024)], [], self.group, 2024, 2025)["cells_checked"], 0)


class HistoryTest(unittest.TestCase):
    def test_companies_that_are_gone_or_had_another_symbol_count(self):
        rows = [{"security_id": "FB-1", "symbols": ["FB", "META"], "end_status": "trading"}, {"security_id": "META-2", "symbols": ["META"], "end_status": "symbol_changed"},
                {"security_id": "TWTR-1", "symbols": '["TWTR"]', "end_status": "acquired"}, {"security_id": "OLD-1", "symbols": ["OLD"], "end_status": "removed"}]
        group, symbols = history_companies(lambda sql, limit: rows, {"META": ("軟體網路", "2010 年代"), "TWTR": ("錯的", "同代號的別家")})
        self.assertEqual(group, {"FB-1": ("軟體網路", "2010 年代"), "META-2": ("不明", "不明"), "TWTR-1": ("不明", "不明")})
        self.assertEqual(held(frozenset({"FB"}), symbols), {"FB-1"})
        self.assertEqual(held(frozenset({"META", "TWTR-1"}), symbols), {"FB-1", "META-2", "TWTR-1"})
        self.assertIsNone(held(None, symbols))


class GroupTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual([us_industry(s) for s in ("2834", "3674", "3714", "6798", "6211", None)], ["製藥生技", "電子半導體", "其他製造", "REIT", "其他金融", "其他"])
        self.assertEqual([decade(y) for y in (1958, 1987, 2020, None)], ["1980 前", "1980 年代", "2020 年代", "不明"])
