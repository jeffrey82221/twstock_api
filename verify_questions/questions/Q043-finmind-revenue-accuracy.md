---
id: Q043
title: 2330、2317 2026 年 4–9 月營收是否每月年增 > 20%？FinMind 的月營收和公司公告一樣嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2330", "2317"]
window: {since: 2026-06-01, until: 2026-11-01}
pop_tables: [monthly_revenue]
crawl:
  - seed: financial_month_list
    filters: {stk_code: ["2330", "2317"]}
    order_by: ["month_start_date"]
    since: 2026-06-01        # 出題時（2026-11-29）窗口內 12 列都已爬（Q013）；之後每月新增 2 列
    budget: 4                # FinMind（§8.3 規則 6：先查額度）
issues: []
last_run: 2026-11-29
---

## 決策情境
2026/04–09 每個月營收年增率都 > 20% → 「營收動能持續」，維持持有；任一個月 ≤ 20% → 檢查是否為一次性因素再決定。C1 FAIL 時結論不可信。

邊界案例：FinMind 的取樣日是每月 1 日，當天最新的只到前兩個月（9 月營收 10 月 10 日前公告，所以 as_of 11-01 看到的是 2026/09）；2317 6 月營收月減（基期問題）。

## 決策 SQL
```sql
SELECT stk_code, count(*) AS n_months,
       min(round(latest_month_yoy_pct::numeric, 1)) AS min_yoy_pct,
       CASE WHEN count(*) = 6 AND min(latest_month_yoy_pct) > 20 THEN '動能持續' ELSE '檢查' END AS signal
FROM pop.monthly_revenue
WHERE stk_code IN ('2330','2317') AND latest_month_label BETWEEN '2026/04' AND '2026/09'
GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — FinMind 單月營收 = 公司公告（新聞轉載），誤差為來源的一個最小單位（新聞可能四捨五入也可能捨去）
管線的 `monthly_revenue` 來自 FinMind（`app/sources.py`），golden 是公司公告的金額，不經過 FinMind 也不經過 TWSE／MOPS。2330 的 golden 沿用 [Q021](Q021-tsmc-monthly-revenue-accuracy.md) C1 的出處。
```sql
WITH golden(stk_code, label, revenue_e8, tol_e8) AS (VALUES
  ('2330', '2026/05', 4169.75, 0.01),   -- 出處：經濟日報 money.udn.com/money/story/5607/9557696（4,169 億 7,500 萬元），取得於 2026-11-27（Q021）
  ('2330', '2026/08', 5148.0,  0.5),     -- 出處：EBC ebc.com/zh/jinrong/311546.html（5148 億），取得於 2026-11-27（Q021）
  ('2330', '2026/09', 5118.57, 0.01),   -- 出處：台積公司 2026 年 9 月營收報告（5,118 億 5,700 萬元），取得於 2026-11-27（Q021）
  ('2317', '2026/06', 8218.0,  0.5),     -- 出處：鏡週刊／中央社轉載（6 月營收 8218 億元），www.mirrormedia.mg/external/mirrordaily_77695，取得於 2026-11-29
  ('2317', '2026/07', 9465.12, 0.01),   -- 出處：中央社 www.cna.com.tw/news/afe/202608050209.aspx（7 月合併營收 9465.12 億元），取得於 2026-11-29
  ('2317', '2026/09', 11586.33, 0.01)   -- 出處：科技新報 finance.technews.tw/2026/10/05/hon-hai-2317-202609-financial-report/（1 兆 1,586.33 億元），取得於 2026-11-29
)
SELECT g.stk_code, g.label, g.revenue_e8 AS golden_e8, round(m.latest_month_value / 1e8, 4) AS db_e8
FROM golden g
LEFT JOIN pop.monthly_revenue m ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
WHERE m.latest_month_value IS NULL OR abs(m.latest_month_value / 1e8 - g.revenue_e8) > g.tol_e8
```
可比對列數（預期 6）：
```sql
SELECT count(*) FROM (VALUES ('2330','2026/05'), ('2330','2026/08'), ('2330','2026/09'),
                             ('2317','2026/06'), ('2317','2026/07'), ('2317','2026/09')) g(stk_code, label)
JOIN pop.monthly_revenue m ON m.stk_code = g.stk_code AND m.latest_month_label = g.label AND m.latest_month_value IS NOT NULL
```

### C2 completeness — 每檔每月 1 日都有一筆，且營收與年增率有值（2026-06 起）
```sql
WITH expected AS (
  SELECT s.stk_code, g::date AS as_of
  FROM unnest(ARRAY['2330','2317']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-06-01', DATE '2026-11-01', INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of, m.latest_month_value, m.latest_month_yoy_pct
FROM expected e
LEFT JOIN pop.monthly_revenue m ON m.stk_code = e.stk_code AND m.as_of = e.as_of
WHERE m.stk_code IS NULL OR m.latest_month_value IS NULL OR m.latest_month_yoy_pct IS NULL
```

### C3 uniqueness — 同一個營收月只出現在一個 as_of（全表；[I023](../issues/I023-mops-revenue-page-truncated.md) 的失效模式）
```sql
SELECT stk_code, latest_month_label, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.monthly_revenue
GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 timeliness — 每個 as_of 的最新月份剛好是兩個月前（全表；更舊代表該月公告沒抓到，更新代表前視）
出題時（2026-11-29）全表 18 列、0 違規。
```sql
SELECT stk_code, as_of, latest_month_label, to_char(as_of - INTERVAL '2 months', 'YYYY/MM') AS expected_label
FROM pop.monthly_revenue
WHERE latest_month_label IS DISTINCT FROM to_char(as_of - INTERVAL '2 months', 'YYYY/MM')
```

## 已知限制
- golden 是新聞轉載的公司公告（README §7.1 來源優先順序第 3 級）；2330 沿用 [Q021](Q021-tsmc-monthly-revenue-accuracy.md) 的出處，2317 各月只找到一家媒體時以中央社為主。8218 億只到億元，容許 0.5 億。
- C1 的容許值是 0.01 億元，不是半個單位：新聞的「億元」到小數兩位有時是捨去。2317 7 月 DB 為 946,512,543 千元＝9,465.1254 億，四捨五入應為 9,465.13，中央社寫 9,465.12（README §7.2 的捨去規則）。
- FinMind 只爬了 2330、2317、1402（[Q013](Q013-monthly-revenue-two-sources.md)），1402 沒有找到公告，不在本題。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 6／6 相符，C2–C4 0 違規 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q043.md) | 4／4 PASS；2317 動能持續，2330 4 月年增 17.5% → 檢查 |
| 2026-12-21 | PASS 4／4 | [r142](../runs/2026-12-21_Q043_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
