---
id: Q154
title: 美股估值用的淨利、營收、權益和股數，來源、日期和狀態都說得通嗎？
strategy: value              # §5.1 估值
status: passing
stocks: []
window: {}
pop_tables: [us_stock_valuation_basis, us_stock_valuation_daily, us_stock_coverage, us_stock_daily, sec_financial, sec_filing]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：本益比、P/B 錯，多半錯在分母：拿了別季的權益、過舊的股數，或把留空的項目標成 ok。Q148 重算倍數，這張檢查倍數用的輸入。

## 決策 SQL
```sql
SELECT symbol, basis_date, revenue_ttm, equity, outstanding_shares, outstanding_source FROM pop.us_stock_valuation_basis ORDER BY basis_date DESC LIMIT 50
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 validity — 各項狀態和數字一致：`ok` 一定有正數，虧損、負淨值是負數或 0，缺資料時沒有數字
```sql
SELECT symbol, basis_date, obtained_date, net_income_ttm, net_income_status, revenue_ttm, revenue_status, equity, equity_status, diluted_shares, diluted_shares_status
FROM pop.us_stock_valuation_basis
WHERE (net_income_status = 'ok') <> coalesce(net_income_ttm > 0, FALSE) OR (net_income_status = 'loss') <> coalesce(net_income_ttm <= 0, FALSE)
   OR (revenue_status = 'ok') <> coalesce(revenue_ttm > 0, FALSE) OR (revenue_ttm IS NOT NULL AND revenue_method IS NULL)
   OR (equity_status = 'ok') <> coalesce(equity > 0, FALSE) OR (equity_status = 'negative_equity') <> coalesce(equity <= 0, FALSE)
   OR (equity IS NULL) <> (equity_basis IS NULL) OR (equity IS NULL) <> (equity_date IS NULL)
   OR (diluted_shares_status = 'ok' AND coalesce(diluted_shares, 0) <= 0)
```

### C2 accuracy — 用單季加總的近四季營收，等於當時已公開的四個單季營收相加（差 0.5% 以內）
```sql
WITH q AS (
  SELECT b.symbol, b.basis_date, b.obtained_date, b.revenue_ttm, b.period_end, b.available_date, b.currency, c.cik
  FROM pop.us_stock_valuation_basis b JOIN pop.sec_company c ON c.ticker = b.symbol
  WHERE b.revenue_method = 'quarters' AND b.revenue_status = 'ok' AND b.basis_date >= '2024-01-01'
), v AS (
  SELECT q.symbol, q.basis_date, q.obtained_date, q.revenue_ttm, f.period_end, f.value,
         row_number() OVER (PARTITION BY q.symbol, q.basis_date, q.obtained_date, f.period_end ORDER BY f.available_at DESC, f.is_derived) AS rn
  FROM q JOIN pop.sec_financial f ON f.cik = q.cik AND f.metric = 'revenue' AND f.period_type = 'quarter' AND f.unit = q.currency
    AND f.available_date <= q.available_date AND f.period_end <= q.period_end AND f.period_end > q.period_end - 345 AND NOT f.scale_suspect
)
SELECT symbol, basis_date, obtained_date, revenue_ttm, sum(value) AS four_quarters FROM v WHERE rn = 1
GROUP BY 1, 2, 3, 4 HAVING count(*) = 4 AND abs(sum(value) / revenue_ttm - 1) > 0.005
```

### C3 accuracy — 權益等於當時已公開、同一天的 SEC 權益（歸屬母公司的那種）
```sql
WITH f AS (SELECT c.ticker, e.period_end, e.value, min(e.available_date) AS known FROM pop.sec_financial e JOIN pop.sec_company c USING (cik) WHERE e.metric = 'equity' GROUP BY 1, 2, 3)
SELECT b.symbol, b.basis_date, b.obtained_date, b.equity, b.equity_date, b.available_date FROM pop.us_stock_valuation_basis b
WHERE b.equity_basis = 'parent' AND b.report_frequency = 'quarterly' AND EXISTS (SELECT 1 FROM f WHERE f.ticker = b.symbol AND f.period_end = b.equity_date)
  AND NOT EXISTS (SELECT 1 FROM f WHERE f.ticker = b.symbol AND f.period_end = b.equity_date AND f.value = b.equity AND f.known <= b.available_date)
```

### C4 point-in-time — 用到的每一份申報都不晚於可得日，股數與權益的日期不晚於申報日
```sql
SELECT symbol, basis_date, obtained_date, available_date, equity_date, outstanding_date, outstanding_filing_date, diluted_period_end, diluted_filing_date
FROM pop.us_stock_valuation_basis
WHERE outstanding_filing_date > basis_date OR diluted_filing_date > basis_date OR outstanding_date > outstanding_filing_date + 1 OR diluted_period_end > diluted_filing_date
   OR equity_date > basis_date OR period_end > basis_date OR (change_type = 'first' AND available_date <> basis_date) OR (change_type = 'revised' AND available_date < basis_date)
```

### C5 reasonableness — 股數不過舊：流通股數的日期離最近一期財報不超過 200 天（年報公司 400 天；用平均股數時看平均期間），稀釋股數的期間是一季到一年
```sql
SELECT symbol, basis_date, report_frequency, period_end, outstanding_source, outstanding_date, diluted_period_start, diluted_period_end
FROM pop.us_stock_valuation_basis
WHERE (outstanding_source <> 'basic_average' AND outstanding_date < period_end - CASE report_frequency WHEN 'annual' THEN 400 ELSE 200 END)
   OR (outstanding_source = 'basic_average' AND (outstanding_date <> diluted_period_start OR diluted_period_end < period_end - 100))
   OR (outstanding_shares IS NOT NULL AND (outstanding_date IS NULL OR outstanding_source IS NULL OR outstanding_filing_date IS NULL))
   OR diluted_period_end - diluted_period_start NOT BETWEEN 80 AND 380
```

### C6 consistency — internal — 最新申報的表格種類和申報清單相同；ADR 換股比率為正，美元公司一律是 1（年報公司除外）
```sql
SELECT b.symbol, b.basis_date, b.newest_accession, b.newest_form, f.form, b.shares_per_unit
FROM pop.us_stock_valuation_basis b LEFT JOIN pop.sec_filing f ON f.accession_number = b.newest_accession
WHERE f.form IS DISTINCT FROM b.newest_form OR b.shares_per_unit <= 0 OR (b.report_frequency = 'quarterly' AND b.currency = 'USD' AND b.newest_form LIKE '10-%' AND b.shares_per_unit <> 1)
```

### C7 consistency — internal — 每日估值的市值等於股數乘收盤價，股數來源和當天的估值依據相同
```sql
SELECT d.symbol, d.trade_date, d.shares, d.shares_source, b.outstanding_source, d.market_cap, p.close
FROM pop.us_stock_valuation_daily d
JOIN pop.us_stock_daily p ON p.symbol = d.symbol AND p.trade_date = d.trade_date AND p.change_type = 'first'
LEFT JOIN pop.us_stock_valuation_basis b ON b.symbol = d.symbol AND b.basis_date = d.basis_date AND b.change_type = 'first'
WHERE d.change_type = 'first' AND d.trade_date >= CURRENT_DATE - 400 AND d.market_cap_status = 'ok'
  AND (abs(d.market_cap / nullif(d.shares * p.close, 0) - 1) > 0.0001 OR d.available_basis <> 'us_close' OR d.available_date <> d.trade_date + 1 OR d.shares_source IS DISTINCT FROM b.outstanding_source)
```

### C8 consistency — internal — 涵蓋範圍表的第一天、最後一天、天數，等於實際的日線列
```sql
WITH d AS (SELECT symbol, min(trade_date) AS lo, max(trade_date) AS hi, count(DISTINCT trade_date) AS n FROM pop.us_stock_daily GROUP BY symbol)
SELECT c.symbol, c.first_date, d.lo, c.last_date, d.hi, c.day_count, d.n, c.status, c.name, c.instrument_type, c.exchange, c.price_check_failed_days
FROM pop.us_stock_coverage c LEFT JOIN d USING (symbol)
WHERE c.obtained_date = (SELECT max(obtained_date) FROM pop.us_stock_coverage m WHERE m.symbol = c.symbol) AND (d.lo IS DISTINCT FROM c.first_date OR d.hi IS DISTINCT FROM c.last_date OR d.n IS DISTINCT FROM c.day_count
   OR (c.name IS NULL AND c.symbol <> 'NBIS') OR c.instrument_type NOT IN ('EQUITY', 'ETF') OR c.exchange IS NULL OR c.price_check_failed_days <> 0
   OR jsonb_array_length(c.incomplete_days) > 20 OR jsonb_array_length(c.unclassified_events) > 0
   OR (c.status = 'short_history') <> (c.day_count < 60))
```

### C9 consistency — internal — 分割與報酬狀態：累積分割因子只在分割日改變；標為報酬不可用的日子一定有事件，價格檢查沒有失敗
```sql
SELECT * FROM (SELECT symbol, trade_date, split_ratio, split_factor, lag(split_factor) OVER w AS p_split, total_return_factor, lag(total_return_factor) OVER w AS p_total, dividend, event_kind, return_status, price_check, available_basis
  FROM (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily WHERE trade_date >= '2015-01-01' ORDER BY symbol, trade_date, obtained_date DESC) d WINDOW w AS (PARTITION BY symbol ORDER BY trade_date)) x
WHERE (p_split IS NOT NULL AND (split_factor <> p_split) <> (coalesce(split_ratio, 1) <> 1)) OR split_factor <= 0 OR total_return_factor <= 0
   OR (p_total IS NOT NULL AND total_return_factor < p_total * 0.9999 AND coalesce(split_ratio, 1) >= 1) OR (return_status <> 'ok' AND coalesce(dividend, 0) = 0 AND event_kind IS NULL) OR price_check NOT IN ('cents', 'not_testable')
```

### C10 completeness — 每日估值用到的基礎都找得到；有估值基礎的公司都有日線
```sql
SELECT DISTINCT d.symbol, d.basis_date, 'no basis' AS why FROM pop.us_stock_valuation_daily d WHERE d.basis_date IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM pop.us_stock_valuation_basis b WHERE b.symbol = d.symbol AND b.basis_date = d.basis_date)
UNION ALL SELECT DISTINCT b.symbol, NULL::date, 'no prices' FROM pop.us_stock_valuation_basis b WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_daily p WHERE p.symbol = b.symbol)
```

## 已知限制
- C3：只比季報公司、直接申報歸屬母公司權益的列；`from_total`（扣少數股權）由 Q148 重算。
- C5：LULU、MBLY、VISN 用基本平均股數，`outstanding_date` 是平均期間的第一天。
- C8：NBIS 上游沒有公司名稱。
- C9：分割因子只看 2015 年以後，更早的由 Q147-C6 檢查全部歷史。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 10／10 PASS | [run](../runs/2026-12-29_Q154_r155.md) | 第 155 輪：新題第一次執行。 |
| 2026-12-30 | 10／10 PASS | 部署後回歸，I065～I073；修正 C9：每天取最新版本再比 |
