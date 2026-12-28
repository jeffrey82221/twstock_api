---
id: Q131
title: 美國的伺服器與電腦進口從中國轉到台灣、墨西哥、越南了嗎？雙邊貿易資料夠完整、正確，可以用來判斷轉單嗎？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 2010-01-31}
pop_tables: [raw_comtrade, comtrade_dataset, comtrade_trade]
crawl:
  - seed: comtrade_change_list
    filters: {}
    order_by: ["obtained_date", "frequency", "period"]
    since: 2026-12-26
    budget: 260
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：2026-12-26。看美國每年自中國、台灣、墨西哥、越南進口電腦（8471）的占比。占比上升的國家是組裝移入地；台灣零組件（8473、8542）出口到該國若同步增加，代表台廠隨供應鏈移動。

**品質目的**：缺月當成 0、六位碼和四位碼重複加總、`X` 和 `RX` 相加，或把 HS 改版前沒有的代碼當成沒有貿易，都會做出假的轉單。

## 決策 SQL
```sql
WITH known AS (
  SELECT DISTINCT ON (period, partner_code) period, partner_code, partner_name, value_usd
  FROM pop.comtrade_trade
  WHERE frequency = 'M' AND reporter_code = 842 AND flow = 'M' AND commodity = '8471'
    AND partner_code IN (0, 156, 490, 484, 704) AND available_date <= DATE '2026-12-26'
  ORDER BY period, partner_code, available_date DESC),
y AS (SELECT left(period, 4) AS year, partner_code, sum(value_usd) AS usd, count(value_usd) AS months FROM known GROUP BY 1, 2)
SELECT p.year, w.months, round(w.usd / 1e9, 1) AS world_usd_bn,
       round(100 * max(p.usd) FILTER (WHERE p.partner_code = 156) / w.usd, 1) AS china_pct,
       round(100 * max(p.usd) FILTER (WHERE p.partner_code = 490) / w.usd, 1) AS taiwan_pct,
       round(100 * max(p.usd) FILTER (WHERE p.partner_code = 484) / w.usd, 1) AS mexico_pct,
       round(100 * max(p.usd) FILTER (WHERE p.partner_code = 704) / w.usd, 1) AS vietnam_pct
FROM y AS p JOIN y AS w ON w.year = p.year AND w.partner_code = 0
WHERE p.partner_code <> 0 GROUP BY p.year, w.months, w.usd ORDER BY p.year
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 美國每個月、台灣每一年（1997–2024）都有申報，沒有斷層
```sql
WITH want AS (
  SELECT 'M' AS frequency, 842 AS reporter_code, to_char(m, 'YYYYMM') AS period
  FROM generate_series(DATE '2010-01-01', DATE '2026-10-01', INTERVAL '1 month') AS m
  UNION ALL SELECT 'A', 490, y::TEXT FROM generate_series(1997, 2024) AS y)
SELECT w.* FROM want AS w
LEFT JOIN pop.comtrade_dataset d ON d.frequency = w.frequency AND d.reporter_code = w.reporter_code
  AND d.period = w.period AND d.status = 'released'
WHERE d.period IS NULL
```

### C2 completeness — 每個已申報的資料集都有台灣與全世界的進口列（有值，或寫明為什麼沒有）
```sql
SELECT d.frequency, d.period, d.reporter_code, p.partner_code, count(t.commodity) AS rows
FROM pop.comtrade_dataset d
CROSS JOIN (VALUES (0), (490)) AS p(partner_code)
LEFT JOIN pop.comtrade_trade t ON t.frequency = d.frequency AND t.period = d.period AND t.reporter_code = d.reporter_code
  AND t.partner_code = p.partner_code AND t.flow = 'M' AND t.obtained_date = d.obtained_date
WHERE d.status = 'released' AND d.reporter_code <> 490 AND d.obtained_date = (SELECT min(obtained_date) FROM pop.comtrade_dataset)
GROUP BY 1, 2, 3, 4 HAVING count(t.commodity) <> 14
```

### C3 uniqueness — 主鍵不重複
```sql
SELECT frequency, period, reporter_code, partner_code, commodity, flow, available_date, count(*) FROM pop.comtrade_trade
GROUP BY 1, 2, 3, 4, 5, 6, 7 HAVING count(*) > 1
```

### C4 validity — 有申報才有金額，金額不是負值；沒有紀錄的列是 NULL，不是 0
```sql
SELECT frequency, period, reporter_code, partner_code, commodity, flow, status, value_usd FROM pop.comtrade_trade
WHERE (status = 'reported') IS DISTINCT FROM (value_usd IS NOT NULL) OR value_usd < 0
   OR status NOT IN ('reported', 'not_listed', 'code_not_in_edition')
```

### C5 validity — 單一夥伴不大於全世界（容許 1 美元進位）
```sql
SELECT p.frequency, p.period, p.reporter_code, p.partner_code, p.commodity, p.flow, p.value_usd, w.value_usd AS world
FROM pop.comtrade_trade p
JOIN pop.comtrade_trade w ON w.frequency = p.frequency AND w.period = p.period AND w.reporter_code = p.reporter_code
  AND w.commodity = p.commodity AND w.flow = p.flow AND w.partner_code = 0 AND w.obtained_date = p.obtained_date
WHERE p.partner_code <> 0 AND p.value_usd > w.value_usd + 1
```

### C6 consistency — 六位碼合計不大於四位碼、再出口不大於出口（容許 1 美元進位）
```sql
WITH v AS (
  SELECT frequency, period, reporter_code, partner_code, flow, obtained_date,
         sum(value_usd) FILTER (WHERE commodity IN ('847130', '847150', '847170', '847180')) AS s8471,
         max(value_usd) FILTER (WHERE commodity = '8471') AS t8471,
         sum(value_usd) FILTER (WHERE commodity IN ('854231', '854232', '854239')) AS s8542,
         max(value_usd) FILTER (WHERE commodity = '8542') AS t8542
  FROM pop.comtrade_trade GROUP BY 1, 2, 3, 4, 5, 6)
SELECT a.frequency, a.period, a.reporter_code, a.partner_code, a.flow, a.s8471, a.t8471, a.s8542, a.t8542, x.t8542 AS exports_8542
FROM v AS a
LEFT JOIN v AS x ON a.flow = 'RX' AND x.flow = 'X' AND x.frequency = a.frequency AND x.period = a.period
  AND x.reporter_code = a.reporter_code AND x.partner_code = a.partner_code AND x.obtained_date = a.obtained_date
WHERE (a.s8471 > a.t8471 + 1 OR a.s8542 > a.t8542 + 1 OR a.t8542 > x.t8542 + 1)
  AND NOT (left(a.period, 4) = '2024' AND a.reporter_code = 600)   -- 巴拉圭 2024：上游自己的六位碼就大於四位碼（月 5 期、年 1 期）
```

### C7 consistency — 美國自各國進口加總等於全世界（容許 0.1%）
```sql
SELECT frequency, period, commodity, sum(value_usd) FILTER (WHERE partner_code <> 0) AS partners,
       max(value_usd) FILTER (WHERE partner_code = 0) AS world
FROM pop.comtrade_trade WHERE reporter_code = 842 AND flow = 'M'
GROUP BY frequency, period, commodity, obtained_date
HAVING abs(coalesce(sum(value_usd) FILTER (WHERE partner_code <> 0), 0) / nullif(max(value_usd) FILTER (WHERE partner_code = 0), 0) - 1) > 0.001
```

### C8 accuracy — 美國自台灣進口和普查局海關價格相符：FOB 差 1% 內；上游沒給 FOB 的月份，CIF 高 -1% 到 +4%
```sql
-- golden：U.S. Census Bureau API（GEN_VAL_MO，百萬美元），2026-12-26 取得；和 Comtrade 是不同的發布管道。同一份資料現在也在 pop.us_trade_hs4_monthly（Q129）
SELECT g.period, g.commodity, g.usd_mn, t.fob_usd / 1e6 AS fob_usd_mn, t.value_usd / 1e6 AS value_usd_mn
FROM (VALUES ('201206', '8471', 123.95), ('201409', '8542', 353.00), ('201612', '8517', 235.06), ('201802', '8473', 108.10),
             ('202005', '8473', 513.15), ('202211', '8542', 726.66), ('202304', '8471', 729.23), ('202407', '8473', 4453.21),
             ('202407', '8542', 1081.10), ('202510', '8471', 9009.54), ('202609', '8471', 14639.91)) AS g(period, commodity, usd_mn)
LEFT JOIN pop.comtrade_trade t ON t.frequency = 'M' AND t.reporter_code = 842 AND t.partner_code = 490 AND t.flow = 'M'
  AND t.period = g.period AND t.commodity = g.commodity
WHERE t.value_usd IS NULL OR t.value_usd / 1e6 / g.usd_mn NOT BETWEEN 0.99 AND 1.04
   OR abs(coalesce(t.fob_usd / 1e6 / g.usd_mn, 1) - 1) > 0.01
```

## 已知限制
- **美國端和台灣端不能直接比水準**：美國依原產地、CIF；台灣依目的地、FOB。8542 美國端是台灣端的 1.3–2.8 倍，因為台灣製晶片多經第三地封裝或組裝後才進美國。
- **伺服器歸類不同**：2024 年美國記的台灣 8471 只有台灣端的 0.51 倍，8473 卻是 3.71 倍，兩碼合計 0.88 倍。看台灣伺服器出口要把 8471 和 8473 合起來看。原因（同一批貨兩邊歸類不同）是推測。
- 8517 在 2007–2008 年換 HS 版本，兩國換版年份不同，不可以跨過這兩年比較。
- 越南月資料只有 2015–2023 年；中國缺 2012-10 到 2015-12；韓國從 2013 年起。看越南要用美國端的申報。
- 巴拉圭 2024 年的 8542 六位碼合計大於四位碼（最多 3%），是上游的值，C6 排除。
- 報告國 490 也會申報自 490 進口（台灣貨復運進口），列「誰買台灣貨」時要排除。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C8 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，1,204,442 列；放入錯誤後 8 項都抓得到。共用資料庫部署後再正式跑 |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q131_r150.md) | 第 150 輪第一次正式執行 |
