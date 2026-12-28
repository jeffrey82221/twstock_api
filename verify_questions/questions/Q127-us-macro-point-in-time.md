---
id: Q127
title: 用美國殖利率與 WTI 回測台股時，會不會在台灣還看不到的日子就用到當天的美國收盤值，或用到之後才修訂的值？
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
決策時點 T：跨年代的 7 個台灣日期，含負油價前後。每個 T 只能用 `available_date <= T` 的最新版本。

**品質目的**：美國日期 D 的值要到台灣 D+1 以後才看得到，H.15 是美國次一營業日才公布，EIA 每週三公布。用 `observation_date <= T` 查會偷看 1 到 11 天。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['1990-08-15', '2001-09-14', '2008-10-10', '2020-04-21', '2020-04-25', '2022-06-15', '2024-11-12']::date[]) AS t),
s AS (SELECT unnest(ARRAY['US2Y', 'US10Y', 'US30Y', 'WTI']) AS series_id)
SELECT t.t, s.series_id, k.observation_date, k.available_date, k.available_basis, k.value, t.t - k.observation_date AS age_days
FROM t CROSS JOIN s
LEFT JOIN LATERAL (
  SELECT * FROM (
    SELECT DISTINCT ON (d.observation_date) d.* FROM pop.us_macro_daily d
    WHERE d.series_id = s.series_id AND d.available_date <= t.t AND d.observation_date > t.t - 60
    ORDER BY d.observation_date DESC, d.available_date DESC) AS v
  WHERE v.value IS NOT NULL ORDER BY v.observation_date DESC LIMIT 1) AS k ON true
ORDER BY t.t, s.series_id
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可得日晚於資料日，且不晚於本系統取得日
```sql
SELECT series_id, observation_date, available_date, obtained_date FROM pop.us_macro_daily
WHERE available_date <= observation_date OR available_date > obtained_date
```

### C2 point-in-time — 殖利率的可得日至少是下一個有值的日子的隔天（H.15 美國次一營業日才公布）
```sql
SELECT series_id, observation_date, next_day, available_date FROM (
  SELECT series_id, observation_date, available_date,
         lead(observation_date) OVER (PARTITION BY series_id ORDER BY observation_date) AS next_day
  FROM pop.us_macro_daily WHERE series_id <> 'WTI' AND value IS NOT NULL AND obtained_date = (SELECT min(obtained_date) FROM pop.us_macro_daily)) AS s
WHERE available_date <= next_day
```

### C3 point-in-time — 依時程推算的 WTI，可得日是週六，而且離資料日至少 5 天（週三公布，含假日順延）
```sql
SELECT observation_date, available_date, available_basis FROM pop.us_macro_daily
WHERE series_id = 'WTI' AND available_basis <> 'obtained'
  AND (EXTRACT(ISODOW FROM available_date) <> 6 OR available_date - observation_date NOT BETWEEN 5 AND 11)
```

### C4 point-in-time — 2020-04-24 以前看不到 2020-04-20 的負油價
```sql
SELECT observation_date, value, available_date FROM pop.us_macro_daily
WHERE series_id = 'WTI' AND value < 0 AND available_date <= DATE '2020-04-24'
```

### C5 point-in-time — 修訂的版本，可得日就是取得日，而且晚於前一個版本
```sql
SELECT series_id, observation_date, previous, available_date, available_basis FROM (
  SELECT *, lag(available_date) OVER (PARTITION BY series_id, observation_date ORDER BY obtained_date) AS previous
  FROM pop.us_macro_daily) AS s
WHERE previous IS NOT NULL AND (available_basis <> 'obtained' OR available_date <> obtained_date OR available_date <= previous)
```

### C6 consistency — 沒有時程佐證的年代標為 assumed，之後不可以有 assumed
```sql
SELECT series_id, observation_date, available_basis FROM pop.us_macro_daily
WHERE (available_basis = 'assumed') IS DISTINCT FROM
      (observation_date < CASE WHEN series_id = 'WTI' THEN DATE '2005-11-09' ELSE DATE '1997-10-15' END)
```

### C7 completeness — 每個 T 的四個序列都查得到值，而且不超過 21 天前（WTI 最長延遲 11 天加上游缺日）
```sql
SELECT t.t, s.series_id, max(d.observation_date) AS newest
FROM (SELECT unnest(ARRAY['1990-08-15', '2001-09-14', '2008-10-10', '2020-04-21', '2020-04-25', '2022-06-15', '2024-11-12']::date[]) AS t) AS t
CROSS JOIN (SELECT unnest(ARRAY['US2Y', 'US10Y', 'US30Y', 'WTI']) AS series_id) AS s
LEFT JOIN pop.us_macro_daily d ON d.series_id = s.series_id AND d.available_date <= t.t AND d.value IS NOT NULL
GROUP BY t.t, s.series_id HAVING max(d.observation_date) IS NULL OR max(d.observation_date) < t.t - 21
```

## 已知限制
- 第一次取得以前的修訂看不到：回填的列是取得日當時的值，不一定是歷史當天公布的值。`obtained_date` 與 `available_date` 相差很久的列都是回填。
- `assumed` 的列只有規則、沒有佐證；`release_schedule` 是推算，實際可能更早看到，不會更晚（政府停擺等中斷除外）。
- WTI 用每週發布頁的時程；市場當天就知道油價，但 EIA 的這個序列要到發布才有，所以採保守值。
- 目前只有一次取得，C5 還沒有可比對的列；修訂的行為由 `tests/source/test_us_macro_source.py` 用虛構資料檢查。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C7 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，四個序列共 53,414 列；共用資料庫部署後再正式跑 |
| 2026-12-29 | 7／7 PASS | [run](../runs/2026-12-29_Q127_r150.md) | 第 150 輪第一次正式執行 |
