---
id: Q067
title: 2303、2412、3711 的第一大產品占比，三個月內變動超過 5 個百分點嗎？申報清單是期限過後才抓、最新月份已入庫、產品營收拿得到、百分比加總合理嗎？
strategy: industry           # §5.1 產業
status: passing
stocks: ["2303", "2412", "3711"]
window: {since: 2026-08-01, until: 2026-11-10}
pop_tables: [product_revenue, raw_product_revenue, raw_product_revenue_filers, product_revenue_filer_scope_list]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: product_revenue_filer_scope_list
    filters: {market: ["sii"]}
    since: "11508"           # 2026-12-21 §10.7 第 6 條：原本寫死 11508～11510，C2（及時性）跟著今天走，要補到最新已過期限的月份
    since_column: ym
    budget: 6                # MOPS ajax_t05st08_all 申報清單，一個月一市場一次；hidden 只列期限（次月 10 日）已過的月份（I038）
  - seed: product_revenue_filer_list
    filters: {stk_code: ["2303", "2412", "3711"]}
    order_by: ["report_month"]
    since: 2026-08-01        # 同上；決策 SQL 仍只用 2026-08～10（T = 2026-12-05）
    budget: 18               # MOPS t05st08；6 月 × 3 檔
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（台北），只用 T 當天已過申報期限（次月 10 日，`custom.revenue_available_date`）的月份：最新是 2026-10（11-10 期限）。
三檔各自比較 2026-10 與 2026-08 的第一大產品占比：變動絕對值 > 5 個百分點 → 標記「業務結構在變」，下次財報先看產品別毛利；否則不動作。

邊界案例：
- 2303（聯電）已在 12-05 前申報 2026-11（MOPS 11511 清單裡有它），但 11 月的期限 12-10 還沒過，決策不用它（§13.3 第 1 條）。
- 2303 有銷貨退回（`sales_return`），`total_revenue` = 各項產品合計 − 銷貨退回；百分比的分母是各項產品合計，不是 `total_revenue`。
- 2412（中華電）的第 4 項 rank 是「其他」不是「(4)」。

## 決策 SQL
```sql
WITH t AS (SELECT DATE '2026-12-05' AS d),
top AS (
  SELECT DISTINCT ON (p.stk_code, p.report_month) p.stk_code, p.report_month, p.name, p.percentage
  FROM pop.product_revenue p, t
  WHERE p.stk_code IN ('2303','2412','3711') AND p.available_date <= t.d
    AND p.report_month BETWEEN DATE '2026-08-01' AND DATE '2026-10-01'
  ORDER BY p.stk_code, p.report_month, p.amount DESC
)
SELECT a.stk_code, a.name AS top_2608, a.percentage AS pct_2608, b.name AS top_2610, b.percentage AS pct_2610,
       round(b.percentage - a.percentage, 2) AS delta_pp,
       CASE WHEN abs(b.percentage - a.percentage) > 5 OR a.name IS DISTINCT FROM b.name THEN '業務結構在變' ELSE '不動作' END AS signal
FROM top a JOIN top b ON b.stk_code = a.stk_code AND a.report_month = DATE '2026-08-01' AND b.report_month = DATE '2026-10-01'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每一包申報清單（`raw_product_revenue_filers`）第一次被抓的時間（台北）晚於該月的申報期限（全表）
MOPS 的申報清單在期限（次月 10 日）前會隨著公司陸續申報而變長：2026-12-05 打 11511 上市只有 13 家（10 月 143 家）、11512 是 `found: true` 的空清單。`product_revenue_filer_scope_list` 的上限原本是當月（I038），期限前抓到的清單會被 IMMV 凍結，之後才申報的公司永遠不會進 `product_revenue_filer_list`，產品營收整列缺；2026-12-05 修成只到期限已過的最近一個月（`227dceb`），C6 守住上限、C1 守住實際抓取時間。記錄時間用 `job_control.fetch_record.first_at`（I035）。
```sql
WITH f AS (
  SELECT substring(url FROM 'ym=([0-9]{5})') AS ym, substring(url FROM 'market=([a-z]+)') AS market, first_at
  FROM job_control.fetch_record WHERE url LIKE '%/api/product-revenue/filers?%'
)
SELECT r.ym, r.market, jsonb_array_length(COALESCE(r.filers->'co_ids', '[]'::jsonb)) AS n_filers,
       (f.first_at AT TIME ZONE 'Asia/Taipei')::date AS first_fetch_taipei,
       custom.revenue_available_date(make_date(left(r.ym, 3)::int + 1911, right(r.ym, 2)::int, 1)) AS deadline
FROM pop.raw_product_revenue_filers r
JOIN f ON f.ym = r.ym AND f.market = r.market
WHERE (f.first_at AT TIME ZONE 'Asia/Taipei')::date
      <= custom.revenue_available_date(make_date(left(r.ym, 3)::int + 1911, right(r.ym, 2)::int, 1))
```
可比對列數（有抓取紀錄的清單，必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.raw_product_revenue_filers r
JOIN job_control.fetch_record f ON f.url LIKE '%/api/product-revenue/filers?ym=' || r.ym || '&market=' || r.market
```

### C2 freshness — 每檔產品營收的最新月份是「台北今天已過期限的最近一個月」
今天 12-05 → 11-10 是最近已過的期限 → 2026-10。期限當天（10 日）還沒結束不算（d − 10）。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
e AS (SELECT (date_trunc('month', d - 10) - INTERVAL '1 month')::date AS expected FROM t)
SELECT s.stk_code, max(p.report_month) AS latest, (SELECT expected FROM e) AS expected
FROM unnest(ARRAY['2303','2412','3711']) AS s(stk_code)
LEFT JOIN pop.product_revenue p ON p.stk_code = s.stk_code
GROUP BY s.stk_code
HAVING max(p.report_month) IS DISTINCT FROM (SELECT expected FROM e)
```

### C3 availability — 三檔窗口內每一次申報，raw 都是 found、沒有 error
```sql
SELECT stk_code, ym, product_revenue->>'found' AS found, left(product_revenue->>'error', 80) AS error
FROM pop.raw_product_revenue
WHERE stk_code IN ('2303','2412','3711') AND ym IN ('11508','11509','11510')
  AND (product_revenue IS NULL OR product_revenue->>'found' IS DISTINCT FROM 'true' OR product_revenue->>'error' IS NOT NULL)
```
可比對列數（預期 9）：
```sql
SELECT count(*) FROM pop.raw_product_revenue WHERE stk_code IN ('2303','2412','3711') AND ym IN ('11508','11509','11510')
```

### C4 precision — 百分比最多 2 位小數、金額是千元的整數倍（MOPS 表單單位千元，adapter 乘 1000；全表）
```sql
SELECT stk_code, ym, rank, name, amount, percentage FROM pop.product_revenue
WHERE percentage <> round(percentage, 2) OR amount % 1000 <> 0
```

### C5 reasonableness — 每一次申報的各項百分比加總 = 100 ± 0.1（全表，各項合計 > 0 的申報）
百分比是各項金額 ÷ 各項合計，各自四捨五入到 2 位；3711 2026-10 加總 99.99。偏離大代表漏項（I022 曾漏掉負數項目）或欄位錯置。
```sql
SELECT stk_code, ym, count(*) AS n_items, sum(percentage) AS pct_sum, sum(amount) AS amount_sum
FROM pop.product_revenue
GROUP BY stk_code, ym
HAVING sum(amount) > 0 AND abs(sum(percentage) - 100) > 0.1
```

### C6 point-in-time — 申報清單的掃描範圍（seed 的 hidden view 與 pop）不含期限（月底 + 10 天）還沒過的月份（[I038](../issues/I038-product-revenue-filer-list-frozen-before-deadline.md) 復發防線：修前上限是當月）
```sql
WITH s AS (
  SELECT 'hidden' AS src, market, ym FROM hidden.product_revenue_filer_scope_list
  UNION ALL
  SELECT 'pop', market, ym FROM pop.product_revenue_filer_scope_list
)
SELECT src, market, ym,
       (make_date(substr(ym, 1, 3)::int + 1911, substr(ym, 4, 2)::int, 1) + INTERVAL '1 month' - INTERVAL '1 day' + INTERVAL '10 days')::date AS deadline
FROM s
WHERE (make_date(substr(ym, 1, 3)::int + 1911, substr(ym, 4, 2)::int, 1) + INTERVAL '1 month' - INTERVAL '1 day' + INTERVAL '10 days')::date
      >= (now() AT TIME ZONE 'Asia/Taipei')::date
```

## 已知限制
- 沒有準確性斷言：產品別營收沒有管線外的獨立來源（公司法說簡報的分類不同）；季營收對照已在 Q008 C1（一致性）。
- C2 跟「今天」比：12-11 起期待 2026-11，要先把 11511 加進 crawl 才會 PASS（補爬前 FAIL 是「還沒爬」）。
- C1 是全表：只要有人在期限前爬了某個月的清單（例如母體回補時跑整個 scope），就會 FAIL，這正是 I038 要抓的事。
- 只補上市（sii）清單；三檔都是上市。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C3 可比對 0（INCONCLUSIVE）、C2 FAIL（還沒爬），C4、C5 0 違規 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q067.md) | 第一次執行；2412 個人家庭 +7.26pp → 業務結構在變；C1 可比對 3、C3 9；抽查 2412 10 月營收 237.48 億相符 |
| 2026-12-05 | PASS 6／6 | [run](../runs/2026-12-05_Q067_r85.md) | 第 85 輪修復同步：I038 修後重跑並關單；新增 C6（掃描範圍不含期限未過的月份，hidden＋pop；把今天換成 11-01 時會抓到 11510）；C1 可比對 10、C3 9 |
| 2026-12-21 | PASS 6／6 | [r143](../runs/2026-12-21_Q067_r143.md) | 同輪第一次執行 C2 FAIL 3（補 7 列）：crawl 寫死 11508～11510，C2 的「最新已過期限月份」今天是 2026-11；依 §10.7 第 6 條改成 `since` 滾動後重跑（決策仍只用 2026-08～10）。不是資料缺陷：11511 在 seed 裡，只是沒爬；重建缺口集中重跑（使用者 2026-12-21 決定）：補 4 列 |
