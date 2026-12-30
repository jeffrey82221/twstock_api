---
id: Q167
title: 美股價格、估值基礎與貿易額，有沒有缺月份、更新太慢，或數字在入庫時走樣？
strategy: value              # §5.1 價值
status: passing
stocks: []
window: {}
pop_tables: [us_stock_daily, us_stock_coverage, us_stock_valuation_basis, us_trade_hs4_monthly, comtrade_trade, finnhub_news_day]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I071]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：這些表原本沒有精確性或及時性的斷言。浮點雜訊會讓比對失敗；少一個月份會讓年增率算錯。

## 決策 SQL
```sql
SELECT symbol, last_date, obtained_date FROM pop.us_stock_coverage ORDER BY last_date DESC LIMIT 5
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 美國 HS4 每個月都有資料，沒有跳月
```sql
SELECT m::date AS missing_month FROM (SELECT min(data_month) AS a, max(data_month) AS b FROM pop.us_trade_hs4_monthly) r, generate_series(r.a, r.b, interval '1 month') m WHERE NOT EXISTS (SELECT 1 FROM pop.us_trade_hs4_monthly t WHERE t.data_month = m::date)
```

### C2 timeliness — Comtrade 的可得日晚於期間結束日，月資料至少 10 天後才有
```sql
SELECT frequency, count(*) AS n, min(available_date - last_day) AS shortest FROM (SELECT frequency, available_date, CASE WHEN frequency = 'A' THEN make_date(left(period, 4)::int, 12, 31) ELSE (to_date(period, 'YYYYMM') + interval '1 month' - interval '1 day')::date END AS last_day FROM pop.comtrade_trade) x GROUP BY 1 HAVING min(available_date - last_day) < 10
```

### C3 timeliness — 美股：仍在交易的代號更新到 45 天內、最後價格日離取得日不超過 7 天；估值基礎的可得日就是基準日或之後
```sql
SELECT 'coverage' AS t, symbol, last_date::text AS a, obtained_date::text AS b FROM pop.us_stock_coverage WHERE status = 'ok' AND (last_date < CURRENT_DATE - 45 OR obtained_date - last_date NOT BETWEEN 0 AND 7)
UNION ALL SELECT 'basis', symbol, basis_date::text, available_date::text FROM pop.us_stock_valuation_basis WHERE available_date < basis_date
```

### C4 precision — Comtrade 金額最多三位小數，美國 HS4 是整數美元
```sql
SELECT 'comtrade' AS t, count(*) AS n FROM pop.comtrade_trade WHERE scale(trim_scale(value_usd)) > 3 OR scale(trim_scale(cif_usd)) > 3 OR scale(trim_scale(fob_usd)) > 3 HAVING count(*) > 0
UNION ALL SELECT 'us_trade', count(*) FROM pop.us_trade_hs4_monthly WHERE value_usd <> trunc(value_usd) OR consumption_value_usd <> trunc(consumption_value_usd) HAVING count(*) > 0
```

### C5 precision — 美股價格最多四位小數、股利最多六位小數
```sql
SELECT symbol, trade_date FROM pop.us_stock_daily WHERE scale(trim_scale(close)) > 4 OR scale(trim_scale(open)) > 4 OR scale(trim_scale(high)) > 4 OR scale(trim_scale(low)) > 4 OR scale(trim_scale(dividend)) > 6
```

### C6 precision — 估值基礎的淨利、營收、權益是整數金額（沒有換算後的小數）
```sql
SELECT symbol, basis_date, net_income_ttm, revenue_ttm, equity FROM pop.us_stock_valuation_basis WHERE net_income_ttm <> trunc(net_income_ttm) OR revenue_ttm <> trunc(revenue_ttm) OR equity <> trunc(equity)
```

### C7 reasonableness — Finnhub：每家每天 0–400 則，未回傳數不為負且不超過總數
```sql
SELECT symbol, news_day, article_count, not_returned_count FROM pop.finnhub_news_day WHERE article_count NOT BETWEEN 0 AND 400 OR not_returned_count NOT BETWEEN 0 AND greatest(article_count, 1)
```

### C8 reasonableness — Comtrade：每國對全世界的年度總額（100 億美元以上），和前一年相比在 0.5–2 倍
```sql
WITH t AS (SELECT reporter_code, flow, period::int AS y, value_usd, row_number() OVER (PARTITION BY reporter_code, flow, period ORDER BY obtained_date DESC, available_date DESC) AS k FROM pop.comtrade_trade WHERE frequency = 'A' AND commodity = 'TOTAL' AND partner_code = 0)
SELECT a.reporter_code, a.flow, a.y, a.value_usd, b.value_usd AS before FROM t a JOIN t b USING (reporter_code, flow) WHERE a.k = 1 AND b.k = 1 AND a.y = b.y + 1 AND least(a.value_usd, b.value_usd) > 1e10 AND a.value_usd / b.value_usd NOT BETWEEN 0.5 AND 2
```

## 已知限制
- 結果只留在本機：只記通過或失敗，不寫價格。
- C8 只比總額：2007、2012、2017、2022 年 HS 改版，個別 4 碼貨品的金額會跳動數倍。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 7／8 PASS，C6 FAIL | [run](../runs/2026-12-30_Q167_r157.md) | 第 157 輪：新題第一次執行。C6 是推算的淨利帶浮點雜訊 → [I071](../issues/I071-html-escapes-and-float-noise.md)。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
