---
id: Q053
title: 2330、2317、1402 的 9 月營收月增率是否超過 10%？FinMind 月營收拿得到、格式有效、和 TWSE 完全相同，兩邊的月變動都合理嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2330", "2317", "1402"]
window: {since: 2026-04-01, until: 2026-09-30}
pop_tables: [monthly_revenue, monthly_revenue_twse]
crawl:                       # 出題時（2026-11-29）FinMind 3 檔 18 列、TWSE 同期都已爬（Q013、Q043）；FinMind 額度留給別題；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: financial_month_list
    filters: {stk_code: ["2330", "2317", "1402"]}
    order_by: ["month_start_date"]
    since: 2026-04-01
    until: 2026-10-01
    budget: 21               # FinMind
  - seed: financial_month_twse_list
    filters: {stk_code: ["2330", "2317", "1402"]}
    order_by: ["as_of_date"]
    since: 2026-05-10
    until: 2026-10-10
    budget: 18               # MOPS
issues: []
last_run: 2026-11-30
---

## 決策情境
2026/09 營收比 2026/08 增加 10% 以上 → 「旺季拉貨」，列入觀察；減少 10% 以上 → 「淡季」，檢查是否為一次性；其餘不判斷。用 FinMind 的值決策，C5 FAIL 時結論不可信。

邊界案例：1402 遠東新是傳產；2317 9 月營收單月破兆（[Q043](Q043-finmind-revenue-accuracy.md) golden）。

## 決策 SQL
```sql
WITH r AS (
  SELECT DISTINCT stk_code, latest_month_label AS lab, latest_month_value AS v FROM pop.monthly_revenue
  WHERE stk_code IN ('2330','2317','1402') AND latest_month_label IN ('2026/08', '2026/09')
)
SELECT c.stk_code, p.v AS aug, c.v AS sep, round(100 * (c.v / p.v - 1), 1) AS mom_pct,
       CASE WHEN c.v >= 1.1 * p.v THEN '旺季拉貨' WHEN c.v <= 0.9 * p.v THEN '淡季' ELSE '不判斷' END AS signal
FROM r c JOIN r p ON p.stk_code = c.stk_code AND p.lab = '2026/08'
WHERE c.lab = '2026/09' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — FinMind 月營收的 raw 都是 found=true，沒有 source_errors（全表）
```sql
SELECT stk_code, as_of, revenue->>'found' AS found, revenue ? 'source_errors' AS has_errors
FROM pop.raw_monthly_revenue
WHERE revenue IS NULL OR revenue->>'found' <> 'true' OR revenue ? 'source_errors'
```

### C2 validity — FinMind 月營收的營收月格式是 YYYY/MM、金額為正、代號一致（全表）
```sql
SELECT stk_code, as_of, stock_id, latest_month_label, latest_month_value
FROM pop.monthly_revenue
WHERE latest_month_label !~ '^[0-9]{4}/(0[1-9]|1[0-2])$' OR latest_month_value <= 0 OR stock_id <> stk_code
```

### C3 reasonableness — FinMind 相鄰兩個月的營收比值在 1/3–3 倍之間（全表；與 C4 範圍不同）
門檻理由：TWSE 全表 526 組相鄰月份最大 2.65 倍（C4）；單位錯（千元 vs 元）會差 1,000 倍，漏抓一部分子公司會掉一截。出題時 FinMind 15 組最大 1.26 倍。
```sql
WITH r AS (SELECT DISTINCT stk_code, latest_month_label AS lab, latest_month_value AS v FROM pop.monthly_revenue WHERE latest_month_value > 0)
SELECT c.stk_code, c.lab, p.v AS prev_v, c.v, round(c.v / p.v, 2) AS ratio
FROM r c JOIN r p ON p.stk_code = c.stk_code AND p.lab = to_char(to_date(c.lab, 'YYYY/MM') - INTERVAL '1 month', 'YYYY/MM')
WHERE c.v / p.v > 3 OR c.v / p.v < 1.0 / 3
```

### C4 reasonableness — TWSE／MOPS 相鄰兩個月的營收比值在 1/3–3 倍之間（全表；與 C3 範圍不同）
出題時全表 526 組、0 違規，最大 2.65 倍。
```sql
WITH r AS (SELECT DISTINCT stk_code, latest_month_label AS lab, latest_month_value AS v FROM pop.monthly_revenue_twse WHERE latest_month_value > 0)
SELECT c.stk_code, c.lab, p.v AS prev_v, c.v, round(c.v / p.v, 2) AS ratio
FROM r c JOIN r p ON p.stk_code = c.stk_code AND p.lab = to_char(to_date(c.lab, 'YYYY/MM') - INTERVAL '1 month', 'YYYY/MM')
WHERE c.v / p.v > 3 OR c.v / p.v < 1.0 / 3
```

### C5 cross-source — FinMind 與 TWSE／MOPS 同一營收月的金額完全相同（全表；[Q013](Q013-monthly-revenue-two-sources.md) C2 容許 0.5%，這裡要求相等）
兩個不同上游（FinMind TaiwanStockMonthRevenue vs TWSE OpenAPI＋MOPS t21sc03）。兩邊都是公司申報的元，出題時 16 組全部相等，所以不給容許值。
```sql
SELECT f.stk_code, f.latest_month_label, f.latest_month_value AS finmind, t.latest_month_value AS twse
FROM (SELECT DISTINCT stk_code, latest_month_label, latest_month_value FROM pop.monthly_revenue) f
JOIN (SELECT DISTINCT stk_code, latest_month_label, latest_month_value FROM pop.monthly_revenue_twse) t USING (stk_code, latest_month_label)
WHERE f.latest_month_value <> t.latest_month_value
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, latest_month_label FROM pop.monthly_revenue) f
JOIN (SELECT DISTINCT stk_code, latest_month_label FROM pop.monthly_revenue_twse) t USING (stk_code, latest_month_label)
```

### C6 completeness — 3 檔的 FinMind 都有 2026/08 與 2026/09（決策的兩個月）
第 44 輪補：`run_checks.py` 的 §5.2 檢查發現本題沒有完整性斷言。
```sql
SELECT s.stk_code, l.lab
FROM unnest(ARRAY['2330','2317','1402']) AS s(stk_code) CROSS JOIN (VALUES ('2026/08'), ('2026/09')) AS l(lab)
WHERE NOT EXISTS (SELECT 1 FROM pop.monthly_revenue m WHERE m.stk_code = s.stk_code AND m.latest_month_label = l.lab AND m.latest_month_value IS NOT NULL)
```

## 已知限制
- FinMind 只爬了 3 檔 18 列，C1–C3 的「全表」很小；擴大 FinMind 覆蓋要先查額度（§8.3 規則 6）。
- 月營收的 accuracy 由 [Q021](Q021-tsmc-monthly-revenue-accuracy.md)、[Q043](Q043-finmind-revenue-accuracy.md) 負責。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C5 0 違規（C6 第 44 輪補，0 違規），C5 可比對 16 組 |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q053.md) | 6／6 PASS；2317 旺季拉貨（月增 25.7%，與新聞相同） |
| 2026-12-21 | PASS 6／6 | [r147](../runs/2026-12-21_Q053_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 7 列 |
