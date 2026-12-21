---
id: Q072
title: 中華電信（2412）企業客戶事業群 2026Q3 營收年增超過 10% 嗎？產品別月營收三個月加總對得上公司公布的事業群季營收、每月都有申報、時點正確嗎？
strategy: industry           # §5.1 產業
status: passing
stocks: ["2412"]
window: {since: 2025-07-01, until: 2026-09-30}
pop_tables: [product_revenue, raw_product_revenue]
crawl:
  - seed: product_revenue_filer_scope_list
    filters: {ym: ["11407", "11408", "11409", "11504", "11505", "11506", "11507", "11508", "11509"], market: ["sii"]}
    budget: 9                # 申報清單，期限都已過（I038）；11508、11509 Q067 已補
  - seed: product_revenue_filer_list
    filters: {stk_code: ["2412"], ym: ["11407", "11408", "11409", "11504", "11505", "11506", "11507", "11508", "11509"]}
    order_by: ["report_month"]
    budget: 9                # MOPS t05st08；9 個月（MOPS 合計 ≤ 18）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（只用 `available_date ≤ T` 的月份，§13.3 第 1 條）。中華電信「企業客戶」產品別營收 2026Q3（7–9 月合計）比 2025Q3 成長 > 10% → 列入 ICT 成長觀察；否則不動作。

邊界案例：
- 2412 的產品別就是事業群（個人家庭、企業客戶、國際電信、其他），月申報的分類和法說會的事業群一致，才能拿事業群季營收當 golden。
- 2026-06 國際電信 23.19 億（其他月份 7–9 億）：海纜系統一次性認列；2026-08、09「其他」26.2、35.7 億（子公司資產活化的一次性收益，法說會說明）。
- 季營收是三個月加總，公司公布到 0.1 億。

## 決策 SQL
```sql
WITH t AS (SELECT DATE '2026-12-05' AS d),
q AS (
  SELECT name, sum(amount) FILTER (WHERE report_month BETWEEN DATE '2026-07-01' AND DATE '2026-09-01') AS q3_2026,
               sum(amount) FILTER (WHERE report_month BETWEEN DATE '2025-07-01' AND DATE '2025-09-01') AS q3_2025
  FROM pop.product_revenue p, t
  WHERE p.stk_code = '2412' AND p.available_date <= t.d
  GROUP BY name
)
SELECT name, round(q3_2025 / 1e8, 2) AS q3_2025_億, round(q3_2026 / 1e8, 2) AS q3_2026_億,
       round(100.0 * (q3_2026 / q3_2025 - 1), 1) AS yoy_pct,
       CASE WHEN name = '企業客戶' AND q3_2026 > 1.1 * q3_2025 THEN '列入 ICT 成長觀察'
            WHEN name = '企業客戶' THEN '不動作' END AS signal
FROM q ORDER BY name
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 產品別三個月加總 = 公司公布的事業群季營收（誤差 0.05 億元，公布值捨入到 0.1 億）
golden（2026-12-05 取得）：2025Q3 個人家庭 351.8、企業客戶 189.1、國際電信 23.3 億（中華電信 2025Q3 法說會，轉載於本題出題時的搜尋結果，與 2026Q3 新聞的「去年同期」一致）；2026Q2 個人家庭 357.3 億（中央社 cna.com.tw/news/afe/202608050278.aspx）；2026Q3 國際電信 24.8 億（中華電信英文新聞稿 telecomtv.com「Chunghwa Telecom reports un-audited consolidated operating results for the third quarter of 2026」）。管線走 MOPS t05st08 月申報，golden 走公司季報（README §7.1 accuracy 第 2 類）。抓得到 adapter 漏項（I022）、欄位錯置、月份錯位、單位換算；抓不到公司月申報與季報同時錯。
```sql
WITH golden(name, q_start, q_end, amount_億) AS (VALUES
  ('個人家庭', DATE '2025-07-01', DATE '2025-09-01', 351.8),
  ('企業客戶', DATE '2025-07-01', DATE '2025-09-01', 189.1),
  ('國際電信', DATE '2025-07-01', DATE '2025-09-01', 23.3),
  ('個人家庭', DATE '2026-04-01', DATE '2026-06-01', 357.3),
  ('國際電信', DATE '2026-07-01', DATE '2026-09-01', 24.8)
), db AS (
  SELECT g.name, g.q_start, count(DISTINCT p.report_month) AS n_months, sum(p.amount) / 1e8 AS db_億
  FROM golden g LEFT JOIN pop.product_revenue p
    ON p.stk_code = '2412' AND p.name = g.name AND p.report_month BETWEEN g.q_start AND g.q_end
  GROUP BY g.name, g.q_start
)
SELECT g.name, g.q_start, db.n_months, round(db.db_億, 2) AS db_億, g.amount_億
FROM golden g JOIN db ON db.name = g.name AND db.q_start = g.q_start
WHERE db.n_months IS DISTINCT FROM 3 OR abs(db.db_億 - g.amount_億) > 0.05
```
可比對列數（三個月都在的 golden 列，預期 5）：
```sql
WITH golden(name, q_start, q_end) AS (VALUES
  ('個人家庭', DATE '2025-07-01', DATE '2025-09-01'), ('企業客戶', DATE '2025-07-01', DATE '2025-09-01'),
  ('國際電信', DATE '2025-07-01', DATE '2025-09-01'), ('個人家庭', DATE '2026-04-01', DATE '2026-06-01'),
  ('國際電信', DATE '2026-07-01', DATE '2026-09-01')
)
SELECT count(*) FROM golden g
WHERE (SELECT count(DISTINCT report_month) FROM pop.product_revenue p
       WHERE p.stk_code = '2412' AND p.name = g.name AND p.report_month BETWEEN g.q_start AND g.q_end) = 3
```

### C2 completeness — 窗口內 9 個月，2412 每月都有申報，且四個事業群都在
2412 每月都申報產品別營收（MOPS 申報清單 11407–11510 都有它）；少一個月或少一個事業群，C1 的季加總就會偏低。
```sql
WITH m(report_month) AS (
  SELECT d::date FROM generate_series(DATE '2025-07-01', DATE '2025-09-01', INTERVAL '1 month') d
  UNION ALL SELECT d::date FROM generate_series(DATE '2026-04-01', DATE '2026-09-01', INTERVAL '1 month') d
), n(name) AS (VALUES ('個人家庭'), ('企業客戶'), ('國際電信'), ('其他'))
SELECT m.report_month, n.name FROM m CROSS JOIN n
WHERE NOT EXISTS (SELECT 1 FROM pop.product_revenue p WHERE p.stk_code = '2412' AND p.report_month = m.report_month AND p.name = n.name)
```

### C3 point-in-time — 每列的可用日 = 申報期限（營收月的次月 10 日），且晚於營收月月底（2412 窗口內）
決策用 `available_date ≤ T` 篩（I032）；可用日放錯（例如用營收月 1 號）會讓還沒公告的月份提早被用到。
```sql
SELECT stk_code, report_month, available_date FROM pop.product_revenue
WHERE stk_code = '2412' AND report_month BETWEEN DATE '2025-07-01' AND DATE '2026-09-01'
  AND (available_date IS DISTINCT FROM (report_month + INTERVAL '1 month' + INTERVAL '9 days')::date
       OR available_date <= (report_month + INTERVAL '1 month' - INTERVAL '1 day')::date)
```

## 已知限制
- golden 只有 5 個（事業群季營收的公開報導不完整：2026Q3 個人家庭、企業客戶的金額沒有在新聞出現）。
- 只適用產品別 = 事業群的公司；多數公司的產品別分類和季報不同，不能照搬。
- 一次性收益（2026-08、09 的「其他」）不影響 C1：golden 不含「其他」。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1 可比對 0（INCONCLUSIVE）、C2 FAIL（還沒爬），C3 0 違規 |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q072.md) | 第一次執行；C1 5／5；企業客戶年增 8.2% → 不動作；國際電信 +6.6% 與公司公布一致 |
| 2026-12-21 | PASS 3／3 | [r143](../runs/2026-12-21_Q072_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 6 列 |
