---
id: Q007
title: 2330、2454、6488、2882、7769 近四季 EPS 年增是否 > 20%？yfinance 與 MOPS 的季 EPS 對得起來嗎？
strategy: growth
status: passing
stocks: ["2330", "2454", "6488", "2882", "7769"]
window: {since: 2024-10-01, until: 2026-11-26}
pop_tables: [mops_quarterly_financials, financial_quarterly_yfinance, financial_yearly_yfinance]
crawl:
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2454", "6488", "2882", "7769"]}
    order_by: ["quarter_end"]
    budget: 20               # MOPS；每檔最近 8 季，已有的不重爬（2330／2454／6488 已有 2024Q3 起）
  - seed: financial_quarter_yfinance_list
    filters: {stk_code: ["2330", "2454", "6488", "2882", "7769"]}
    order_by: ["quater"]
    budget: 10               # yfinance；I016 後 seed 是最近 2 個已過的公告期限（每檔 2 列）
  # financial_year_yfinance_list 不補爬：I016 後只產生最近的 3/31，2026-03-31 已在 Yahoo 窗口外（只會凍結成 found=false）
issues: []
last_run: 2026-12-01
---

## 決策情境
近四季 EPS 合計（TTM）比前四季成長 > 20% → 列入成長股觀察名單。決策用 MOPS（官方、point-in-time）；
yfinance 只當交叉驗證。上櫃（6488）、金融（2882）、近一年新上市（7769，2025-11-27 上市）都要算得出來。

## 決策 SQL
決策時點 T＝台北時間今天；只用 `available_date <= T` 的季度（PIT，README §13），依會計季排序，並檢查 8 季連續（[I027](../issues/I027-ttm-without-contiguity-check.md)）。2026-12-01 改寫：舊版不看 `available_date`、以 `data_date` 排序，空列（NULL）排在最前面讓 2882、6488、7769 的 TTM 錯位。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS decision_date),
q AS (
  SELECT m.stk_code, m.fiscal_year, m.quarter, max(m.data_date) AS data_date, max(m.eps) AS eps
  FROM pop.mops_quarterly_financials m CROSS JOIN t
  WHERE m.stk_code IN ('2330','2454','6488','2882','7769')
    AND m.eps IS NOT NULL AND m.available_date <= t.decision_date
  GROUP BY m.stk_code, m.fiscal_year, m.quarter
), r AS (
  SELECT *, fiscal_year * 4 + quarter AS k,
         row_number() OVER (PARTITION BY stk_code ORDER BY fiscal_year DESC, quarter DESC) AS rn
  FROM q
)
SELECT stk_code,
       max(data_date) FILTER (WHERE rn = 1) AS latest_quarter,
       sum(eps) FILTER (WHERE rn <= 4) AS eps_ttm,
       sum(eps) FILTER (WHERE rn BETWEEN 5 AND 8) AS eps_ttm_prev,
       CASE WHEN count(*) FILTER (WHERE rn <= 8) = 8
                  AND count(DISTINCT k) FILTER (WHERE rn <= 8) = 8
                  AND max(k) FILTER (WHERE rn = 1) - min(k) FILTER (WHERE rn <= 8) = 7
            THEN round(100 * (sum(eps) FILTER (WHERE rn <= 4)
                              / NULLIF(sum(eps) FILTER (WHERE rn BETWEEN 5 AND 8), 0) - 1), 1)
            ELSE NULL END AS ttm_yoy_pct,
       count(*) FILTER (WHERE rn <= 8) AS quarters_used,
       count(*) FILTER (WHERE rn <= 8) = 8
         AND count(DISTINCT k) FILTER (WHERE rn <= 8) = 8
         AND max(k) FILTER (WHERE rn = 1) - min(k) FILTER (WHERE rn <= 8) = 7 AS consecutive_8q
FROM r
GROUP BY stk_code
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — MOPS 有 2024Q4–2026Q3 連續 8 季（7769 從上市後那季起；2882 金融業 Q3 期限 11/14 已過）
```sql
WITH e AS (
  SELECT s.stk_code, (date_trunc('quarter', g) + INTERVAL '3 months' - INTERVAL '1 day')::date AS quarter_end
  FROM unnest(ARRAY['2330','2454','6488','2882','7769']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2024-10-01', DATE '2026-07-01', INTERVAL '3 months') AS g
)
SELECT e.stk_code, e.quarter_end AS missing_quarter
FROM e
WHERE NOT EXISTS (SELECT 1 FROM pop.mops_quarterly_financials m
                  WHERE m.stk_code = e.stk_code AND m.data_date = e.quarter_end)
  AND NOT (e.stk_code = '7769' AND e.quarter_end < DATE '2025-12-31')
```

### C2 availability — yfinance 回 found=true 的列，TTM 與最新一季都有值（季表與年表）
[I016](../issues/I016-yfinance-financials-ttm-always-null.md)（2026-12-01 修）：Yahoo 只保留約 5 季，as_of 落在窗口外時 API 回 `found=false`（`outside_yahoo_window` 等 reason，方案 B），不再是 `found=true` 的空結果；seed 改成「最近已過的公告期限」（方案 A）。所以這裡只檢查 `found=true` 的列——修前 1,331 列全部 `found=true` 而 TTM 為 NULL。
```sql
SELECT 'quarterly' AS tbl, n.stk_code, n.as_of, n.latest_quarter_date, n.latest_quarter_eps, n.eps_ttm, n.revenue_ttm
FROM pop.financial_quarterly_yfinance n
JOIN pop.raw_quarterly_financials_yfinance r ON r.stk_code = n.stk_code AND r.as_of = n.as_of
WHERE n.stk_code IN ('2330','2454','6488','2882','7769') AND r.financials->>'found' = 'true'
  AND (n.eps_ttm IS NULL OR n.latest_quarter_eps IS NULL)
UNION ALL
SELECT 'yearly', n.stk_code, n.as_of, n.latest_quarter_date, n.latest_quarter_eps, n.eps_ttm, n.revenue_ttm
FROM pop.financial_yearly_yfinance n
JOIN pop.raw_yearly_financials_yfinance r ON r.stk_code = n.stk_code AND r.as_of = n.as_of
WHERE n.stk_code IN ('2330','2454','6488','2882','7769') AND r.financials->>'found' = 'true'
  AND (n.eps_ttm IS NULL OR n.latest_quarter_eps IS NULL)
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.raw_quarterly_financials_yfinance
WHERE stk_code IN ('2330','2454','6488','2882','7769') AND financials->>'found' = 'true'
```

### C3 cross-source — yfinance 最新一季 EPS = MOPS 同季單季 EPS（誤差 0.05 元或 2%）
```sql
WITH y AS (
  SELECT stk_code, as_of, latest_quarter_date, latest_quarter_eps FROM pop.financial_quarterly_yfinance
  UNION ALL
  SELECT stk_code, as_of, latest_quarter_date, latest_quarter_eps FROM pop.financial_yearly_yfinance
)
SELECT y.stk_code, y.as_of, y.latest_quarter_date, y.latest_quarter_eps AS yfinance_eps, m.eps AS mops_eps
FROM y JOIN pop.mops_quarterly_financials m ON m.stk_code = y.stk_code AND m.data_date = y.latest_quarter_date
WHERE y.stk_code IN ('2330','2454','6488','2882','7769')
  AND abs(y.latest_quarter_eps - m.eps) > GREATEST(0.05, 0.02 * abs(m.eps))
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH y AS (
  SELECT stk_code, latest_quarter_date, latest_quarter_eps FROM pop.financial_quarterly_yfinance
  UNION ALL
  SELECT stk_code, latest_quarter_date, latest_quarter_eps FROM pop.financial_yearly_yfinance
)
SELECT count(*) FROM y JOIN pop.mops_quarterly_financials m ON m.stk_code = y.stk_code AND m.data_date = y.latest_quarter_date
WHERE y.stk_code IN ('2330','2454','6488','2882','7769') AND y.latest_quarter_eps IS NOT NULL
```

### C4 point-in-time — yfinance 回的最新一季，在 as_of 當天已過法定公告期限
期限：Q1 5/15、Q2 8/14（金融業 8/31，這裡一律用 8/31 從寬）、Q3 11/14、Q4 隔年 3/31（`app/pit.py`）。
```sql
WITH y AS (
  SELECT 'quarterly' AS tbl, stk_code, as_of, latest_quarter_date FROM pop.financial_quarterly_yfinance
  UNION ALL
  SELECT 'yearly', stk_code, as_of, latest_quarter_date FROM pop.financial_yearly_yfinance
)
SELECT tbl, stk_code, as_of, latest_quarter_date,
       CASE extract(month FROM latest_quarter_date)::int
         WHEN 3 THEN latest_quarter_date + 45 WHEN 6 THEN latest_quarter_date + 62
         WHEN 9 THEN latest_quarter_date + 45
         ELSE make_date(extract(year FROM latest_quarter_date)::int + 1, 3, 31) END AS deadline
FROM y
WHERE stk_code IN ('2330','2454','6488','2882','7769') AND latest_quarter_date IS NOT NULL
  AND CASE extract(month FROM latest_quarter_date)::int
        WHEN 3 THEN latest_quarter_date + 45 WHEN 6 THEN latest_quarter_date + 62
        WHEN 9 THEN latest_quarter_date + 45
        ELSE make_date(extract(year FROM latest_quarter_date)::int + 1, 3, 31) END > as_of
```

### C5 validity — MOPS 單季 EPS 在合理範圍（-50 ～ 200 元）
```sql
SELECT stk_code, data_date, eps
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2330','2454','6488','2882','7769') AND data_date >= DATE '2024-10-01'
  AND (eps IS NULL OR eps NOT BETWEEN -50 AND 200)
  AND NOT (stk_code = '7769' AND data_date < DATE '2025-12-31')   -- 同 C1：7769 上市前的季度（2024Q4 只有營益分析、沒有 EPS）
```

## 已知限制
- 決策 SQL 只有在 8 個不同且連續季度齊全時才回傳 TTM 年增率；缺季時 `consecutive_8q=false`、`ttm_yoy_pct=NULL`。
- 7769 在 2025-11-27 上市，上市前的季度 MOPS 沒有，C1 從 2025Q4 起要求。
- yfinance 的季資料只保留最近約 5 季（出題時實測 2330：2025-09-30 ～ 2026-09-30）。[I016](../issues/I016-yfinance-financials-ttm-always-null.md) 修好後 seed 只在「最近已過的公告期限」取樣，窗口外回 `found=false`＋reason，不再是 `found=true` 的空結果。
- **Yahoo 對多數台股沒有單獨的 Q4 EPS**（公司只公告全年 EPS），任何連續 4 季都含 Q4，所以 EPS TTM 只有 2330 這類單獨公告 Q4 的公司算得出來（2026-12-01：1,540 列中 2 列）；其餘回 `reason: eps_not_reported_on_yahoo`，淨利 TTM 仍有值（1,334 列）。C2 只檢查 `found=true` 的列，可比對列數因此很少；要 EPS TTM 用 MOPS（`mops_quarterly_financials`）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-01 | passing（5／5） | [run](../runs/2026-12-01_Q007.md) | 指令 7 第一次執行：決策 SQL 改成 PIT（只用 available_date ≤ T、會計季排序、8 季連續）；2330、2882、6488 列入觀察 |
