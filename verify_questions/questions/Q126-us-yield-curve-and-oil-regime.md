---
id: Q126
title: 美國 2／10／30 年期公債殖利率與 WTI 原油的每日歷史完整嗎？數值、單位、負油價與推估值都正確，能不能用來判斷利率與油價環境？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 1962-01-02}
pop_tables: [raw_us_macro, us_macro_daily]
crawl:
  - seed: us_macro_change_list
    filters: {}
    order_by: ["obtained_date", "series_id"]
    since: 2026-12-26
    budget: 4
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：每個月第一天。利率環境看 10 年減 2 年的利差（倒掛代表市場預期降息）與 10 年期三個月的變動（高估值股票的折現率壓力）；油價環境看 WTI 三個月的漲跌（塑化、航空、運輸的成本）。T 只能用 `available_date <= T` 的值。

**品質目的**：缺一段日子、單位混用、把負油價當錯值刪掉，或把沒有值的假日當成 0，都會讓環境判斷反向。

## 決策 SQL
```sql
WITH t AS (SELECT generate_series(DATE '2024-01-01', DATE '2026-12-01', INTERVAL '1 month')::date AS t),
known AS (
  SELECT t.t, d.series_id, d.observation_date, d.value,
         row_number() OVER (PARTITION BY t.t, d.series_id ORDER BY d.observation_date DESC, d.available_date DESC) AS newest,
         row_number() OVER (PARTITION BY t.t, d.series_id, (d.observation_date <= t.t - 90)
                            ORDER BY d.observation_date DESC, d.available_date DESC) AS in_half
  FROM t JOIN pop.us_macro_daily d ON d.available_date <= t.t AND d.observation_date > t.t - 120 AND d.value IS NOT NULL),
p AS (
  SELECT t,
         max(value) FILTER (WHERE series_id = 'US10Y' AND newest = 1) AS y10,
         max(value) FILTER (WHERE series_id = 'US2Y' AND newest = 1) AS y2,
         max(value) FILTER (WHERE series_id = 'US10Y' AND in_half = 1 AND observation_date <= t - 90) AS y10_before,
         max(value) FILTER (WHERE series_id = 'WTI' AND newest = 1) AS wti,
         max(value) FILTER (WHERE series_id = 'WTI' AND in_half = 1 AND observation_date <= t - 90) AS wti_before
  FROM known GROUP BY t)
SELECT t, y10 - y2 AS spread_10y_2y, y10 - y10_before AS y10_change_3m, round(100 * (wti / wti_before - 1), 1) AS wti_change_3m_pct,
       CASE WHEN y10 < y2 THEN '倒掛' ELSE '正斜率' END AS curve
FROM p ORDER BY t
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 四個序列都從上游最早日期開始
```sql
SELECT e.series_id, e.first_day, min(d.observation_date) AS got
FROM (VALUES ('US2Y', DATE '1976-06-01'), ('US10Y', DATE '1962-01-02'), ('US30Y', DATE '1977-02-15'), ('WTI', DATE '1986-01-02')) AS e(series_id, first_day)
LEFT JOIN pop.us_macro_daily d ON d.series_id = e.series_id AND d.value IS NOT NULL
GROUP BY e.series_id, e.first_day HAVING min(d.observation_date) IS DISTINCT FROM e.first_day
```

### C2 completeness — 沒有斷層：殖利率相鄰兩筆最多 7 天，WTI 最多 14 天（上游 1994–2006、2011 年有缺日）
```sql
SELECT series_id, previous, observation_date FROM (
  SELECT series_id, observation_date, lag(observation_date) OVER (PARTITION BY series_id ORDER BY observation_date) AS previous
  FROM (SELECT DISTINCT series_id, observation_date FROM pop.us_macro_daily WHERE value IS NOT NULL) AS v) AS s
WHERE observation_date - previous > CASE WHEN series_id = 'WTI' THEN 14 ELSE 7 END
```

### C3 completeness — 正規化列數 = API 回報的筆數
```sql
SELECT r.series_id, r.obtained_date, (r.us_macro->>'count')::INT AS expected, count(d.observation_date) AS got
FROM pop.raw_us_macro r
LEFT JOIN pop.us_macro_daily d ON d.series_id = r.series_id AND d.obtained_date = r.obtained_date
GROUP BY r.series_id, r.obtained_date, r.us_macro->>'count'
HAVING count(d.observation_date) IS DISTINCT FROM (r.us_macro->>'count')::INT
```

### C4 validity — 單位與序列相符，數值在合理範圍（負油價要保留）
```sql
SELECT series_id, observation_date, value, unit FROM pop.us_macro_daily
WHERE unit IS DISTINCT FROM CASE WHEN series_id = 'WTI' THEN 'usd_per_barrel' ELSE 'percent_per_year' END
   OR (series_id = 'WTI' AND value NOT BETWEEN -50 AND 200)
   OR (series_id <> 'WTI' AND value NOT BETWEEN -1 AND 20)
```

### C5 accuracy — WTI 只有 2020-04-20 是負值，而且這一天存在
```sql
SELECT coalesce(d.observation_date, DATE '2020-04-20') AS day, d.value
FROM (SELECT observation_date, value FROM pop.us_macro_daily WHERE series_id = 'WTI' AND value <= 0) AS d
FULL JOIN (SELECT DATE '2020-04-20' AS day) AS e ON e.day = d.observation_date
WHERE e.day IS NULL OR d.observation_date IS NULL
```

### C6 consistency — 推估旗標只在 30 年期 2002-02-19 至 2006-02-08，而且該期間全部有旗標
```sql
SELECT series_id, observation_date, is_estimated FROM pop.us_macro_daily
WHERE is_estimated IS DISTINCT FROM (series_id = 'US30Y' AND observation_date BETWEEN DATE '2002-02-19' AND DATE '2006-02-08')
```

### C7 consistency — 1977-02-15 起，三個殖利率有值的日子相同
```sql
SELECT observation_date, count(DISTINCT series_id) AS series FROM pop.us_macro_daily
WHERE series_id <> 'WTI' AND value IS NOT NULL AND observation_date >= DATE '1977-02-15'
GROUP BY observation_date HAVING count(DISTINCT series_id) <> 3
```

### C8 uniqueness — 同一資料日、同一可得日只有一個版本
```sql
SELECT series_id, observation_date, available_date, count(*) FROM pop.us_macro_daily
GROUP BY series_id, observation_date, available_date HAVING count(*) > 1
```

## 已知限制
- WTI 在 1994–2006 與 2011 年有部分交易日上游沒有值（1999 與 2003 年最多），EIA 的兩個發布頁一致；不補值。
- C5 的「只有一天」是到 2026-12 為止的事實；之後若再出現負油價，要先查證再改斷言。
- 與第二來源（財政部、EIA 另一個發布頁）的逐日比對在 PR 說明，不放進題目，避免把上游資料寫進 repo。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C8 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，四個序列共 53,414 列；共用資料庫部署後再正式跑 |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q126_r150.md) | 第 150 輪第一次正式執行 |
