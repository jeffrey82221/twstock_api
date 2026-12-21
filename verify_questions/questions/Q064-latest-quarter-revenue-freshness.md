---
id: Q064
title: 2317、1101、2603 最新一季單季 EPS 是否年增、最新月營收是否年增？最新一季與最新一月都已入庫嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2317", "1101", "2603"]
window: {since: 2025-07-01, until: 2026-12-05}
pop_tables: [mops_quarterly_financials, monthly_revenue_twse]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2317", "1101", "2603"]}
    order_by: ["quarter_end"]
    since: 2025-07-01        # 2025Q3（年增的比較基準）～ 2026Q3
    budget: 15               # 5 季 × 3 檔
  - seed: financial_month_twse_list
    filters: {stk_code: ["2317", "1101", "2603"]}
    order_by: ["as_of_date"]
    since: 2025-11-10        # 營收月 2025-10 ～ 2026-10（C5 要 2025Q4 起每季三個月）
    budget: 42               # 13 月 × 3 檔（t21sc03 一個月一頁全市場，上游約 13 次；MOPS 合計 54 ≤ 60）  # 2026-12-21 第 140 輪：重建缺口 42 列，原 39
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（台北），只用 T 當天已公告的資料（§13.3 第 1 條）。
最新一季單季 EPS 年增 **且** 最新月營收年增率 > 0 → 列入成長觀察；兩者都衰退 → 降低權重；其餘不動作。

邊界案例：2603（長榮）是航運股，獲利循環大、可能出現 EPS 大幅衰退；1101（台泥）傳產；2317 大型權值。T 落在 Q3 期限（11-14）之後、12 月營收公告（12-10）之前，所以最新一季是 2026Q3、最新營收月是 2026-10。

## 決策 SQL
```sql
WITH t AS (SELECT DATE '2026-12-05' AS d),
q AS (
  SELECT DISTINCT m.stk_code, m.fiscal_year, m.quarter, m.eps
  FROM pop.mops_quarterly_financials m, t
  WHERE m.stk_code IN ('2317','1101','2603') AND m.available_date <= t.d AND m.eps IS NOT NULL AND m.fiscal_year IS NOT NULL
), lq AS (
  SELECT DISTINCT ON (stk_code) stk_code, fiscal_year, quarter, eps FROM q ORDER BY stk_code, fiscal_year DESC, quarter DESC
), r AS (
  SELECT DISTINCT ON (m.stk_code) m.stk_code, m.latest_month_label, m.latest_month_yoy_pct
  FROM pop.monthly_revenue_twse m, t
  WHERE m.stk_code IN ('2317','1101','2603') AND m.available_date <= t.d AND m.latest_month_value IS NOT NULL
  ORDER BY m.stk_code, m.latest_month_label DESC
)
SELECT lq.stk_code, lq.fiscal_year || 'Q' || lq.quarter AS latest_q, lq.eps, y.eps AS eps_same_q_last_year,
       r.latest_month_label, r.latest_month_yoy_pct,
       CASE WHEN lq.eps > y.eps AND r.latest_month_yoy_pct > 0 THEN '列入成長觀察'
            WHEN lq.eps < y.eps AND r.latest_month_yoy_pct < 0 THEN '降低權重'
            ELSE '不動作' END AS signal
FROM lq
LEFT JOIN q y ON y.stk_code = lq.stk_code AND y.fiscal_year = lq.fiscal_year - 1 AND y.quarter = lq.quarter
LEFT JOIN r ON r.stk_code = lq.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 freshness — 每檔的最新營收月是「台北今天已過的最近一個 10 日」公告的那個月
月營收法定期限是次月 10 日（`app/pit.py` `revenue_available_date`）。今天 12-05 → 最近已過的 10 日是 11-10 → 營收月 2026/10。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
e AS (SELECT (date_trunc('month', d - 9) + INTERVAL '9 days')::date AS expected_as_of FROM t)
SELECT s.stk_code, max(r.as_of) AS latest_as_of, (SELECT expected_as_of FROM e) AS expected_as_of
FROM unnest(ARRAY['2317','1101','2603']) AS s(stk_code)
LEFT JOIN pop.monthly_revenue_twse r ON r.stk_code = s.stk_code AND r.latest_month_value IS NOT NULL
GROUP BY s.stk_code
HAVING max(r.as_of) IS DISTINCT FROM (SELECT expected_as_of FROM e)
```

### C2 freshness — 每檔的最新一季是「台北今天已過的最近一個季報期限」那一季
期限依 seed（`db/poc/mops_quarterly_financials_quarter_list.sql`）：Q1 5/15、Q2 8/31、Q3 11/14、Q4 隔年 3/31（三檔都不是金控）。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
dl AS (
  SELECT y * 4 + q AS k, CASE q WHEN 1 THEN make_date(y, 5, 15) WHEN 2 THEN make_date(y, 8, 31)
                                WHEN 3 THEN make_date(y, 11, 14) ELSE make_date(y + 1, 3, 31) END AS deadline
  FROM generate_series(2024, 2027) AS y, generate_series(1, 4) AS q
), e AS (SELECT max(k) AS expected_k FROM dl, t WHERE dl.deadline <= t.d)
SELECT s.stk_code, max(m.fiscal_year * 4 + m.quarter) AS latest_k, (SELECT expected_k FROM e) AS expected_k
FROM unnest(ARRAY['2317','1101','2603']) AS s(stk_code)
LEFT JOIN pop.mops_quarterly_financials m ON m.stk_code = s.stk_code AND m.eps IS NOT NULL
GROUP BY s.stk_code
HAVING max(m.fiscal_year * 4 + m.quarter) IS DISTINCT FROM (SELECT expected_k FROM e)
```

### C3 point-in-time — 季報與月營收的公告日不晚於 as_of；季報公告日晚於季末
```sql
SELECT 'mops' AS t, stk_code, as_of, data_date, available_date FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2317','1101','2603') AND fiscal_year IS NOT NULL
  AND (available_date > as_of OR available_date <= data_date)
UNION ALL
SELECT 'revenue', stk_code, as_of, data_date, available_date FROM pop.monthly_revenue_twse
WHERE stk_code IN ('2317','1101','2603') AND latest_month_value IS NOT NULL AND available_date > as_of
```

### C4 completeness — 營收月 2025-10 ～ 最新應有的月份，每檔每月都有值
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
e AS (
  SELECT s.stk_code, to_char(g, 'YYYY/MM') AS label
  FROM unnest(ARRAY['2317','1101','2603']) AS s(stk_code), t
  CROSS JOIN generate_series(DATE '2025-10-01', (date_trunc('month', t.d - 9) - INTERVAL '1 month')::date, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.label AS missing_month
FROM e LEFT JOIN pop.monthly_revenue_twse r
  ON r.stk_code = e.stk_code AND r.latest_month_label = e.label AND r.latest_month_value IS NOT NULL
WHERE r.stk_code IS NULL
```

### C5 cross-source — 季營收（MOPS t163sb06，百萬元）= 該季三個月月營收合計（TWSE OpenAPI／MOPS t21sc03，元）誤差 2%（2025Q4 起）
兩邊是不同的申報（季報營益分析 vs 月營收申報）、不同 adapter（`app/mops_quarterly_financials.py` vs `app/sources.py`），不是互推。門檻 2%：月營收是申報當時的數字，季報可能含少量調整；Q002 C5 同一規則 0 違規。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year::int AS y, quarter::int AS qtr, revenue_millions
  FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('2317','1101','2603') AND fiscal_year * 4 + quarter >= 2025 * 4 + 4 AND revenue_millions IS NOT NULL
), m AS (
  SELECT DISTINCT stk_code, to_date(latest_month_label, 'YYYY/MM') AS month, latest_month_value
  FROM pop.monthly_revenue_twse WHERE stk_code IN ('2317','1101','2603') AND latest_month_value IS NOT NULL
), j AS (
  SELECT q.stk_code, q.y, q.qtr, q.revenue_millions,
         round(sum(m.latest_month_value) / 1e6, 2) AS monthly_sum_millions, count(*) AS n_months
  FROM q JOIN m ON m.stk_code = q.stk_code AND extract(year FROM m.month) = q.y
               AND ceil(extract(month FROM m.month) / 3.0) = q.qtr
  GROUP BY 1, 2, 3, 4
)
SELECT * FROM j
WHERE n_months = 3 AND abs(revenue_millions - monthly_sum_millions) > 0.02 * monthly_sum_millions
```
可比對列數（預期 3 檔 × 4 季 = 12，必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year::int AS y, quarter::int AS qtr
  FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('2317','1101','2603') AND fiscal_year * 4 + quarter >= 2025 * 4 + 4 AND revenue_millions IS NOT NULL
), m AS (
  SELECT DISTINCT stk_code, to_date(latest_month_label, 'YYYY/MM') AS month
  FROM pop.monthly_revenue_twse WHERE stk_code IN ('2317','1101','2603') AND latest_month_value IS NOT NULL
)
SELECT count(*) FROM (
  SELECT q.stk_code, q.y, q.qtr FROM q JOIN m ON m.stk_code = q.stk_code
    AND extract(year FROM m.month) = q.y AND ceil(extract(month FROM m.month) / 3.0) = q.qtr
  GROUP BY 1, 2, 3 HAVING count(*) = 3
) c
```

## 已知限制
- C1、C2 跟「今天」比，所以每次執行的期望值不同：12-10 之後 C1 期待營收月 2026/11，要先補爬那一列才會 PASS（補爬前 FAIL 是「還沒爬」，§4 補爬前後的差異）。
- C2 的 Q2 期限用 8/31（seed 對所有公司都在金融業期限取樣），比一般公司的法定期限 8/14 晚：8/15–8/31 之間執行時，C2 不會期待 Q2。
- 出題時（2026-12-05，資料庫清空重建中）三檔都還沒有季報與月營收，試跑只確認 SQL 可執行，C1、C2、C4 必定 FAIL（還沒爬）；規則已在清空前的 Q002（C5）、§7.1 範例（freshness）對全表驗過。
- 2603 的 EPS 年增可能是負的大數字（航運循環），決策只看方向，不看幅度。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C2、C4 FAIL、C5 可比對 0（INCONCLUSIVE），C3 0 違規 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q064.md) | 第一次執行；三檔都列入成長觀察；C5 可比對 12／12；抽查 1101 兩季、2603 2025Q3 相符，2603 2026Q3 INCONCLUSIVE |
| 2026-12-21 | PASS 5／5 | [r140](../runs/2026-12-21_Q064_r140.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 47 列；budget `financial_month_twse_list` 39→42 |
