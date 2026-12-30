---
id: Q161
title: 美股每天的本益比、P/B、市銷率與含息報酬，用同一張表的原料重算會得到一樣的數字嗎？
strategy: value              # §5.1 價值
status: passing
stocks: []
window: {}
pop_tables: [us_stock_daily, us_stock_valuation_daily, us_stock_valuation_basis, us_stock_coverage]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：變異測試發現：匯率、股利、分割比例、股數改錯時，原本的斷言沒有反應。這裡把每個倍數和報酬因子從原料重算。

## 決策 SQL
```sql
SELECT symbol, trade_date, pe_ttm, pb, ps_ttm FROM pop.us_stock_valuation_daily WHERE symbol = 'MSFT' ORDER BY trade_date DESC LIMIT 5
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — P/B、市銷率等於市值 × 匯率 ÷ 權益、近四季營收（萬分之五以內）；非美元公司有倍數就有匯率
```sql
WITH b AS (SELECT symbol, basis_date, obtained_date, lead(obtained_date) OVER (PARTITION BY symbol, basis_date ORDER BY obtained_date) AS next_obtained, net_income_ttm, equity, revenue_ttm, currency FROM pop.us_stock_valuation_basis)
SELECT d.symbol, d.trade_date, d.market_cap, d.fx_rate, d.pb, b.equity, d.ps_ttm, b.revenue_ttm
FROM pop.us_stock_valuation_daily d JOIN b ON b.symbol = d.symbol AND b.basis_date = d.basis_date AND b.obtained_date <= d.obtained_date AND (b.next_obtained IS NULL OR b.next_obtained > d.obtained_date)
WHERE abs(d.pb * b.equity / (d.market_cap::numeric * coalesce(d.fx_rate, 1)) - 1) > 0.0005 + 0.0001 / abs(d.pb)
   OR abs(d.ps_ttm * b.revenue_ttm / (d.market_cap::numeric * coalesce(d.fx_rate, 1)) - 1) > 0.0005 + 0.0001 / abs(d.ps_ttm)
   OR (d.fx_rate IS NULL AND b.currency <> 'USD' AND coalesce(d.pe_ttm, d.pb, d.ps_ttm) IS NOT NULL) OR (d.fx_rate IS NOT NULL AND b.currency = 'USD')
```

### C2 accuracy — 本益比等於收盤價 × 稀釋股數 × 匯率 ÷ 近四季淨利（千分之一以內），財報期末之後有分割的日子不比
```sql
WITH b AS (SELECT symbol, basis_date, obtained_date, lead(obtained_date) OVER (PARTITION BY symbol, basis_date ORDER BY obtained_date) AS next_obtained, net_income_ttm, diluted_shares, diluted_period_start, shares_per_unit FROM pop.us_stock_valuation_basis),
split AS (SELECT DISTINCT symbol, trade_date FROM pop.us_stock_daily WHERE split_ratio IS NOT NULL)
SELECT d.symbol, d.trade_date, d.pe_ttm, d.fx_rate, p.close, b.diluted_shares, b.net_income_ttm, b.shares_per_unit
FROM pop.us_stock_valuation_daily d JOIN b ON b.symbol = d.symbol AND b.basis_date = d.basis_date AND b.obtained_date <= d.obtained_date AND (b.next_obtained IS NULL OR b.next_obtained > d.obtained_date)
JOIN pop.us_stock_daily p ON p.symbol = d.symbol AND p.trade_date = d.trade_date AND p.change_type = 'first'
WHERE d.trade_date >= '2018-01-01' AND abs(d.pe_ttm * b.net_income_ttm / (p.close * b.diluted_shares * coalesce(d.fx_rate, 1)) - 1) > 0.001 + 0.0001 / abs(d.pe_ttm)
  AND NOT EXISTS (SELECT 1 FROM split s WHERE s.symbol = d.symbol AND s.trade_date BETWEEN b.diluted_period_start AND d.trade_date + 400)
```

### C3 reasonableness — 匯率是兩週內的，同一家公司相鄰兩天變動不超過 10%
```sql
SELECT * FROM (SELECT symbol, trade_date, fx_date, fx_rate, lag(fx_rate) OVER (PARTITION BY symbol ORDER BY trade_date, obtained_date) AS previous FROM pop.us_stock_valuation_daily WHERE fx_rate IS NOT NULL) x
WHERE fx_date > trade_date OR fx_date < trade_date - 14 OR fx_rate <= 0 OR abs(fx_rate / previous - 1) > 0.1
```

### C4 accuracy — 含息報酬因子等於前一日因子 ÷（1 − 股利 ÷ 前一日收盤），沒有分割、分拆的日子逐日重算（十萬分之一以內）
```sql
WITH now AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close, dividend, split_ratio, event_kind, total_return_factor FROM pop.us_stock_daily WHERE trade_date >= '2001-01-01' ORDER BY symbol, trade_date, obtained_date DESC)
SELECT * FROM (SELECT now.*, lag(close) OVER w AS p_close, lag(total_return_factor) OVER w AS p_factor FROM now WINDOW w AS (PARTITION BY symbol ORDER BY trade_date)) x
WHERE split_ratio IS NULL AND coalesce(event_kind, '') NOT IN ('spin_off', 'doubtful_dividend') AND abs(total_return_factor / p_factor * (1 - coalesce(dividend, 0) / p_close) - 1) > 0.00001
```

### C5 consistency — internal — 分割比例等於累積分割因子前後兩日的比
```sql
WITH now AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, split_ratio, split_factor FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC)
SELECT * FROM (SELECT now.*, lag(split_factor) OVER (PARTITION BY symbol ORDER BY trade_date) AS p FROM now) x WHERE abs(split_factor / p / coalesce(split_ratio, 1) - 1) > 0.000001
```

### C6 reasonableness — 最高價不超過開收盤較高者的 1.6 倍（查證過的 4 天除外）；成交量不超過前 60 日平均的 600 倍
```sql
SELECT * FROM (SELECT symbol, trade_date, open, high, close, volume, avg(volume) OVER (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 60 PRECEDING AND 1 PRECEDING) AS usual FROM pop.us_stock_daily WHERE trade_date >= '2001-01-01') x
WHERE (high > 1.6 * greatest(open, close) AND (symbol, trade_date) NOT IN (('CAMT', '2009-08-03'), ('F', '2008-10-08'), ('GME', '2021-01-28'), ('GME', '2021-01-25'))) OR (volume > 600 * usual AND usual > 1000)
```

### C7 consistency — internal — 股數：流通股數和稀釋股數差在 0.6–1.7 倍內，除非申報日前後有分割、剛上市或已標成股數衝突；股數期間對得上財報期
```sql
SELECT symbol, basis_date, outstanding_shares, diluted_shares, outstanding_to_basic, diluted_shares_status, period_end, equity_date, diluted_period_start, diluted_period_end FROM pop.us_stock_valuation_basis b
WHERE (diluted_shares > 0 AND outstanding_shares / diluted_shares NOT BETWEEN 0.6 AND 1.7 AND outstanding_to_basic NOT BETWEEN 0.9 AND 1.1 AND diluted_shares_status = 'ok' AND basis_date > (SELECT min(trade_date) + 400 FROM pop.us_stock_daily d WHERE d.symbol = b.symbol)
       AND (symbol, basis_date) NOT IN (('BE', '2019-05-15'), ('ENPH', '2017-03-17'), ('JCI', '2016-11-24'), ('ONTO', '2019-11-08'), ('SNX', '2021-10-06'), ('SNX', '2022-01-29'), ('TE', '2026-04-01'), ('TE', '2026-04-30'), ('WOLF', '2026-02-07')))
   OR (outstanding_shares IS NULL) <> (outstanding_source IS NULL) OR (outstanding_to_basic IS NOT NULL AND outstanding_to_basic NOT BETWEEN 0.7 AND 40)
   OR abs(equity_date - period_end) > 5 OR diluted_period_end - diluted_period_start NOT BETWEEN 75 AND 375 OR abs(diluted_period_end - period_end) > 100
```

### C8 validity — 分類欄位只有已知的值：事件、更正類型、可得依據、淨利與營收的算法、權益口徑
```sql
SELECT DISTINCT 'daily' AS t, symbol, concat_ws(' ', event_kind, change_type, available_basis) AS v FROM pop.us_stock_daily WHERE change_type NOT IN ('first', 'revised') OR available_basis <> CASE change_type WHEN 'first' THEN 'us_close' ELSE 'obtained' END OR event_kind NOT IN ('share_split', 'stock_dividend', 'spin_off', 'special_dividend', 'doubtful_dividend', 'corrected_dividend', 'recapitalization', 'different_security', 'unclassified')
UNION ALL SELECT DISTINCT 'valuation', symbol, change_type FROM pop.us_stock_valuation_daily WHERE change_type NOT IN ('first', 'revised')
UNION ALL SELECT DISTINCT 'basis', symbol, concat_ws(' ', net_income_method, net_income_basis, revenue_method, equity_basis, diluted_shares_status) FROM pop.us_stock_valuation_basis
WHERE net_income_method NOT IN ('quarters', 'annual', 'year_to_date') OR revenue_method NOT IN ('quarters', 'annual', 'year_to_date') OR net_income_basis NOT IN ('net_income', 'eps_x_shares') OR equity_basis NOT IN ('parent', 'from_total')
```

### C9 completeness — 涵蓋表的每個代號都有日線；有市值的日子都有股數和估值基礎
```sql
SELECT symbol, NULL::date AS d FROM pop.us_stock_coverage c WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_daily p WHERE p.symbol = c.symbol) OR price_check_failed_days NOT BETWEEN 0 AND day_count
UNION ALL SELECT symbol, trade_date FROM pop.us_stock_valuation_daily WHERE market_cap IS NOT NULL AND (shares IS NULL OR basis_date IS NULL)
```

## 已知限制
- 由 `mutation_test.py`（第 156 輪）找出的缺口補的。
- C2：期末前後一年多內有分割的日子不比，股數要先換算；這些日子由 Q148 抽查。
- C5：四個例外日是查證過的行情（GME、F、CAMT）。最高價或成交量零星差一成，沒有第二來源，抓不到。
- C6：列出的例外是合併、增資或分割剛生效，封面股數比財報期的平均新。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q161_r156.md) | 第 156 輪：新題第一次執行。 |
| 2026-12-30 | 9／9 PASS | 部署後回歸，I065～I073 |
