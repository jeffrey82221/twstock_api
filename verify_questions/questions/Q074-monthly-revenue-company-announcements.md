---
id: Q074
title: 2330、2317、2412 的 2026 年 10 月營收月增都超過 10% 嗎？月營收與年增率對得上公司公告、兩個月都已入庫、公告日正確嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2330", "2317", "2412"]
window: {since: 2026-09-01, until: 2026-11-10}
pop_tables: [monthly_revenue_twse, raw_monthly_revenue_twse]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_month_twse_list
    filters: {stk_code: ["2330", "2317", "2412"]}
    order_by: ["as_of_date"]
    since: 2026-10-10        # 營收月 2026-09、2026-10
    budget: 6                # 2 月 × 3 檔（2317 已在 Q064 補過）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05，最新營收月 2026-10（11-10 公告）。三檔各自的 10 月營收比 9 月成長 > 10% → 列入短線營收動能名單；否則不動作。

邊界案例：
- 2412（中華電信）10 月營收月減 2.67%（9 月有手機新機與一次性收益），是三檔中唯一不會觸發的。
- 2317 公告到「億元」（1 兆 3,053 億），golden 精度比另外兩家低。
- 年增率：2330 公告 59.71%、管線 `latest_month_yoy_pct` 是 adapter 由當月與去年同月算出（`app/sources.py`），不是上游給的欄位；和公告比可抓到去年同月取錯。

## 決策 SQL
```sql
WITH m AS (
  SELECT DISTINCT stk_code, latest_month_label, latest_month_value FROM pop.monthly_revenue_twse
  WHERE stk_code IN ('2330','2317','2412') AND latest_month_label IN ('2026/09', '2026/10') AND available_date <= DATE '2026-12-05'
)
SELECT o.stk_code, s.latest_month_value AS sep, o.latest_month_value AS oct,
       round(100.0 * (o.latest_month_value::numeric / s.latest_month_value - 1), 2) AS mom_pct,
       CASE WHEN o.latest_month_value > 1.1 * s.latest_month_value THEN '列入短線營收動能名單' ELSE '不動作' END AS signal
FROM m o JOIN m s ON s.stk_code = o.stk_code AND s.latest_month_label = '2026/09'
WHERE o.latest_month_label = '2026/10'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 月營收 = 公司公告（誤差：公告到 0.01 億的 50 萬元，公告到億元的 0.5 億）
golden（2026-12-05 取得，媒體轉載公司的月營收公告）：2330 2026-10 5,868.90 億、2026-09 5,118.57 億（TechNews finance.technews.tw/2026/11/10/tsmc-2330-202610-financial-report/、Win 投資 winvest.tw/News/Detail/98314）；2317 2026-10 13,053 億（TechNews finance.technews.tw/2026/11/05/hon-hai-2317-202610-financial-report/、優分析 uanalyze.com.tw/articles/7221958444）；2412 2026-10 237.48 億（TechNews finance.technews.tw/2026/11/10/cht-2412-202610-financial-report/）。管線走 TWSE OpenAPI／MOPS t21sc03，golden 走公司公告（新聞轉載），README §7.1 accuracy 第 2 類。Q021、Q033 用的是 MOPS 原始頁，本題第一次用公司公告。
```sql
WITH golden(stk_code, label, value_億, tol) AS (VALUES
  ('2330', '2026/10', 5868.90, 500000), ('2330', '2026/09', 5118.57, 500000),
  ('2317', '2026/10', 13053, 50000000), ('2412', '2026/10', 237.48, 500000)
)
SELECT g.stk_code, g.label, m.latest_month_value, (g.value_億 * 1e8)::bigint AS reported
FROM golden g
LEFT JOIN (SELECT DISTINCT stk_code, latest_month_label, latest_month_value FROM pop.monthly_revenue_twse) m
  ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
WHERE m.latest_month_value IS NULL OR abs(m.latest_month_value - g.value_億 * 1e8) > g.tol
```
可比對列數（預期 4）：
```sql
SELECT count(DISTINCT (stk_code, latest_month_label)) FROM pop.monthly_revenue_twse
WHERE (stk_code, latest_month_label) IN (('2330','2026/10'), ('2330','2026/09'), ('2317','2026/10'), ('2412','2026/10'))
  AND latest_month_value IS NOT NULL
```

### C2 accuracy — 10 月年增率 = 公司公告（誤差 0.01 個百分點）
golden：2330 59.71%（Win 投資）、2317 45.73%（優分析）、2412 13.45%（Win 投資 winvest.tw/News/Detail/98337）。
```sql
WITH golden(stk_code, yoy) AS (VALUES ('2330', 59.71), ('2317', 45.73), ('2412', 13.45))
SELECT g.stk_code, m.latest_month_yoy_pct, g.yoy
FROM golden g
LEFT JOIN (SELECT DISTINCT stk_code, latest_month_yoy_pct FROM pop.monthly_revenue_twse WHERE latest_month_label = '2026/10') m
  ON m.stk_code = g.stk_code
WHERE m.latest_month_yoy_pct IS NULL OR abs(m.latest_month_yoy_pct - g.yoy) > 0.01
```
可比對列數（預期 3）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.monthly_revenue_twse
WHERE stk_code IN ('2330','2317','2412') AND latest_month_label = '2026/10' AND latest_month_yoy_pct IS NOT NULL
```

### C3 completeness — 三檔的 2026-09、2026-10 都有營收值
```sql
SELECT s.stk_code, l.label FROM unnest(ARRAY['2330','2317','2412']) AS s(stk_code)
CROSS JOIN (VALUES ('2026/09'), ('2026/10')) AS l(label)
WHERE NOT EXISTS (SELECT 1 FROM pop.monthly_revenue_twse m
                  WHERE m.stk_code = s.stk_code AND m.latest_month_label = l.label AND m.latest_month_value IS NOT NULL)
```

### C4 point-in-time — 公告日 = 營收月的次月 10 日，且不晚於 as_of（三檔窗口內）
```sql
SELECT stk_code, as_of, latest_month_label, available_date FROM pop.monthly_revenue_twse
WHERE stk_code IN ('2330','2317','2412') AND latest_month_label IN ('2026/09', '2026/10')
  AND (available_date IS DISTINCT FROM (to_date(latest_month_label, 'YYYY/MM') + INTERVAL '1 month' + INTERVAL '9 days')::date
       OR available_date > as_of)
```

## 已知限制
- golden 是新聞轉載的公司公告，不是公告原文；每個值都有兩家以上媒體一致（2412 年增 13.4／13.45，取兩位）。
- 2317 的 golden 只到億元，C1 對它的鑑別力只有 0.5 億。
- 只驗 10 月（2330 加驗 9 月）；更早的月份見 Q021、Q033。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q074.md) | 第一次執行；C1 4／4、C2 3／3；2317 +12.66%、2330 +14.66% 列入短線營收動能名單，2412 −2.67% 不動作 |
| 2026-12-21 | PASS 4／4 | [r144](../runs/2026-12-21_Q074_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 3 列 |
