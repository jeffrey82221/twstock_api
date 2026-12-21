---
id: Q081
title: 中華電信（2412）2026Q3 EPS 年增超過 20% 嗎？季報營收與 EPS、yfinance 單季淨利對得上公司公布值，產品別月營收三個月加總和季報營收一致、時點正確嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2412"]
window: {since: 2025-07-01, until: 2026-11-14}
pop_tables: [mops_quarterly_financials, financial_quarterly_yfinance, raw_quarterly_financials_yfinance, product_revenue]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2412"]}
    order_by: ["quarter_end"]
    since: 2025-09-30        # 2025Q3 ～ 2026Q3（2025 年各季 Q076 已補）
    until: 2026-09-30
    budget: 5                # MOPS t163sb06
  - seed: financial_quarter_yfinance_list
    filters: {stk_code: ["2412"]}
    budget: 2                # 期限 2026-08-31、2026-11-14
  - seed: product_revenue_filer_scope_list
    filters: {ym: ["11407", "11408", "11409", "11507", "11508", "11509"], market: ["sii"]}
    budget: 6                # 申報清單，期限都已過（I038）；Q067、Q072 已補
  - seed: product_revenue_filer_list
    filters: {stk_code: ["2412"], ym: ["11407", "11408", "11409", "11507", "11508", "11509"]}
    order_by: ["report_month"]
    budget: 6                # MOPS t05st08；Q072 已補（MOPS 合計 ≤ 18）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05。2412 2026Q3 單季 EPS 比 2025Q3 成長 > 20% → 列入獲利成長名單；否則不動作。

邊界案例：
- 2026Q3 含子公司資產活化的一次性收益（產品別「其他」8、9 月 26.2、35.7 億，Q072），管理層說這種規模近期不會再有：EPS 年增 29% 主要來自一次性項目，**觸發是真的、但不可持續**，屬決策面的判斷，不是資料錯誤。
- 公司公布到 0.1 億元（營收、淨利）與 0.01 元（EPS）。
- yfinance 的 `Net Income` 是歸屬母公司（Q071 已確認口徑）。

## 決策 SQL
```sql
WITH q AS (
  SELECT DISTINCT fiscal_year, quarter, eps FROM pop.mops_quarterly_financials
  WHERE stk_code = '2412' AND quarter = 3 AND fiscal_year IN (2025, 2026) AND available_date <= DATE '2026-12-05'
)
SELECT a.eps AS eps_2025q3, b.eps AS eps_2026q3, round(100.0 * (b.eps / a.eps - 1), 1) AS yoy_pct,
       CASE WHEN b.eps > 1.2 * a.eps THEN '列入獲利成長名單' ELSE '不動作' END AS signal
FROM q b JOIN q a ON a.fiscal_year = 2025 WHERE b.fiscal_year = 2026
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — MOPS 季報的單季營收與 EPS = 公司公布值（2025Q3、2026Q3；營收誤差 0.05 億、EPS 誤差 0.005 元）
golden（2026-12-05 取得）：2026Q3 營收 675.9 億、EPS 1.57 元（股感 stockfeel.com.tw/?p=278904 整理中華電 2026Q3 法說會自結數字）；2025Q3 營收 579.2 億、EPS 1.22 元（中時 wantrich.chinatimes.com/news/20251110900537-420101 轉載公司公告）。管線走 MOPS t163sb06（`app/mops_quarterly_financials.py`），golden 走公司公告（README §7.1 accuracy 第 2 類）。2026Q3 是自結數字，正式財報若調整，C1 會 FAIL，要先查證再判斷。
```sql
WITH golden(fiscal_year, quarter, revenue_e8, eps) AS (VALUES (2025, 3, 579.2, 1.22), (2026, 3, 675.9, 1.57))
SELECT g.fiscal_year, g.quarter, m.revenue_millions, g.revenue_e8, m.eps, g.eps AS reported_eps
FROM golden g
LEFT JOIN (SELECT DISTINCT fiscal_year, quarter, revenue_millions, eps FROM pop.mops_quarterly_financials WHERE stk_code = '2412') m
  ON m.fiscal_year = g.fiscal_year AND m.quarter = g.quarter
WHERE m.revenue_millions IS NULL OR abs(m.revenue_millions / 100 - g.revenue_e8) > 0.05
   OR m.eps IS NULL OR abs(m.eps - g.eps) > 0.005
```
可比對列數（預期 2）：
```sql
SELECT count(DISTINCT (fiscal_year, quarter)) FROM pop.mops_quarterly_financials
WHERE stk_code = '2412' AND (fiscal_year, quarter) IN ((2025, 3), (2026, 3)) AND revenue_millions IS NOT NULL AND eps IS NOT NULL
```

### C2 accuracy — yfinance 2026Q3 單季淨利 = 公司公布的歸屬母公司淨利 122.2 億（誤差 0.05 億），最新一季是 2026-09-30
golden 同 C1（股感，2026Q3 歸屬母公司淨利 122.2 億、年增 29.5%）。另一條上游（Yahoo）、另一個 adapter（`app/yfinance_source.py`），Q071 的做法用在第四家公司。季別讀 raw 的 `financials->'net_income'->>'latest_quarter_date'`（Q071 C1 同）：pop 的 `latest_quarter_date` 是 **EPS** 的季別，I039 之後全是 NULL。第 74 輪第一次執行時本句原本讀 pop 欄位而 FAIL（淨利 122.215 億本身對上），改成讀淨利的季別（README §7.3：斷言寫錯）。
```sql
SELECT f.stk_code, f.latest_quarter_net_income, 12220000000 AS reported, r.financials->'net_income'->>'latest_quarter_date' AS ni_quarter
FROM (VALUES ('2412')) s(stk_code)
LEFT JOIN pop.financial_quarterly_yfinance f ON f.stk_code = s.stk_code AND f.as_of = DATE '2026-11-14'
LEFT JOIN pop.raw_quarterly_financials_yfinance r ON r.stk_code = s.stk_code AND r.as_of = DATE '2026-11-14'
WHERE f.latest_quarter_net_income IS NULL OR abs(f.latest_quarter_net_income - 12220000000) > 5000000
   OR r.financials->'net_income'->>'latest_quarter_date' IS DISTINCT FROM '2026-09-30'
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.financial_quarterly_yfinance
WHERE stk_code = '2412' AND as_of = DATE '2026-11-14' AND latest_quarter_net_income IS NOT NULL
```

### C3 cross-source — 產品別月營收（t05st08）三個月加總 = 季報單季營收（t163sb06），誤差 0.5%（2025Q3、2026Q3）
兩個 MOPS 頁面、兩個 adapter。月申報是自結、季報是核閱後，門檻 0.5% 容納季報的期後調整；出題時 2025Q3 579.24 億 vs 579.24 億、2026Q3 675.93 億 vs 公司公布 675.9 億。
```sql
WITH p AS (
  SELECT extract(year FROM report_month)::int AS fy, sum(amount) / 1e6 AS prod_millions, count(DISTINCT report_month) AS n
  FROM pop.product_revenue
  WHERE stk_code = '2412' AND (report_month BETWEEN DATE '2025-07-01' AND DATE '2025-09-01' OR report_month BETWEEN DATE '2026-07-01' AND DATE '2026-09-01')
  GROUP BY 1
), m AS (SELECT DISTINCT fiscal_year, revenue_millions FROM pop.mops_quarterly_financials WHERE stk_code = '2412' AND quarter = 3)
SELECT p.fy, round(p.prod_millions, 2) AS product_sum, m.revenue_millions
FROM p JOIN m ON m.fiscal_year = p.fy
WHERE p.n = 3 AND abs(p.prod_millions - m.revenue_millions) > 0.005 * m.revenue_millions
```
可比對列數（預期 2）：
```sql
SELECT count(*) FROM (VALUES (2025), (2026)) y(fy)
WHERE (SELECT count(DISTINCT report_month) FROM pop.product_revenue
       WHERE stk_code = '2412' AND report_month BETWEEN make_date(y.fy, 7, 1) AND make_date(y.fy, 9, 1)) = 3
  AND EXISTS (SELECT 1 FROM pop.mops_quarterly_financials WHERE stk_code = '2412' AND fiscal_year = y.fy AND quarter = 3)
```

### C4 point-in-time — 季報的可用日 = Q3 公告期限 11/14、不晚於 as_of；yfinance 列的最新一季在 as_of 時已過期限（2412 窗口內）
```sql
SELECT 'mops' AS src, fiscal_year::text || 'Q' || quarter AS q, as_of, available_date FROM pop.mops_quarterly_financials
WHERE stk_code = '2412' AND quarter = 3 AND fiscal_year IN (2025, 2026)
  AND (available_date IS DISTINCT FROM make_date(fiscal_year::int, 11, 14) OR available_date > as_of)
UNION ALL
SELECT 'yfinance', financials->'net_income'->>'latest_quarter_date', as_of, NULL FROM pop.raw_quarterly_financials_yfinance
WHERE stk_code = '2412' AND financials->'net_income'->>'latest_quarter_date' IS NOT NULL
  AND (financials->'net_income'->>'latest_quarter_date')::date
      + CASE extract(month FROM (financials->'net_income'->>'latest_quarter_date')::date) WHEN 6 THEN 62 WHEN 12 THEN 90 ELSE 45 END > as_of
```

### C5 completeness — 2025Q3 ～ 2026Q3 五季，季報每季都有營收與 EPS（期待集合 LEFT JOIN）
少一季時決策的年增比不了，C1 也只會落在剩下的季。
```sql
SELECT q.fy, q.qn, m.revenue_millions, m.eps
FROM (VALUES (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)) AS q(fy, qn)
LEFT JOIN (SELECT DISTINCT fiscal_year, quarter, revenue_millions, eps FROM pop.mops_quarterly_financials WHERE stk_code = '2412') m
  ON m.fiscal_year = q.fy AND m.quarter = q.qn
WHERE m.revenue_millions IS NULL OR m.eps IS NULL
```

## 已知限制
- 只有一家公司：本題是「同一家公司、同一季、三條管線互相印證」，不是橫斷面。
- 2026Q3 golden 是法說會自結數字（股感整理），只找到一家來源；2025Q3 有公司公告轉載。
- yfinance EPS 全部 NULL（I039），C2 只驗淨利。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：試跑抓到 C4 `make_date(numeric, …)` 錯（改成 `fiscal_year::int`）與 `WARN §5.2`（補 C5）；2025Q3 部分已可比：C1 1／1、C3 1／1 對上；2026Q3 還沒爬，C1、C5 FAIL、C2 INCONCLUSIVE |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q081.md) | 第一次執行；C2 第一次 FAIL（誤讀 pop `latest_quarter_date`，它是 EPS 季別，I039 後 NULL），C2、C4 改讀淨利季別後 PASS；三條管線一致；EPS +28.7% 列入（一次性收益） |
| 2026-12-21 | PASS 5／5 | [r143](../runs/2026-12-21_Q081_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 14 列 |
