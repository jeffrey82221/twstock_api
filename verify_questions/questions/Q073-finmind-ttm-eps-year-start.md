---
id: Q073
title: 2330、2317、2882 年初（1 月 1 日）的 EPS TTM 比前一年初成長超過 20% 嗎？FinMind 年初快照的最新一季是當時應有的那一季、數字對得上公司公布值、4 季都在年初前已公告嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2330", "2317", "2882"]
window: {since: 2025-01-01, until: 2026-01-01}
pop_tables: [raw_yearly_financials, raw_quarterly_financials_yfinance, raw_yearly_financials_yfinance]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_year_list
    filters: {stk_code: ["2330", "2317", "2882"]}
    order_by: ["year_start_date"]
    since: 2025-01-01
    budget: 6                # 2025-01-01、2026-01-01 × 3 檔（FinMind 6 次 ≤ 20）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點是每年 1 月 1 日（年度再平衡），用 `raw_yearly_financials` 的年初快照：2026-01-01 的 EPS TTM 比 2025-01-01 成長 > 20% → 列入年度成長名單；衰退 → 移出；其餘不動作。

邊界案例：
- 2882（國泰金）是金控：Q1／Q3 公告期限是 5/30、11/29（I019），1 月 1 日時 Q3 都已過期限，最新一季仍是 Q3。
- 1 月 1 日時 Q4 一定還沒公告（期限隔年 3/31），所以 TTM 是「前年 Q4 ＋ 去年 Q1–Q3」。
- 2330 公布的前三季累計 EPS 46.75 與單季加總 13.94＋15.36＋17.44 = 46.74 差 0.01（累計數字重算，I001）。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code, as_of, (financials->'eps'->>'ttm')::numeric AS eps_ttm
  FROM pop.raw_yearly_financials
  WHERE stk_code IN ('2330','2317','2882') AND as_of IN (DATE '2025-01-01', DATE '2026-01-01')
)
SELECT b.stk_code, a.eps_ttm AS ttm_2025_01_01, b.eps_ttm AS ttm_2026_01_01,
       round(100.0 * (b.eps_ttm / a.eps_ttm - 1), 1) AS growth_pct,
       CASE WHEN b.eps_ttm > 1.2 * a.eps_ttm THEN '列入年度成長名單' WHEN b.eps_ttm < a.eps_ttm THEN '移出' ELSE '不動作' END AS signal
FROM f b LEFT JOIN f a ON a.stk_code = b.stk_code AND a.as_of = DATE '2025-01-01'
WHERE b.as_of = DATE '2026-01-01'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 freshness — 年初快照的最新一季 = 前一年 Q3（1 月 1 日時最近已過期限的那一季；三檔兩年）
`financial_year_list` 每年一列、as_of = 1 月 1 日。期限：Q3 11/14（金控 11/29），兩者都早於 1 月 1 日；Q4 期限隔年 3/31 還沒到。最新一季比 Q3 舊 = FinMind 那時還沒收錄（資料不夠新）；比 Q3 新 = 前視（C3 會一起抓）。
```sql
SELECT s.stk_code, y.as_of, r.financials->'eps'->>'latest_quarter_date' AS latest_q,
       make_date(extract(year FROM y.as_of)::int - 1, 9, 30)::text AS expected_q
FROM unnest(ARRAY['2330','2317','2882']) AS s(stk_code)
CROSS JOIN (VALUES (DATE '2025-01-01'), (DATE '2026-01-01')) AS y(as_of)
LEFT JOIN pop.raw_yearly_financials r ON r.stk_code = s.stk_code AND r.as_of = y.as_of
WHERE r.financials->'eps'->>'latest_quarter_date' IS DISTINCT FROM make_date(extract(year FROM y.as_of)::int - 1, 9, 30)::text
```

### C2 accuracy — 2026-01-01 快照的 EPS 對得上公司公布值（誤差 0.02 元，含累計重算的捨入）
golden（2026-12-05 取得）：2330 2025Q3 單季 17.44（台積電新聞稿 pr.tsmc.com/chinese/news/3264）、2330 TTM = 2024Q4 14.45（pr.tsmc.com/chinese/news/3201）＋2025 前三季累計 46.75（工商時報 ctee.com.tw/news/20251016701267-430201）= 61.20；2317 2025Q3 單季 4.15（2026Q3 法說會新聞的「去年同期 4.15 元」，優分析 uanalyze.com.tw/articles/3008659196）。管線走 FinMind TaiwanStockFinancialStatements，golden 走公司公告（README §7.1 accuracy 第 2 類）。
```sql
WITH golden(stk_code, field, value) AS (VALUES
  ('2330', 'ttm', 61.20), ('2330', 'latest_quarter_value', 17.44), ('2317', 'latest_quarter_value', 4.15)
)
SELECT g.stk_code, g.field, (r.financials->'eps'->>g.field)::numeric AS db_value, g.value AS reported
FROM golden g LEFT JOIN pop.raw_yearly_financials r ON r.stk_code = g.stk_code AND r.as_of = DATE '2026-01-01'
WHERE r.stk_code IS NULL OR (r.financials->'eps'->>g.field) IS NULL
   OR abs((r.financials->'eps'->>g.field)::numeric - g.value) > 0.02
```
可比對列數（預期 3）：
```sql
WITH golden(stk_code, field) AS (VALUES ('2330', 'ttm'), ('2330', 'latest_quarter_value'), ('2317', 'latest_quarter_value'))
SELECT count(*) FROM golden g JOIN pop.raw_yearly_financials r ON r.stk_code = g.stk_code AND r.as_of = DATE '2026-01-01'
WHERE r.financials->'eps'->>g.field IS NOT NULL
```

### C3 point-in-time — TTM 的 4 季每一季的公告期限都不晚於 as_of（三檔兩年）
期限：Q1 5/15、Q2 8/14（金控 8/31）、Q3 11/14（金控 11/29）、Q4 隔年 3/31。取寬：Q1 用 5/30、Q2 用 8/31、Q3 用 11/29，對一般公司和金控都成立。
```sql
SELECT r.stk_code, r.as_of, q.qd
FROM pop.raw_yearly_financials r
CROSS JOIN LATERAL jsonb_array_elements_text(r.financials->'eps'->'ttm_quarters') AS q(qd)
WHERE r.stk_code IN ('2330','2317','2882') AND r.as_of IN (DATE '2025-01-01', DATE '2026-01-01')
  AND CASE extract(month FROM q.qd::date)
        WHEN 3 THEN make_date(extract(year FROM q.qd::date)::int, 5, 30)
        WHEN 6 THEN make_date(extract(year FROM q.qd::date)::int, 8, 31)
        WHEN 9 THEN make_date(extract(year FROM q.qd::date)::int, 11, 29)
        ELSE make_date(extract(year FROM q.qd::date)::int + 1, 3, 31)
      END > r.as_of
```

### C4 completeness — 三檔兩年都是 found、EPS TTM 有值、TTM 正好 4 季
```sql
SELECT s.stk_code, y.as_of, r.financials->>'found' AS found, r.financials->'eps'->>'ttm' AS eps_ttm,
       jsonb_array_length(r.financials->'eps'->'ttm_quarters') AS n_quarters
FROM unnest(ARRAY['2330','2317','2882']) AS s(stk_code)
CROSS JOIN (VALUES (DATE '2025-01-01'), (DATE '2026-01-01')) AS y(as_of)
LEFT JOIN pop.raw_yearly_financials r ON r.stk_code = s.stk_code AND r.as_of = y.as_of
WHERE r.stk_code IS NULL OR r.financials->>'found' IS DISTINCT FROM 'true'
   OR r.financials->'eps'->>'ttm' IS NULL OR jsonb_array_length(r.financials->'eps'->'ttm_quarters') <> 4
```

### C5 precision — EPS TTM 最多 2 位小數（FinMind 與 yfinance 兩條路徑，全表；[I040](../issues/I040-ttm-float-sum-noise.md) 復發防線：修前 4 季 float 直接加總，`13.709999999999999`）
```sql
SELECT 'raw_yearly_financials' AS t, stk_code, as_of, financials->'eps'->>'ttm' AS ttm FROM pop.raw_yearly_financials
WHERE (financials->'eps'->>'ttm')::numeric <> round((financials->'eps'->>'ttm')::numeric, 2)
UNION ALL
SELECT 'raw_quarterly_financials_yfinance', stk_code, as_of, financials->'eps'->>'ttm' FROM pop.raw_quarterly_financials_yfinance
WHERE (financials->'eps'->>'ttm')::numeric <> round((financials->'eps'->>'ttm')::numeric, 2)
UNION ALL
SELECT 'raw_yearly_financials_yfinance', stk_code, as_of, financials->'eps'->>'ttm' FROM pop.raw_yearly_financials_yfinance
WHERE (financials->'eps'->>'ttm')::numeric <> round((financials->'eps'->>'ttm')::numeric, 2)
```

## 已知限制
- golden 只有 2026-01-01 的 3 個值；2025-01-01 的快照只驗 freshness、PIT 與完整性。
- 年初快照不含 Q4：年度再平衡若想用全年 EPS，要等 3/31 之後的快照（本表沒有，需要季表）。
- EPS TTM 2026-12-05 起捨入到 2 位小數（I040 修後，C5 守住）；比率類推導欄位（營業利益率等）沒有捨入，比對仍要容差。
- FinMind 免費層每小時 300 次（cron 已用約 240），本題 6 次。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q073.md) | 第一次執行；C2 3／3 誤差 0；2330 +52.9% 列入、2317 +19.2% 不動作、2882 −13.8% 移出；發現 I040（TTM 浮點雜訊） |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q073_r87.md) | 第 87 輪修復同步：I040 修後重跑並關單；新增 C5（EPS TTM 最多 2 位，三張表全表：FinMind 6、yfinance 季表 5 個有值，0 違規）；決策同前 |
| 2026-12-21 | PASS 5／5 | [r143](../runs/2026-12-21_Q073_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 2 列 |
