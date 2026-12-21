---
id: Q047
title: 上市大盤現金殖利率是否高於近 5 年中位數？大盤估值的 raw 都拿得到、家數穩定、計數對得起來嗎？
strategy: market             # §5.1 市場
status: passing
stocks: []
window: {since: 2021-11-01, until: 2026-11-29}
pop_tables: [market_valuation_summary]
crawl:
  - seed: market_valuation_date_list
    filters: {}
    order_by: ["valuation_date"]
    since: 2021-11-01        # 出題時（2026-11-29）窗口內 61 列都已爬（Q006、Q038）；之後每月新增 1 列
    budget: 2                # TWSE BWIBBU_d
issues: []
last_run: 2026-11-29
---

## 決策情境
最新取樣日的大盤殖利率 ≥ 近 5 年中位數 → 「股息相對便宜」，存股型資金可分批進場；< 中位數 → 「股息偏貴」，不以高股息理由加碼。

邊界案例：2022 年空頭（殖利率高點）與 2026 年多頭（殖利率低點）都在窗口內；2 月春節月份的取樣日回溯。

## 決策 SQL
```sql
WITH v AS (
  SELECT as_of, market_dividend_yield_pct AS y FROM pop.market_valuation_summary WHERE as_of >= DATE '2021-11-01'
)
SELECT (SELECT as_of FROM v ORDER BY as_of DESC LIMIT 1) AS latest_as_of,
       round((SELECT y FROM v ORDER BY as_of DESC LIMIT 1)::numeric, 2) AS latest_yield,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY y))::numeric, 2) AS median_5y,
       count(*) AS n_months,
       CASE WHEN (SELECT y FROM v ORDER BY as_of DESC LIMIT 1) >= percentile_cont(0.5) WITHIN GROUP (ORDER BY y)
            THEN '股息相對便宜' ELSE '股息偏貴' END AS signal
FROM v
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 窗口內的大盤估值 raw 都是 found=true，沒有 source_errors
```sql
SELECT valuation_date, market_valuation_summary->>'found' AS found, market_valuation_summary ? 'source_errors' AS has_errors
FROM pop.raw_market_valuation_summary
WHERE valuation_date >= DATE '2021-11-01'
  AND (market_valuation_summary IS NULL OR market_valuation_summary->>'found' <> 'true' OR market_valuation_summary ? 'source_errors')
```

### C2 completeness — 每月 5 日都有一筆，且殖利率有值（2021-11 起）
```sql
SELECT (date_trunc('month', g) + INTERVAL '4 days')::date AS missing_as_of
FROM generate_series(DATE '2021-11-01', CURRENT_DATE, INTERVAL '1 month') AS g
WHERE (date_trunc('month', g) + INTERVAL '4 days')::date <= CURRENT_DATE
  AND NOT EXISTS (SELECT 1 FROM pop.market_valuation_summary m
                  WHERE m.as_of = (date_trunc('month', g) + INTERVAL '4 days')::date AND m.market_dividend_yield_pct IS NOT NULL)
```

### C3 reasonableness — 成分股家數相鄰兩個月變動 ≤ 3%（全表）
門檻理由：上市家數每月只增減幾家，全表 114 組相鄰月份最大變動 1.05%。BWIBBU_d 某天只回一部分股票（頁面截斷、[I023](../issues/I023-mops-revenue-page-truncated.md) 類的失效）時家數會突然少一截，加總的市值與殖利率跟著錯。
```sql
WITH m AS (
  SELECT as_of, constituent_count AS c, lag(constituent_count) OVER (ORDER BY as_of) AS prev_c, lag(as_of) OVER (ORDER BY as_of) AS prev_as_of
  FROM pop.market_valuation_summary
)
SELECT prev_as_of, as_of, prev_c, c FROM m
WHERE prev_as_of >= as_of - 35 AND abs(c - prev_c) > 0.03 * prev_c
```

### C4 validity — 計數自洽且殖利率在 0.5%–10%（全表）：各指標納入家數 ≤ 成分股家數，成分股 ＋ 排除 = 總列數
出題時（2026-11-29）全表 115 列、0 違規；殖利率實際範圍 1.53%–5.53%。
```sql
SELECT as_of, total_rows, constituent_count, excluded_count, per_included, pbr_included, yield_included, market_dividend_yield_pct
FROM pop.market_valuation_summary
WHERE per_included > constituent_count OR pbr_included > constituent_count OR yield_included > constituent_count
   OR constituent_count + excluded_count <> total_rows
   OR market_dividend_yield_pct < 0.5 OR market_dividend_yield_pct > 10
```

## 已知限制
- **沒有錯值防線**：大盤殖利率是同一份個股 BWIBBU_d 資料加總（`app/valuation_source.py`），資料庫裡沒有獨立來源；TWSE 不提供大盤殖利率的逐月 API。準確性在 run 的維度結論寫「未驗證」，投資面結論也要寫出這點（README §5.2）。候選來源：TWSE 月報「證券市場重要指標」的殖利率（PDF）。
- `excluded_count` 超過總列數 1% 的月份有 86 個（多為無收盤價的股票），不當成異常；C4 只要求計數加總一致。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C4 0 違規；最新殖利率 1.83% < 5 年中位數 2.87% → 股息偏貴 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q047.md) | 4／4 PASS；殖利率 1.83% < 中位數 2.87% → 股息偏貴 |
| 2026-12-21 | PASS 4／4 | [r144](../runs/2026-12-21_Q047_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
