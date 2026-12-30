---
id: Q150
title: 用美股本益比、市銷率挑便宜股時，極端的倍數是真的便宜，還是申報的數字填錯單位？
strategy: value              # §5.1 價值
status: passing
stocks: [ETN, GPC, BE]
window: {since: 2009-07-23}
pop_tables: [us_stock_valuation_basis, us_stock_valuation_daily, us_stock_daily, sec_financial, sec_company]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I064, I065]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一天收盤後，依本益比或市銷率把 217 家美股公司排序，買最便宜的一組。

**品質目的**：排序會把錯誤的極端值排在最前面。公司申報時把股數、EPS 填錯一千倍，或把母公司單獨的營收 0 一起標記，都會變成「極便宜」或「極貴」。Q148 比對的是抽樣公司，這題檢查全部公司的分子與分母。

## 決策 SQL
```sql
SELECT symbol, trade_date, pe_ttm, ps_ttm, pb FROM pop.us_stock_valuation_daily
WHERE trade_date = (SELECT max(trade_date) FROM pop.us_stock_valuation_daily) AND pe_ttm IS NOT NULL ORDER BY pe_ttm LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 reasonableness — 近四季營收不可小於 0；公司規模夠大時也不可突然變 0
```sql
WITH b AS (
  SELECT symbol, basis_date, currency, revenue_ttm, lag(revenue_ttm) OVER (PARTITION BY symbol ORDER BY basis_date) AS before FROM (SELECT DISTINCT ON (symbol, basis_date) * FROM pop.us_stock_valuation_basis ORDER BY symbol, basis_date, obtained_date DESC) v
)
SELECT symbol, basis_date, revenue_ttm, before FROM b WHERE revenue_ttm < 0 OR (revenue_ttm = 0 AND before > 100000000)
```

### C2 reasonableness — 兩次財報之間，近四季營收不可變成 4 倍以上或不到四分之一（同幣別、原本超過 1 億）
```sql
WITH b AS (
  SELECT symbol, basis_date, currency, revenue_ttm, lag(revenue_ttm) OVER w AS before, lag(currency) OVER w AS before_currency
  FROM (SELECT DISTINCT ON (symbol, basis_date) * FROM pop.us_stock_valuation_basis ORDER BY symbol, basis_date, obtained_date DESC) v WHERE revenue_ttm IS NOT NULL WINDOW w AS (PARTITION BY symbol ORDER BY basis_date)
)
SELECT symbol, basis_date, revenue_ttm, before FROM b
WHERE before > 100000000 AND currency IS NOT DISTINCT FROM before_currency AND (revenue_ttm < before / 4 OR revenue_ttm > before * 4)
  -- 查證過的真實變化：T-Mobile 併入 MetroPCS（反向併購）；Nebius 出售俄羅斯業務後營收由 1.18 億升到 5.30 億美元
  AND (symbol, basis_date) NOT IN (('TMUS', DATE '2014-02-25'), ('NBIS', DATE '2026-05-01'))
```

### C3 consistency — internal — 用 EPS × 股數算的年度淨利，要和同一期申報的合併淨利同一量級（差 10 倍以內；合併淨利超過 1 千萬）
```sql
SELECT v.symbol, v.basis_date, v.net_income_ttm, g.value AS group_net_income
FROM (SELECT DISTINCT ON (symbol, basis_date) * FROM pop.us_stock_valuation_basis ORDER BY symbol, basis_date, obtained_date DESC) v JOIN pop.sec_company c ON c.ticker = v.symbol
JOIN pop.sec_financial g ON g.cik = c.cik AND g.metric = 'net_income_including_nci' AND g.period_type = 'annual' AND g.unit = coalesce(v.currency, 'USD')
 AND g.accession_number = v.newest_accession AND g.period_end = v.period_end AND NOT g.scale_suspect
WHERE v.net_income_basis = 'eps_x_shares' AND v.net_income_method = 'annual' AND abs(g.value) > 10000000 AND v.net_income_ttm <> 0   -- 0：申報的 EPS 是 0.00（VSAT 2020）
  AND abs(v.net_income_ttm) NOT BETWEEN abs(g.value) / 10 AND abs(g.value) * 10
```

### C4 reasonableness — 近四季淨利的絕對值不可超過近四季營收的 10 倍（營收超過 10 億）
```sql
SELECT symbol, basis_date, net_income_ttm, revenue_ttm FROM (SELECT DISTINCT ON (symbol, basis_date) * FROM pop.us_stock_valuation_basis ORDER BY symbol, basis_date, obtained_date DESC) v
WHERE revenue_ttm > 1000000000 AND abs(net_income_ttm) > 10 * revenue_ttm
```

### C5 completeness — 沒有本益比的日子都要寫明原因，寫 ok 的都要有值
```sql
SELECT symbol, trade_date, pe_ttm, pe_status FROM (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_valuation_daily ORDER BY symbol, trade_date, obtained_date DESC) v
WHERE (pe_status = 'ok') <> (pe_ttm IS NOT NULL) OR pe_status IS NULL
```

### C6 freshness — 每家公司的估值要跟到股價最後一天的 10 天內
```sql
SELECT v.symbol, max(v.trade_date) AS valuation, max(p.last_date) AS price
FROM pop.us_stock_valuation_daily v JOIN (SELECT symbol, max(trade_date) AS last_date FROM pop.us_stock_daily GROUP BY 1) p USING (symbol)
GROUP BY 1 HAVING max(p.last_date) - max(v.trade_date) > 10
```

## 已知限制
- 門檻只抓量級錯誤，抓不到差幾成的錯。
- C3 只檢查年報、而且只檢查用 EPS × 股數推算的公司；直接申報母公司淨利的由 Q148 比對原始申報。
- 出售部門的一次性利益會讓本益比真的低於 1（例如 VISN 2026 年），不算錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 2／6 PASS，C1、C2、C3、C4 FAIL | [run](../runs/2026-12-29_Q150_r151.md) | 第 151 輪出題並第一次執行 |
| 2026-12-29 | 5／6 PASS，C2 FAIL | [run](../runs/2026-12-29_Q150_r152.md) | 第 152 輪：PR #121 部署後回歸：[I064](../issues/I064-sec-scale-errors-in-valuation.md) 的 C1、C3、C4 已通過。C2 剩 2 列是同一個舊基礎造成 → 開 [I065](../issues/I065-stale-valuation-basis-after-correction.md)。 |
| 2026-12-30 | 6／6 PASS | 部署後回歸，I065～I073 |
