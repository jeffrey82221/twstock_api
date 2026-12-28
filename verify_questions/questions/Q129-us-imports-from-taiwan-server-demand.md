---
id: Q129
title: 美國自台灣進口的伺服器、零件、網通與晶片，年增率與台灣占比能不能用來判斷台灣出口鏈的美國需求？資料完整、單位與合計正確嗎？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 2010-01-01}
pop_tables: [raw_us_trade, us_trade_hs4_monthly]
crawl:
  - seed: us_trade_change_list
    filters: {}
    order_by: ["obtained_date", "data_month", "flow"]
    since: 2026-12-26
    budget: 404
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：每季第一天。看 HS 8471（電腦與伺服器）、8473（零件）、8517（網通）、8542（積體電路）四個品項，用 T 當天已公布的最近三個月合計和前一年同三個月比。年增率為正而且台灣占比沒有下降，視為美國需求支持台灣供應鏈，伺服器與半導體類股維持觀察；年增率轉負，或占比連兩季下降（訂單移往墨西哥或東南亞），就降低權重。T 只能用 `available_date <= T` 的值。

**品質目的**：缺一個月、把區域合計和國家加在一起、把進口的兩種口徑混用，或台灣與合計對不上，都會讓年增率或占比反向。

## 決策 SQL
```sql
WITH t AS (SELECT generate_series(DATE '2020-01-01', DATE '2026-10-01', INTERVAL '3 months')::date AS t),
known AS (
  SELECT DISTINCT ON (t.t, d.hs4, d.data_month, d.country_code) t.t, d.hs4, d.data_month, d.country_code, d.value_usd
  FROM t JOIN pop.us_trade_hs4_monthly d ON d.available_date <= t.t AND d.data_month > t.t - INTERVAL '26 months'
  WHERE d.flow = 'imports' AND d.hs4 IN ('8471', '8473', '8517', '8542')
  ORDER BY t.t, d.hs4, d.data_month, d.country_code, d.available_date DESC),
newest AS (SELECT t, max(data_month) AS last_month FROM known GROUP BY t),
s AS (
  SELECT k.t, k.hs4, n.last_month,
         sum(value_usd) FILTER (WHERE country_code = '5830' AND data_month > n.last_month - INTERVAL '3 months') AS taiwan,
         sum(value_usd) FILTER (WHERE country_code = '-' AND data_month > n.last_month - INTERVAL '3 months') AS everyone,
         sum(value_usd) FILTER (WHERE country_code = '5830' AND data_month > n.last_month - INTERVAL '15 months'
                                AND data_month <= n.last_month - INTERVAL '12 months') AS taiwan_before,
         sum(value_usd) FILTER (WHERE country_code = '-' AND data_month > n.last_month - INTERVAL '15 months'
                                AND data_month <= n.last_month - INTERVAL '12 months') AS everyone_before
  FROM known k JOIN newest n USING (t) GROUP BY k.t, k.hs4, n.last_month)
SELECT t, hs4, last_month, round(taiwan / 1e6) AS taiwan_3m_usd_million, round(100 * (taiwan / taiwan_before - 1), 1) AS taiwan_yoy_pct,
       round(100 * taiwan / everyone, 1) AS taiwan_share_pct, round(100 * taiwan_before / everyone_before, 1) AS share_year_ago_pct
FROM s ORDER BY hs4, t
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2010-01 起每個月、兩個方向、兩個夥伴都有資料
```sql
SELECT f.flow, c.country_code, m.data_month::date
FROM generate_series(DATE '2010-01-01', (SELECT max(data_month) FROM pop.us_trade_hs4_monthly), INTERVAL '1 month') AS m(data_month)
CROSS JOIN (VALUES ('imports'), ('exports')) AS f(flow) CROSS JOIN (VALUES ('5830'), ('-')) AS c(country_code)
LEFT JOIN (SELECT DISTINCT flow, country_code, data_month FROM pop.us_trade_hs4_monthly WHERE value_usd IS NOT NULL) AS d
  ON d.flow = f.flow AND d.country_code = c.country_code AND d.data_month = m.data_month::date
WHERE d.flow IS NULL
```

### C2 completeness — 正規化列數 = API 回報的筆數
```sql
SELECT r.flow, r.data_month, r.obtained_date, (r.us_trade->>'count')::INT AS expected, coalesce(d.got, 0) AS got
FROM pop.raw_us_trade r
LEFT JOIN (SELECT flow, data_month, obtained_date, count(*) AS got FROM pop.us_trade_hs4_monthly GROUP BY 1, 2, 3) AS d
  ON d.flow = r.flow AND d.data_month = r.data_month AND d.obtained_date = r.obtained_date
WHERE coalesce(d.got, 0) IS DISTINCT FROM (r.us_trade->>'count')::INT
```

### C3 completeness — 四個關鍵品項每個月都有台灣與合計的進口額，而且大於 0
```sql
SELECT h.hs4, m.data_month::date, count(d.value_usd) AS partners
FROM generate_series(DATE '2010-01-01', (SELECT max(data_month) FROM pop.us_trade_hs4_monthly), INTERVAL '1 month') AS m(data_month)
CROSS JOIN (VALUES ('8471'), ('8473'), ('8517'), ('8542')) AS h(hs4)
LEFT JOIN (SELECT DISTINCT ON (hs4, data_month, country_code) hs4, data_month, value_usd FROM pop.us_trade_hs4_monthly
           WHERE flow = 'imports' ORDER BY hs4, data_month, country_code, available_date DESC) AS d
  ON d.hs4 = h.hs4 AND d.data_month = m.data_month::date AND d.value_usd > 0
GROUP BY h.hs4, m.data_month HAVING count(d.value_usd) <> 2
```

### C4 validity — 金額不為負，夥伴只有台灣與合計，HS4 是 4 位數字，月份是 1 日
```sql
SELECT flow, data_month, country_code, hs4, value_usd, consumption_value_usd FROM pop.us_trade_hs4_monthly
WHERE value_usd < 0 OR consumption_value_usd < 0 OR country_code NOT IN ('5830', '-') OR hs4 !~ '^[0-9]{4}$'
   OR EXTRACT(DAY FROM data_month) <> 1 OR flow NOT IN ('imports', 'exports')
```

### C5 validity — 單位是美元：全部國家每月進口與出口合計都在 0.05 到 1 兆美元之間
```sql
SELECT flow, data_month, round(sum(value_usd) / 1e9) AS usd_billion FROM (
  SELECT DISTINCT ON (flow, data_month, hs4) flow, data_month, value_usd FROM pop.us_trade_hs4_monthly
  WHERE country_code = '-' ORDER BY flow, data_month, hs4, available_date DESC) AS v
GROUP BY flow, data_month HAVING sum(value_usd) NOT BETWEEN 5e10 AND 1e12
```

### C6 consistency — 同一個版本裡，台灣不大於全部國家合計
```sql
SELECT a.flow, a.data_month, a.hs4, a.value_usd, b.value_usd AS everyone FROM pop.us_trade_hs4_monthly a
LEFT JOIN pop.us_trade_hs4_monthly b ON b.flow = a.flow AND b.data_month = a.data_month AND b.hs4 = a.hs4
  AND b.obtained_date = a.obtained_date AND b.country_code = '-'
WHERE a.country_code = '5830' AND a.available_basis = 'official_release' AND a.value_usd > coalesce(b.value_usd, 0)
```

### C7 consistency — 消費進口只有進口有值，出口一律 NULL
```sql
SELECT flow, data_month, country_code, hs4 FROM pop.us_trade_hs4_monthly
WHERE value_usd IS NOT NULL AND (consumption_value_usd IS NULL) IS DISTINCT FROM (flow = 'exports')
```

### C8 uniqueness — 同一鍵、同一可得日只有一個版本
```sql
SELECT flow, data_month, country_code, hs4, available_date, count(*) FROM pop.us_trade_hs4_monthly
GROUP BY flow, data_month, country_code, hs4, available_date HAVING count(*) > 1
```

## 已知限制
- 進口依原產地歸國：台灣廠商在墨西哥或東南亞組裝的伺服器算在當地，台灣占比下降不等於台灣廠商失去訂單。
- HS4 加總等於上游總額，由 `app/us_trade_source.py` 在入庫前逐月檢查（不相等就拒收），表內沒有上游總額可再比。
- 上游在 HS 改版年（2012、2017、2022）增刪品項，跨年比較同一代碼前先看 `hs4_name` 與改版對照。
- 台灣端統計（財政部，出口 FOB、依目的地）和美國端（進口海關價格、依原產地）水準不同，只適合比趨勢。
- `value_usd` 為 0 是上游寫的 0；沒有列代表當年到該月都沒有貿易。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q129_r150.md) | 第 150 輪第一次正式執行 |
