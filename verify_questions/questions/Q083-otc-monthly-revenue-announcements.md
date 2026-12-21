---
id: Q083
title: 環球晶（6488）、世界（5347）兩檔上櫃股最新月營收年增都超過 10% 嗎？上櫃月營收與年增率對得上公司公告、兩個月都已入庫、公告日正確嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["6488", "5347"]
window: {since: 2026-09-01, until: 2026-11-10}
pop_tables: [monthly_revenue_twse, raw_monthly_revenue_twse]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_month_twse_list
    filters: {stk_code: ["6488", "5347"]}
    order_by: ["as_of_date"]
    since: 2026-10-10        # 營收月 2026-09、2026-10
    budget: 4                # 2 月 × 2 檔（上櫃走 MOPS t21sc03 otc 彙總頁）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05，最新營收月 2026-10（11-10 公告）。兩檔上櫃半導體材料／晶圓代工股，10 月營收年增 > 10% → 列入營收動能名單；否則不動作。

邊界案例：
- 6488 2026 年 7 月義大利 Novara 廠火災，Q3 營收受影響；10 月年增 11.2% 但月減 7.1%，前 10 月累計仍年減 3.1%：只看單月年增會高估動能。
- 上櫃公司的歷史月營收在 MOPS 的上櫃彙總頁（`mopsov.twse.com.tw/nas/t21/otc/t21sc03_<民國年>_<月>_<co_type>.html`，`app/sources.py`），和上市的 `sii` 分開；Q074 驗的是上市，Q064 驗了一檔上櫃（3264）。
- 年增率是 adapter 由當月與去年同月算出（`app/sources.py`），不是上游給的欄位。

## 決策 SQL
```sql
SELECT DISTINCT stk_code, latest_month_label, latest_month_value, round(latest_month_yoy_pct::numeric, 2) AS yoy_pct,
       CASE WHEN latest_month_yoy_pct > 10 THEN '列入營收動能名單' ELSE '不動作' END AS signal
FROM pop.monthly_revenue_twse
WHERE stk_code IN ('6488','5347') AND latest_month_label = '2026/10' AND available_date <= DATE '2026-12-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 月營收 = 公司公告（公告到 0.01 億，誤差一個單位 100 萬元：新聞的億元兩位小數有時是捨去，README §7.2、Q043）
golden（2026-12-05 取得，媒體轉載公司的月營收公告）：6488 2026-10 47.64 億（科技新報 finance.technews.tw/2026/11/06/gwc-6488-202610-financial-report/、Win 投資 winvest.tw/News/Detail/97649）；5347 2026-09 59.03 億（中時 wantrich.chinatimes.com/news/20261008900341-420101，自結合併營收）。README §7.1 accuracy 第 2 類。
```sql
WITH golden(stk_code, label, value_e8) AS (VALUES ('6488', '2026/10', 47.64), ('5347', '2026/09', 59.03))
SELECT g.stk_code, g.label, m.latest_month_value, (g.value_e8 * 1e8)::bigint AS reported
FROM golden g
LEFT JOIN (SELECT DISTINCT stk_code, latest_month_label, latest_month_value FROM pop.monthly_revenue_twse) m
  ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
WHERE m.latest_month_value IS NULL OR abs(m.latest_month_value - g.value_e8 * 1e8) > 1000000
```
可比對列數（預期 2）：
```sql
SELECT count(DISTINCT (stk_code, latest_month_label)) FROM pop.monthly_revenue_twse
WHERE (stk_code, latest_month_label) IN (('6488','2026/10'), ('5347','2026/09')) AND latest_month_value IS NOT NULL
```

### C2 accuracy — 年增率 = 公司公告（誤差 0.01 個百分點）
golden：6488 2026-10 年增 11.19%（Win 投資「當月營收比較去年同期營收增加 11.19%」）、5347 2026-09 年增 15.51%（中時）。抓得到 adapter 取錯去年同月（例：上櫃去年同月落在不同彙總頁）。
```sql
WITH golden(stk_code, label, yoy) AS (VALUES ('6488', '2026/10', 11.19), ('5347', '2026/09', 15.51))
SELECT g.stk_code, g.label, m.latest_month_yoy_pct, g.yoy
FROM golden g
LEFT JOIN (SELECT DISTINCT stk_code, latest_month_label, latest_month_yoy_pct FROM pop.monthly_revenue_twse) m
  ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
WHERE m.latest_month_yoy_pct IS NULL OR abs(m.latest_month_yoy_pct - g.yoy) > 0.01
```
可比對列數（預期 2）：
```sql
SELECT count(DISTINCT (stk_code, latest_month_label)) FROM pop.monthly_revenue_twse
WHERE (stk_code, latest_month_label) IN (('6488','2026/10'), ('5347','2026/09')) AND latest_month_yoy_pct IS NOT NULL
```

### C3 completeness — 兩檔的 2026-09、2026-10 都有營收值（期待集合 LEFT JOIN）
```sql
SELECT s.stk_code, l.label FROM unnest(ARRAY['6488','5347']) AS s(stk_code)
CROSS JOIN (VALUES ('2026/09'), ('2026/10')) AS l(label)
WHERE NOT EXISTS (SELECT 1 FROM pop.monthly_revenue_twse m
                  WHERE m.stk_code = s.stk_code AND m.latest_month_label = l.label AND m.latest_month_value IS NOT NULL)
```

### C4 point-in-time — 公告日 = 營收月的次月 10 日，且不晚於 as_of（兩檔窗口內）
```sql
SELECT stk_code, as_of, latest_month_label, available_date FROM pop.monthly_revenue_twse
WHERE stk_code IN ('6488','5347') AND latest_month_label IN ('2026/09', '2026/10')
  AND (available_date IS DISTINCT FROM (to_date(latest_month_label, 'YYYY/MM') + INTERVAL '1 month' + INTERVAL '9 days')::date
       OR available_date > as_of)
```

## 已知限制
- golden 是新聞轉載的公司公告；5347 只找到 9 月（10 月沒有報導），6488 只用 10 月。
- 5347 的 9 月是「自結」數字，正式申報若不同，C1 會 FAIL，要先查證。
- Q074 的上市版加驗了月增決策；本題只看年增。
- C1 的容許值第 76 輪第一次執行後由 50 萬改成 100 萬：5347 9 月 DB 5,903,705,000 元（59.037 億），中時寫 59.03 億是捨去，不是四捨五入（59.04）。出題時漏看 README §7.2 已有的捨去規則。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN §5.2；還沒爬，C1、C2 可比對 0（INCONCLUSIVE）、C3 FAIL（還沒爬），C4 0 違規；dry-run 4 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q083.md) | 第一次執行；C1 第一次 FAIL（5347 59.037 億被新聞捨去成 59.03，門檻寫成半個單位），改成一個單位後 PASS；兩檔都列入營收動能名單 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q083_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 3 列 |
