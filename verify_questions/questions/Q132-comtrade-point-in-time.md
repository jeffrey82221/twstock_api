---
id: Q132
title: 用各國進出口回測台股時，會不會用到當時還沒釋出的月份，或把缺報當成 0？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 1997-12-31}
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
決策時點 T：2014-06-30、2018-06-30、2020-07-31、2022-06-30、2024-06-30、2025-10-31、2026-12-26。每個 T 查「美國、墨西哥自台灣進口」最新看得到哪一個月。

**品質目的**：月份 M 的資料要過 1 到 4 個月才釋出，舊月份還常在幾年後重新釋出。用 `period <= T` 查會偷看好幾個月；用現在的值當作當年的值，會用到之後才修訂的數字。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['2014-06-30', '2018-06-30', '2020-07-31', '2022-06-30', '2024-06-30', '2025-10-31', '2026-12-26']::date[]) AS t)
SELECT t.t, r.name, k.period, k.value_usd, k.available_date, k.available_basis,
       (SELECT count(DISTINCT d.period) FROM pop.comtrade_dataset d WHERE d.frequency = 'M' AND d.reporter_code = r.code
          AND d.status = 'released' AND d.available_date <= t.t) AS visible_months,
       (SELECT count(DISTINCT d.period) FROM pop.comtrade_dataset d WHERE d.frequency = 'M' AND d.reporter_code = r.code
          AND d.status = 'released' AND d.period_end < date_trunc('month', t.t)) AS all_months
FROM t CROSS JOIN (VALUES (842, '美國'), (484, '墨西哥')) AS r(code, name)
LEFT JOIN LATERAL (
  SELECT * FROM pop.comtrade_trade d
  WHERE d.frequency = 'M' AND d.reporter_code = r.code AND d.partner_code = 490 AND d.flow = 'M' AND d.commodity = '8542'
    AND d.available_date <= t.t
  ORDER BY d.period DESC, d.available_date DESC LIMIT 1) AS k ON true
ORDER BY t.t, r.code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可得日晚於期間結束日，且不晚於本系統取得日
```sql
SELECT frequency, period, reporter_code, period_end, available_date, obtained_date FROM pop.comtrade_dataset
WHERE available_date > obtained_date OR (status = 'released' AND available_date <= period_end)
```

### C2 point-in-time — 官方釋出的版本，可得日是最後釋出日的次日（或取得當天）
```sql
SELECT frequency, period, reporter_code, last_released_date, available_date, available_basis FROM pop.comtrade_dataset
WHERE available_basis IN ('official_release', 'official_revision')
  AND available_date <> least(last_released_date + 1, obtained_date)
```

### C3 point-in-time — 重新釋出過的一定標成 official_revision，沒有的不能標
```sql
SELECT frequency, period, reporter_code, first_released_date, last_released_date, available_basis FROM pop.comtrade_dataset
WHERE available_basis IN ('official_release', 'official_revision')
  AND (available_basis = 'official_revision') IS DISTINCT FROM (last_released_date > first_released_date)
```

### C4 point-in-time — 數值的可得日不早於所屬資料集的第一次釋出
```sql
SELECT t.frequency, t.period, t.reporter_code, t.commodity, t.available_date, d.first_available_date
FROM pop.comtrade_trade t
LEFT JOIN pop.comtrade_dataset d ON d.frequency = t.frequency AND d.period = t.period AND d.reporter_code = t.reporter_code
  AND d.obtained_date <= t.obtained_date AND d.status = 'released'
GROUP BY t.frequency, t.period, t.reporter_code, t.partner_code, t.flow, t.commodity, t.available_date, d.first_available_date
HAVING d.first_available_date IS NULL OR t.available_date < d.first_available_date
```

### C5 point-in-time — 7 個歷史日期都看不到當月與之後的期間
```sql
SELECT t.t, d.frequency, d.period, d.reporter_code, d.available_date
FROM (SELECT unnest(ARRAY['2014-06-30', '2018-06-30', '2020-07-31', '2022-06-30', '2024-06-30', '2025-10-31', '2026-12-26']::date[]) AS t) AS t
JOIN pop.comtrade_dataset d ON d.available_date <= t.t AND d.status = 'released'
WHERE d.period_end >= t.t
```

### C6 completeness — 缺報有記錄：每一期都列出該頻率的每個國家，不是有申報就是缺報
```sql
SELECT p.frequency, p.period, r.reporter_code
FROM (SELECT DISTINCT frequency, period FROM pop.comtrade_dataset) AS p
JOIN (SELECT DISTINCT frequency, reporter_code FROM pop.comtrade_dataset) AS r ON r.frequency = p.frequency
LEFT JOIN pop.comtrade_dataset d ON d.frequency = p.frequency AND d.period = p.period AND d.reporter_code = r.reporter_code
WHERE d.status IS NULL
```

### C7 point-in-time — 修訂後的版本，可得日晚於前一個版本
```sql
SELECT frequency, period, reporter_code, partner_code, commodity, flow, previous, available_date FROM (
  SELECT *, lag(available_date) OVER (PARTITION BY frequency, period, reporter_code, partner_code, commodity, flow ORDER BY obtained_date) AS previous
  FROM pop.comtrade_trade) AS s
WHERE previous IS NOT NULL AND available_date <= previous
```
可比對列數
```sql
SELECT count(*) AS comparable FROM (
  SELECT 1 FROM pop.comtrade_trade GROUP BY frequency, period, reporter_code, partner_code, commodity, flow HAVING count(*) > 1) AS s
```

### C8 consistency — 缺報的國家與期間沒有金額列，不會被當成 0
```sql
SELECT d.frequency, d.period, d.reporter_code, t.commodity, t.value_usd
FROM pop.comtrade_dataset d
JOIN pop.comtrade_trade t ON t.frequency = d.frequency AND t.period = d.period AND t.reporter_code = d.reporter_code
WHERE d.status IN ('not_reported', 'no_data_returned') AND d.obtained_date = (SELECT min(obtained_date) FROM pop.comtrade_dataset)
```

## 已知限制
- **嚴格的 PIT 會讓舊月份很晚才看得到**：上游每期只留最新版本，2020–2023 年又大量重新釋出。2018-06-30 只看得到美國到 2015-12、墨西哥到 2013-12。這是「現存的這個值」最早可以證明的日期，不是當年第一次公布的日期。
- 可以接受修訂後的值時，改用 `first_available_date <= T`（第一次釋出的次日），時間點正確，但值可能是之後修訂的。
- 第一次下載以前的修訂看不到舊值；之後的修訂會另存一列，目前沒有可比對的列，所以 C7 是 INCONCLUSIVE。修訂的行為由 `tests/source/test_comtrade_source.py` 用虛構資料檢查。
- 聯合國沒有寫釋出時間的時區，所以可得日一律加一天。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C6、C8 為 0 違規，C7 INCONCLUSIVE | — | 拋棄式 Postgres（pg_ivm）加分支 API；放入錯誤後 8 項都抓得到。共用資料庫部署後再正式跑 |
| 2026-12-29 | 7／8 PASS，C7 INCONCLUSIVE | [run](../runs/2026-12-29_Q132_r150.md) | 第 150 輪第一次正式執行 |
