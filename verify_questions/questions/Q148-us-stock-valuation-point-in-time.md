---
id: Q148
title: 用本益比挑美股時，用到的財報在那一天真的已經公布了嗎？分割前後的市值對得上嗎？
strategy: valuation          # §5.1 價值
status: passing
stocks: []
window: {since: 2009-06-01}
pop_tables: [us_stock_valuation_daily, us_stock_valuation_basis, us_stock_daily, sec_filing, sec_financial]
crawl:
  - seed: us_stock_update_list
    filters: {}
    order_by: ["obtained_date", "symbol"]
    since: 2026-12-28
    budget: 231
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：台北某日。只能用 `available_date <= T` 的列，每天取 `obtained_date` 最大的版本。

**品質目的**：估值要用當時的財報（不含之後的重編），股價和股數要在同一個分割基準，算不出來要留空並說明原因。

**先決條件**：`sec_update_list` 已補齊（C2、C4 要對照原始申報）。**結果只留在本機**：只記通過或失敗。

## 決策 SQL
```sql
SELECT DISTINCT ON (symbol) symbol, trade_date, market_cap, pe_ttm, pb, ps_ttm, pe_status
FROM pop.us_stock_valuation_daily WHERE available_date <= DATE '2024-06-11' AND trade_date > DATE '2024-06-01'
ORDER BY symbol, trade_date DESC, obtained_date DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 從第一份財報起，每個交易日都有估值列；上限是最近一次 SEC 下載的前一天
```sql
WITH first_basis AS (SELECT symbol, min(basis_date) AS a FROM pop.us_stock_valuation_basis GROUP BY symbol),
last_day AS (SELECT symbol, max(trade_date) AS b FROM pop.us_stock_valuation_daily GROUP BY symbol)
SELECT DISTINCT p.symbol, p.trade_date FROM pop.us_stock_daily p JOIN first_basis USING (symbol) JOIN last_day USING (symbol)
LEFT JOIN pop.us_stock_valuation_daily v ON v.symbol = p.symbol AND v.trade_date = p.trade_date
WHERE p.trade_date BETWEEN a AND b AND v.symbol IS NULL
```

### C2 point-in-time — 使用的最新一份申報，在交易日當天已經可得
```sql
SELECT v.symbol, v.trade_date, b.newest_accession, f.available_date FROM pop.us_stock_valuation_daily v
JOIN pop.us_stock_valuation_basis b ON b.symbol = v.symbol AND b.basis_date = v.basis_date AND b.obtained_date <= v.obtained_date
JOIN pop.sec_filing f ON f.accession_number = b.newest_accession
WHERE b.basis_date > v.trade_date OR f.available_date > v.trade_date OR v.available_date <= v.trade_date
```

### C3 accuracy — 市值與倍數，用股價、股數和財報數字重算一次；分割以外股數不變
市值股數 = `outstanding_shares`（流通股數，或 `basic_average`；`shares_source = diluted_average` 時是稀釋平均股數）× 該申報日之後到交易日的 `share_ratio`；本益比一律用稀釋平均股數。財報不是美元時，市值先乘 `fx_rate`。
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC),
e AS (SELECT DISTINCT symbol, trade_date, share_ratio FROM pop.us_stock_daily WHERE share_ratio IS NOT NULL AND share_ratio <> 1),
v AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_valuation_daily ORDER BY symbol, trade_date, obtained_date DESC),
b AS (SELECT DISTINCT ON (symbol, basis_date) * FROM pop.us_stock_valuation_basis ORDER BY symbol, basis_date, obtained_date DESC),
f AS (SELECT v.symbol, v.trade_date,
        exp(sum(ln(e.share_ratio)) FILTER (WHERE e.trade_date > b.outstanding_filing_date)) AS outstanding,
        exp(sum(ln(e.share_ratio)) FILTER (WHERE e.trade_date > b.diluted_filing_date)) AS diluted
      FROM v JOIN b USING (symbol, basis_date) JOIN e ON e.symbol = v.symbol AND e.trade_date <= v.trade_date
        AND e.trade_date > least(b.outstanding_filing_date, b.diluted_filing_date) GROUP BY 1, 2)
SELECT v.symbol, v.trade_date FROM v JOIN b USING (symbol, basis_date) JOIN p ON p.symbol = v.symbol AND p.trade_date = v.trade_date
LEFT JOIN f ON f.symbol = v.symbol AND f.trade_date = v.trade_date
WHERE v.shares_source <> coalesce(b.outstanding_source, 'diluted_average')
  OR abs(v.pe_ttm - p.close * b.diluted_shares * coalesce(f.diluted, 1) * coalesce(v.fx_rate, 1) / nullif(b.net_income_ttm, 0)) > 0.0001 + 1e-5 * abs(v.pe_ttm)
  OR v.market_cap IS NOT NULL AND (abs(v.shares / CASE WHEN v.shares_source = 'diluted_average' THEN b.diluted_shares * coalesce(f.diluted, 1)
                                          ELSE b.outstanding_shares * coalesce(f.outstanding, 1) END - 1) > 1e-5
  OR abs(v.market_cap / (p.close * v.shares) - 1) > 1e-6
  OR abs(v.pb - v.market_cap * coalesce(v.fx_rate, 1) / nullif(b.equity, 0)) > 0.0001 + 1e-6 * abs(v.pb)
  OR abs(v.ps_ttm - v.market_cap * coalesce(v.fx_rate, 1) / nullif(b.revenue_ttm, 0)) > 0.0001 + 1e-6 * abs(v.ps_ttm))
```

### C4 accuracy — 年報數字等於當時已公開的最新版本，不是之後重編的版本
```sql
SELECT * FROM (
  SELECT DISTINCT ON (b.symbol, b.basis_date) b.symbol, b.basis_date, b.period_end, b.net_income_ttm, x.value
  FROM pop.us_stock_valuation_basis b JOIN pop.sec_filing f ON f.accession_number = b.newest_accession
  JOIN pop.sec_financial x ON x.cik = f.cik AND x.metric = 'net_income' AND x.unit = b.currency AND x.period_type = 'annual'
    AND x.period_end = b.period_end AND x.available_date <= b.basis_date AND NOT x.scale_suspect
  WHERE b.net_income_method = 'annual' AND b.net_income_basis = 'net_income' AND b.change_type = 'first'
  ORDER BY b.symbol, b.basis_date, x.available_at DESC
) AS s WHERE value <> net_income_ttm
```

### C5 validity — 有值就是 `ok`，留空就有原因；虧損沒有本益比
```sql
SELECT symbol, trade_date, market_cap_status, pe_status, pb_status, ps_status FROM pop.us_stock_valuation_daily
WHERE (market_cap IS NOT NULL) <> (market_cap_status = 'ok') OR (pe_ttm IS NOT NULL) <> (pe_status = 'ok')
   OR (pb IS NOT NULL) <> (pb_status = 'ok') OR (ps_ttm IS NOT NULL) <> (ps_status = 'ok') OR pe_ttm <= 0 OR market_cap <= 0
```

### C6 accuracy — 分割當天市值沒有跟著分割比率跳動
```sql
WITH v AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, market_cap FROM pop.us_stock_valuation_daily
           ORDER BY symbol, trade_date, obtained_date DESC),
p AS MATERIALIZED (SELECT *, lag(market_cap) OVER (PARTITION BY symbol ORDER BY trade_date) AS before FROM v),
s AS MATERIALIZED (SELECT DISTINCT symbol, trade_date FROM pop.us_stock_daily
                   WHERE (share_ratio >= 1.9 OR share_ratio <= 0.55) AND event_kind <> 'spin_off')
SELECT p.symbol, p.trade_date, p.market_cap / p.before AS change FROM p JOIN s USING (symbol, trade_date)
WHERE p.before IS NOT NULL AND p.market_cap / p.before NOT BETWEEN 0.67 AND 1.5
```

### C7 validity — 流通股數和同一份申報的平均股數相符，不是單一股別或填錯單位
範圍 0.7～4 倍；掛牌或合併後的第一份申報可以到 50 倍，這種日子本益比會留空。
```sql
SELECT v.symbol, v.basis_date, max(b.outstanding_to_basic) AS ratio FROM pop.us_stock_valuation_daily v
JOIN pop.us_stock_valuation_basis b ON b.symbol = v.symbol AND b.basis_date = v.basis_date AND b.obtained_date = v.obtained_date
WHERE v.shares_source <> 'diluted_average' AND (b.outstanding_to_basic < 0.7 OR b.outstanding_to_basic > 50
   OR b.outstanding_to_basic > 4 AND v.pe_ttm IS NOT NULL)
GROUP BY v.symbol, v.basis_date
```

### C8 completeness — 最近 20 個交易日，美國申報公司至少九成有市值
```sql
WITH recent AS (SELECT DISTINCT trade_date FROM pop.us_stock_valuation_daily ORDER BY 1 DESC LIMIT 20)
SELECT trade_date, count(*) FILTER (WHERE market_cap IS NOT NULL) AS filled, count(*) AS companies
FROM pop.us_stock_valuation_daily JOIN recent USING (trade_date) WHERE market_cap_status <> 'foreign_filer'
GROUP BY trade_date HAVING count(*) FILTER (WHERE market_cap IS NOT NULL) < 0.9 * count(*)
```

### C9 point-in-time — 只有年報的外國公司：匯率當天已經公布、不超過 21 天，財報不超過 500 天
```sql
SELECT v.symbol, v.trade_date, v.fx_date, b.currency, b.period_end FROM pop.us_stock_valuation_daily v
JOIN pop.us_stock_valuation_basis b ON b.symbol = v.symbol AND b.basis_date = v.basis_date AND b.obtained_date = v.obtained_date
WHERE v.report_frequency <> b.report_frequency OR (b.currency = 'USD' AND v.fx_rate IS NOT NULL)
   OR v.fx_rate IS NULL AND b.currency <> 'USD' AND (v.pe_ttm IS NOT NULL OR v.pb IS NOT NULL OR v.ps_ttm IS NOT NULL)
   OR v.fx_date > v.trade_date - 5 OR v.fx_date < v.trade_date - 21
   OR v.report_frequency = 'annual' AND v.market_cap IS NOT NULL AND b.period_end < v.trade_date - 500
```

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q148_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q148_r152.md) | 第 152 輪：PR #118、#121 部署後回歸。 |
| 2026-12-30 | 9／9 PASS | 部署後回歸，I065～I073 |
