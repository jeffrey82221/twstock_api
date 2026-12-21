---
id: Q044
title: 2330、2317、2454 第三季單季 EPS 是否年增？FinMind 財報的最新一季 EPS 和公司公布的一樣嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["2330", "2317", "2454"]
window: {since: 2024-01-01, until: 2026-01-01}
pop_tables: [raw_yearly_financials]
crawl:                       # 出題時（2026-11-29）決策與斷言要的 7 列都已爬（Q035）；FinMind 額度留給別題；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: financial_year_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["year_start_date"]
    since: 2024-01-01
    budget: 9               # FinMind；年初快照
issues: []
last_run: 2026-11-29
---

## 決策情境
FinMind 年度財報每年 1 月 1 日的「最新一季」是前一年 Q3。2025Q3 單季 EPS 比 2024Q3 年增 > 10% → 「獲利動能向上」；衰退 → 「獲利轉弱」，下修持股；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：2330 2024Q3 的 FinMind 值 12.55 與台積電新聞稿的 12.54 不同（新聞稿是稀釋 EPS，定義不同，README §7.1），所以不放進 golden，決策仍用 FinMind 值。

## 決策 SQL
```sql
WITH r AS (
  SELECT stk_code, as_of, (financials->'eps'->>'latest_quarter_value')::numeric AS q3_eps
  FROM pop.raw_yearly_financials
  WHERE stk_code IN ('2330','2317','2454') AND as_of IN (DATE '2025-01-01', DATE '2026-01-01')
)
SELECT c.stk_code, p.q3_eps AS q3_2024, c.q3_eps AS q3_2025, round(100 * (c.q3_eps / p.q3_eps - 1), 1) AS yoy_pct,
       CASE WHEN c.q3_eps > 1.1 * p.q3_eps THEN '動能向上' WHEN c.q3_eps < p.q3_eps THEN '轉弱' ELSE '不判斷' END AS signal
FROM r c JOIN r p ON p.stk_code = c.stk_code AND p.as_of = DATE '2025-01-01'
WHERE c.as_of = DATE '2026-01-01' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — FinMind 最新一季單季 EPS = 公司公布值（誤差 0.005：同為 2 位小數的基本 EPS）
管線的 `raw_yearly_financials` 來自 FinMind TaiwanStockFinancialStatements（`app/service.py`），golden 是公司法說會／新聞稿，不經過 FinMind 也不經過 MOPS。
```sql
WITH golden(stk_code, quarter_end, eps) AS (VALUES
  ('2330', DATE '2023-09-30',  8.14),   -- 出處：台積電 2023Q3 財報新聞稿 pr.tsmc.com/chinese/news/3076、自由時報 ec.ltn.com.tw/article/breakingnews/4463330，取得於 2026-11-29
  ('2330', DATE '2025-09-30', 17.44),   -- 出處：經濟日報 money.udn.com/money/amp/story/5607/9074245（Q034 C2），取得於 2026-11-27
  ('2317', DATE '2024-09-30',  3.55),   -- 出處：科技新報 finance.technews.tw/2024/11/14/hh-2024-q3/（鴻海 2024Q3 EPS 3.55 元），取得於 2026-11-29
  ('2317', DATE '2025-09-30',  4.15),   -- 出處：優分析 uanalyze.com.tw/articles/3072438535（鴻海法說 Q3 EPS 4.15 元），取得於 2026-11-29
  ('2454', DATE '2024-09-30', 15.94),   -- 出處：科技新報 finance.technews.tw/2024/10/30/mediateks-third-quarter-eps-reached-15-94-yuan-the-third-highest/，取得於 2026-11-29
  ('2454', DATE '2025-09-30', 15.84)    -- 出處：科技新報 2026Q3 法說會報導（去年同期 15.84 元，Q039 C2），取得於 2026-11-28
), r AS (
  SELECT stk_code, (financials->'eps'->>'latest_quarter_date')::date AS quarter_end,
         (financials->'eps'->>'latest_quarter_value')::numeric AS eps
  FROM pop.raw_yearly_financials WHERE stk_code IN ('2330','2317','2454')
)
SELECT g.stk_code, g.quarter_end, g.eps AS golden, r.eps AS db
FROM golden g LEFT JOIN r ON r.stk_code = g.stk_code AND r.quarter_end = g.quarter_end
WHERE r.eps IS NULL OR abs(r.eps - g.eps) > 0.005
```
可比對列數（預期 6）：
```sql
SELECT count(*) FROM (VALUES ('2330', DATE '2023-09-30'), ('2330', DATE '2025-09-30'), ('2317', DATE '2024-09-30'),
                             ('2317', DATE '2025-09-30'), ('2454', DATE '2024-09-30'), ('2454', DATE '2025-09-30')) g(stk_code, quarter_end)
JOIN pop.raw_yearly_financials r ON r.stk_code = g.stk_code
 AND (r.financials->'eps'->>'latest_quarter_date')::date = g.quarter_end AND r.financials->'eps'->>'latest_quarter_value' IS NOT NULL
```

### C2 completeness — 三檔在 2025-01-01、2026-01-01 都有 raw 列，而且最新一季 EPS 有值
```sql
SELECT s.stk_code, v.d AS as_of
FROM unnest(ARRAY['2330','2317','2454']) AS s(stk_code) CROSS JOIN (VALUES (DATE '2025-01-01'), (DATE '2026-01-01')) AS v(d)
WHERE NOT EXISTS (SELECT 1 FROM pop.raw_yearly_financials r WHERE r.stk_code = s.stk_code AND r.as_of = v.d
                  AND r.financials->'eps'->>'latest_quarter_value' IS NOT NULL)
```

### C3 uniqueness — 同一個「最新一季」只出現在一個 as_of（全表；[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md) 的失效模式：上游還沒有新的一季時回上一季並凍結）
出題時（2026-11-29）全表 84 列、0 違規。
```sql
SELECT stk_code, financials->'eps'->>'latest_quarter_date' AS latest_quarter, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.raw_yearly_financials
WHERE financials->'eps'->>'latest_quarter_date' IS NOT NULL
GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 validity — 最新一季是季末日；TTM 有值時剛好由 4 季組成（全表）
1997-01-01 的 4 列只有 3 季（FinMind 從 1996Q1 起），TTM 正確地留 NULL，不算違規。出題時全表 0 違規。
```sql
SELECT stk_code, as_of, financials->'eps'->>'latest_quarter_date' AS latest_quarter, financials->'eps'->'ttm_quarters' AS ttm_quarters
FROM pop.raw_yearly_financials
WHERE financials->'eps'->>'latest_quarter_date' IS NOT NULL
  AND (to_char((financials->'eps'->>'latest_quarter_date')::date, 'MM-DD') NOT IN ('03-31','06-30','09-30','12-31')
       OR (financials->'eps'->>'ttm' IS NOT NULL AND jsonb_array_length(financials->'eps'->'ttm_quarters') <> 4))
```

## 已知限制
- golden 是公司新聞稿與財經媒體轉載（README §7.1 第 2、3 級）。2330 2024Q3 沒有放進 golden：台積電新聞稿（pr.tsmc.com/chinese/news/3180，2026-11-29 查）的 12.54 是稀釋 EPS（[Q034](Q034-tsmc-quarterly-accuracy.md) 已知限制同），FinMind 的 12.55 是基本 EPS。
- 單季 EPS 只能驗 `latest_quarter_value`（每年 1 月 1 日的 Q3）；TTM 的錯值防線是 [Q035](Q035-finmind-ttm-eps-vs-mops.md) C2（對 MOPS）與 [I027](../issues/I027-ttm-without-contiguity-check.md)。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 6／6 相符，C2–C4 0 違規 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q044.md) | 4／4 PASS；2317、2330 動能向上，2454 轉弱（2026 年初時點） |
| 2026-12-21 | PASS 4／4 | [r146](../runs/2026-12-21_Q044_r146.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），本輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 3 列 |
