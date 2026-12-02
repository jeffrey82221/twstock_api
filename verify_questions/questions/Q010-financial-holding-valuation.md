---
id: Q010
title: 金控 2882、2891、2886 目前本益比是否低於自身近 3 年中位數？
strategy: valuation
status: draft
stocks: ["2882", "2891", "2886"]
window: {since: 2023-11-05, until: 2026-11-27}
pop_tables: [company_valuation, mops_quarterly_financials]
crawl:                       # 出題時：2882 估值只有 2026-06 起 6 個月、季報 12 季；2891、2886 都還沒有
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2882", "2891", "2886"]}
    order_by: ["valuation_date"]
    budget: 102              # 3 年 × 12 月 × 3 檔 − 2882 已有 6 個月（TWSE 上限 120）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2891", "2886"]}
    order_by: ["quarter_end"]
    budget: 32               # 3 年 × 4 季 × 2 檔 + 窗口前 4 季（MOPS 上限 60）
issues: []
last_run: null
---

## 決策情境
目前 PER 低於自身近 3 年中位數的 80%，且近四季 EPS（MOPS）為正 → 列入金融股分批買進觀察；
PER 高於中位數的 120% → 不追價。

## 決策 SQL
```sql
WITH v AS (
  SELECT stk_code, as_of, per FROM pop.company_valuation
  WHERE stk_code IN ('2882','2891','2886') AND as_of >= DATE '2023-11-05' AND per IS NOT NULL
), latest AS (
  SELECT DISTINCT ON (stk_code) stk_code, as_of, per FROM v ORDER BY stk_code, as_of DESC
)
SELECT l.stk_code, l.as_of, l.per,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY per) FROM v WHERE v.stk_code = l.stk_code) AS per_median_3y,
       (SELECT count(*) FROM v WHERE v.stk_code = l.stk_code) AS n_months,
       (SELECT sum(eps) FROM (SELECT DISTINCT fiscal_year, quarter, eps FROM pop.mops_quarterly_financials m
                              WHERE m.stk_code = l.stk_code AND m.available_date <= l.as_of AND m.eps IS NOT NULL
                              ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) q) AS mops_eps_4q
FROM latest l ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2023-11 起每月 5 日都有估值
```sql
WITH e AS (
  SELECT s.stk_code, g::date AS as_of
  FROM unnest(ARRAY['2882','2891','2886']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2023-11-05', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM e LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.stk_code IS NULL
```

### C2 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU）÷ MOPS 同四季單季 EPS 合計，落在「普通股比例 − 1%」到 1.02 之間
[I020](../issues/I020-2882-twse-per-eps-vs-mops.md)（2026-12-01 確認，L0）：TWSE 的 PER 分母是「近四季稅後淨利（未扣特別股股利）÷（普通股＋特別股）」，公告 EPS 是「扣掉特別股股利 ÷ 普通股」。所以比值 = 1（沒有特別股），或介於普通股比例（`foreign_ownership.issued_shares` ÷ 實收資本額 ÷ 10；2882 0.905）與 1 之間（加回的特別股股利讓它高於普通股比例）。季度用 BWIBBU 的「財報年/季」（[I025](../issues/I025-valuation-drops-report-period.md)）對齊，不必再排除 3 月取樣。沒有特別股的公司下限就是 0.99，仍是 ±1–2% 的嚴格比對（2330、2454、2317 實測 0.994–1.000）。
2026-12-02 與 [Q001](Q001-valuation-per-percentile.md) C6 合併成同一個寫法（[I036](../issues/I036-implied-eps-vs-share-count-change.md)）：四季內股本變動時，PER 分母是當時股數、公告 EPS 是加權平均股數，所以下限再乘「四季期間最少股數 ÷ 當時股數」，上限用「最多股數 ÷ 當時股數」＋2%。期間（BWIBBU 財報季往前 3 季的季初到 as_of）沒有股數取樣時，因子是 1，等於原本的區間。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2882','2891','2886') AND eps IS NOT NULL
), v AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, v.financial_report_period AS frp,
         split_part(v.financial_report_period, '/', 1)::INT + 1911 AS fy,
         split_part(v.financial_report_period, '/', 2)::INT AS fq,
         f.issued_shares AS sh_end,
         f.issued_shares::NUMERIC / (b.paid_in_capital / 10.0) AS common_ratio
  FROM pop.company_valuation v
  JOIN pop.company_basic_info_list b ON b.stk_code = v.stk_code
  JOIN pop.foreign_ownership f ON f.stk_code = v.stk_code AND f.as_of = v.as_of
  WHERE v.stk_code IN ('2882','2891','2886') AND v.as_of >= DATE '2023-11-05'
    AND v.eps_ttm IS NOT NULL AND v.financial_report_period IS NOT NULL
), m AS (
  SELECT v.*, s.n_q, s.mops_4q, sh.sh_min, sh.sh_max
  FROM v CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q FROM q
    WHERE q.stk_code = v.stk_code AND q.fiscal_year * 4 + q.quarter BETWEEN v.fy * 4 + v.fq - 3 AND v.fy * 4 + v.fq) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max FROM pop.foreign_ownership f
    WHERE f.stk_code = v.stk_code
      AND f.as_of BETWEEN (make_date(v.fy, (v.fq - 1) * 3 + 1, 1) - INTERVAL '9 months')::DATE AND v.as_of) sh
), b AS (
  SELECT *, common_ratio * least(1, sh_min / sh_end) - 0.01 AS lo, greatest(1, sh_max / sh_end) + 0.02 AS hi
  FROM m WHERE n_q = 4 AND mops_4q > 0
)
SELECT stk_code, as_of, frp, round(eps_ttm, 3) AS twse_implied_eps, mops_4q, round(common_ratio, 4) AS common_ratio,
       round(eps_ttm / mops_4q, 4) AS ratio, round(lo, 4) AS lo, round(hi, 4) AS hi
FROM b
WHERE eps_ttm / mops_4q NOT BETWEEN lo AND hi
```
可比對列數（必須 > 0，否則 INCONCLUSIVE；2026-12-01：2882 12 列）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2882','2891','2886') AND eps IS NOT NULL
), v AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, v.financial_report_period AS frp,
         split_part(v.financial_report_period, '/', 1)::INT + 1911 AS fy,
         split_part(v.financial_report_period, '/', 2)::INT AS fq,
         f.issued_shares::NUMERIC / (b.paid_in_capital / 10.0) AS common_ratio
  FROM pop.company_valuation v
  JOIN pop.company_basic_info_list b ON b.stk_code = v.stk_code
  JOIN pop.foreign_ownership f ON f.stk_code = v.stk_code AND f.as_of = v.as_of
  WHERE v.stk_code IN ('2882','2891','2886') AND v.as_of >= DATE '2023-11-05'
    AND v.eps_ttm IS NOT NULL AND v.financial_report_period IS NOT NULL
), m AS (
  SELECT v.*, s.n_q, s.mops_4q
  FROM v CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q FROM q
    WHERE q.stk_code = v.stk_code AND q.fiscal_year * 4 + q.quarter BETWEEN v.fy * 4 + v.fq - 3 AND v.fy * 4 + v.fq) s
)
SELECT count(*) FROM m WHERE n_q = 4 AND mops_4q > 0
```

### C3 uniqueness — 每檔每季只有一列季報（[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md)）
```sql
SELECT stk_code, fiscal_year, quarter, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2882','2891','2886') AND fiscal_year IS NOT NULL
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 point-in-time — 季報的公告日不晚於 as_of，且晚於季末
```sql
SELECT stk_code, as_of, data_date, available_date
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2882','2891','2886') AND fiscal_year IS NOT NULL
  AND (available_date > as_of OR available_date <= data_date)
```

### C5 validity — 金控 PER 介於 0 與 60、PBR 介於 0 與 5
```sql
SELECT stk_code, as_of, per, pbr FROM pop.company_valuation
WHERE stk_code IN ('2882','2891','2886') AND as_of >= DATE '2023-11-05'
  AND (per <= 0 OR per > 60 OR pbr <= 0 OR pbr > 5)
```

## 已知限制
- 虧損期間 PER 為 NULL，中位數只算非 NULL 月份。
- 金控的 TWSE 隱含 EPS 比 MOPS EPS 低 2–7%，是 TWSE 的 PER 口徑（分母含特別股、分子未扣特別股股利），不是錯值（[I020](../issues/I020-2882-twse-per-eps-vs-mops.md)，L0）。決策只用 TWSE 公布的 PER，金控之間比較 PER 時要知道有特別股的金控 PER 會偏高。
- 2882 2026Q3 曾在 2026-11-14 取樣時被凍結成 Q2（[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md)，2026-12-01 修好：金控期限 11-29），C3 現在 PASS。
- 金融業沒有毛利率等科目（[I009](../issues/I009-mops-quarterly-financial-companies.md)），本題不用。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
