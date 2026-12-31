---
id: Q010
title: 金控 2882、2891、2886 目前本益比是否低於自身近 3 年中位數？
strategy: valuation
status: passing
stocks: ["2882", "2891", "2886"]
window: {since: 2023-11-05, until: 2026-11-27}
pop_tables: [company_valuation, mops_quarterly_financials, foreign_ownership, raw_foreign_ownership]
crawl:                       # 2026-12-05 起寫成「從空資料庫也能跑」：pop 被清空重建，不能假設 2882 已有資料
  - seed: company_list       # §8.1 依賴鏈：主題 seed 的母體
    filters: {stk_code: ["2882", "2891", "2886"]}
    budget: 3
  - seed: company_basic_info_list
    filters: {stk_code: ["2882", "2891", "2886"]}
    budget: 3
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2882", "2891", "2886"]}
    order_by: ["valuation_date"]
    since: 2023-11-05
    budget: 114              # 38 月（2023-11 ～ 2026-12）× 3 檔（BWIBBU_d 一天一次全市場呼叫，實際上游約 38 次）
  - seed: foreign_ownership_monthly_list   # C2 的普通股比例與股數變動區間（最早一季所屬年度 1/1 起）
    filters: {stk_code: ["2882", "2891", "2886"]}
    order_by: ["month_start_date"]
    since: 2022-01-01
    budget: 180              # 60 月 × 3 檔；MI_QFIIS 一天一次全市場呼叫，實際上游約 60 次
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2882", "2891", "2886"]}
    order_by: ["quarter_end"]
    since: 2022-01-01
    budget: 60               # 約 19 季 × 3 檔（MOPS 上限 60）
issues: []
last_run: 2026-12-31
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

### C2 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU）÷ MOPS 同四季單季 EPS 合計，落在「普通股比例 − 1%」到 1.02 之間（只判股本不變的列）
[I020](../issues/I020-2882-twse-per-eps-vs-mops.md)（2026-12-01 確認，L0）：TWSE 的 PER 分母是「近四季稅後淨利（未扣特別股股利）÷（普通股＋特別股）」，公告 EPS 是「扣掉特別股股利 ÷ 普通股」。所以比值 = 1（沒有特別股），或介於普通股比例（`foreign_ownership.issued_shares` ÷ 實收資本額 ÷ 10；2882 0.905）與 1 之間（加回的特別股股利讓它高於普通股比例）。季度用 BWIBBU 的「財報年/季」（[I025](../issues/I025-valuation-drops-report-period.md)）對齊，不必再排除 3 月取樣。沒有特別股的公司下限就是 0.99，仍是 ±1–2% 的嚴格比對（2330、2454、2317 實測 0.994–1.000）。
2026-12-05 與 [Q001](Q001-valuation-per-percentile.md) C6 用同一個可判定條件（[I036](../issues/I036-implied-eps-vs-share-count-change.md)，PR #85 review）：MOPS 單季 EPS 是累計 EPS 相減，累計 EPS 用會計年度年初起的加權股數；股本在「最早一季所屬年度 1/1 到 as_of」之間變動 > 0.5%、或該期間股數取樣不全時，四季合計沒有可比的股數基準，列為不可判定（不算違規、不算可比對），不再用最少／最多股數放寬區間。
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
), w AS (
  -- 四季中最早一季所屬會計年度的 1/1（財報季 fq = 4 時四季同一年度，否則從前一年度開始）
  SELECT v.*, make_date(CASE WHEN fq = 4 THEN fy ELSE fy - 1 END, 1, 1) AS fy_start FROM v
), m AS (
  SELECT w.*, s.n_q, s.mops_4q, sh.sh_min, sh.sh_max, sh.sh_months,
         (EXTRACT(YEAR FROM w.as_of) * 12 + EXTRACT(MONTH FROM w.as_of))
           - (EXTRACT(YEAR FROM w.fy_start) * 12 + 1) + 1 AS months_needed
  FROM w CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q FROM q
    WHERE q.stk_code = w.stk_code AND q.fiscal_year * 4 + q.quarter BETWEEN w.fy * 4 + w.fq - 3 AND w.fy * 4 + w.fq) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max,
           count(DISTINCT date_trunc('month', f.as_of)) AS sh_months
    FROM pop.foreign_ownership f
    WHERE f.stk_code = w.stk_code AND f.as_of BETWEEN w.fy_start AND w.as_of AND f.issued_shares IS NOT NULL) sh
), judged AS (
  SELECT * FROM m
  WHERE n_q = 4 AND mops_4q > 0 AND sh_months >= months_needed AND sh_max <= sh_min * 1.005
)
SELECT stk_code, as_of, frp, round(eps_ttm, 3) AS twse_implied_eps, mops_4q, round(common_ratio, 4) AS common_ratio,
       round(eps_ttm / mops_4q, 4) AS ratio, round(common_ratio - 0.01, 4) AS lo
FROM judged
WHERE eps_ttm / mops_4q NOT BETWEEN common_ratio - 0.01 AND 1.02
```
可比對列數（單列：第一欄 `comparable` 必須 > 0，否則 INCONCLUSIVE；`undeterminable`、`by_stock` 同 Q001 C6；2026-12-01 舊規則：2882 12 列，期間股本沒變；新規則尚未重跑）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2882','2891','2886') AND eps IS NOT NULL
), v AS (
  SELECT v.stk_code, v.as_of,
         split_part(v.financial_report_period, '/', 1)::INT + 1911 AS fy,
         split_part(v.financial_report_period, '/', 2)::INT AS fq
  FROM pop.company_valuation v
  JOIN pop.company_basic_info_list b ON b.stk_code = v.stk_code
  JOIN pop.foreign_ownership f ON f.stk_code = v.stk_code AND f.as_of = v.as_of
  WHERE v.stk_code IN ('2882','2891','2886') AND v.as_of >= DATE '2023-11-05'
    AND v.eps_ttm IS NOT NULL AND v.financial_report_period IS NOT NULL
), w AS (
  SELECT v.*, make_date(CASE WHEN fq = 4 THEN fy ELSE fy - 1 END, 1, 1) AS fy_start FROM v
), m AS (
  SELECT w.*, s.n_q, s.mops_4q, sh.sh_min, sh.sh_max, sh.sh_months,
         (EXTRACT(YEAR FROM w.as_of) * 12 + EXTRACT(MONTH FROM w.as_of))
           - (EXTRACT(YEAR FROM w.fy_start) * 12 + 1) + 1 AS months_needed
  FROM w CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q FROM q
    WHERE q.stk_code = w.stk_code AND q.fiscal_year * 4 + q.quarter BETWEEN w.fy * 4 + w.fq - 3 AND w.fy * 4 + w.fq) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max,
           count(DISTINCT date_trunc('month', f.as_of)) AS sh_months
    FROM pop.foreign_ownership f
    WHERE f.stk_code = w.stk_code AND f.as_of BETWEEN w.fy_start AND w.as_of AND f.issued_shares IS NOT NULL) sh
), c AS (
  SELECT stk_code, coalesce(sh_months >= months_needed AND sh_max <= sh_min * 1.005, false) AS ok
  FROM m WHERE n_q = 4 AND mops_4q > 0
)
-- 單列彙總：run_checks 讀第一列的 comparable（= 0 → INCONCLUSIVE）；by_stock 是逐股「可比對/不可判定」診斷
SELECT count(*) FILTER (WHERE ok) AS comparable,
       count(*) FILTER (WHERE NOT ok) AS undeterminable,
       (SELECT string_agg(stk_code || ' ' || n_ok || '/' || n_bad, ', ' ORDER BY stk_code)
        FROM (SELECT stk_code, count(*) FILTER (WHERE ok) AS n_ok, count(*) FILTER (WHERE NOT ok) AS n_bad
              FROM c GROUP BY stk_code) s) AS by_stock
FROM c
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

### C6 availability — 外資持股的 raw 沒有被凍結成 NULL（全表；[I037](../issues/I037-mi-qfiis-today-empty-body-frozen.md) 復發防線：當天盤後未公布時 MI_QFIIS 回空 body，修前 502 被凍結成 NULL）
```sql
SELECT stk_code, as_of FROM pop.raw_foreign_ownership WHERE foreign_ownership IS NULL
```

### C7 timeliness — 外資持股的資料日不晚於 as_of、落後不超過 12 天（全表；春節最長休市約 9 個交易日，同 Q001 C5 門檻；I037 修後當天未公布會回溯到前一交易日；剛掛牌 62 天內官方表還沒列的除外）
```sql
SELECT stk_code, as_of, data_date FROM pop.foreign_ownership f
WHERE (data_date IS NULL AND NOT EXISTS (SELECT 1 FROM pop.company_basic_info_list b WHERE b.stk_code = f.stk_code AND f.as_of - b.listing_date BETWEEN 0 AND 62)) OR data_date > as_of OR as_of - data_date > 12
```

## 已知限制
- 虧損期間 PER 為 NULL，中位數只算非 NULL 月份。
- 金控的 TWSE 隱含 EPS 比 MOPS EPS 低 2–7%，是 TWSE 的 PER 口徑（分母含特別股、分子未扣特別股股利），不是錯值（[I020](../issues/I020-2882-twse-per-eps-vs-mops.md)，L0）。決策只用 TWSE 公布的 PER，金控之間比較 PER 時要知道有特別股的金控 PER 會偏高。
- 2882 2026Q3 曾在 2026-11-14 取樣時被凍結成 Q2（[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md)，2026-12-01 修好：金控期限 11-29），C3 現在 PASS。
- 金融業沒有毛利率等科目（[I009](../issues/I009-mops-quarterly-financial-companies.md)），本題不用。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q010.md) | 資料庫清空後第一次執行；C2 可比對 74、不可判定 40；2891 PER 128% 中位數 → 不追價；補爬發現 [I037](../issues/I037-mi-qfiis-today-empty-body-frozen.md) |
| 2026-12-05 | PASS 7／7 | [run](../runs/2026-12-05_Q010_r84.md) | 第 84 輪修復同步：I037 修後重跑並關單；新增 C6（外資持股 raw NULL，全表）、C7（資料日落後 ≤ 12 天，全表）；C2 可比對 77、不可判定 37 |
| 2026-12-21 | PASS 7／7 | [r138](../runs/2026-12-21_Q010_r138.md) | 輪替重跑（重建後）：補 319 列重建缺口；2891 → 不追價 |
| 2026-12-31 | 7／7 PASS | [run](../runs/2026-12-31_Q010_r162.md) | 第 162 輪：C7 接受剛掛牌、官方表還沒列的公司 |
