---
id: Q186
title: 比較各國的晶片貿易時，哪些國家、哪些月份可以放在一起比？
strategy: 總經
status: passing
stocks: []
window: {}
pop_tables: [comtrade_dataset, comtrade_trade]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：每月更新貿易資料之後。

**決策規則**：同一個月各國都已公布、HS 版本也合理，才放在一起比。沒公布的國家標成缺，不補零。

## 決策 SQL
```sql
SELECT period, count(*) FILTER (WHERE status = 'released') AS released, count(*) AS reporters FROM pop.comtrade_dataset WHERE frequency = 'M' AND period >= '202501' GROUP BY 1 ORDER BY 1 DESC LIMIT 24
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 美國 2010-01 到 2026-10 每個月都已公布
```sql
SELECT to_char(m, 'YYYYMM') AS period FROM generate_series(DATE '2010-01-01', DATE '2026-10-01', INTERVAL '1 month') AS g(m) WHERE NOT EXISTS (SELECT 1 FROM pop.comtrade_dataset d WHERE d.frequency = 'M' AND d.reporter_code = 842 AND d.period = to_char(g.m, 'YYYYMM') AND d.status = 'released')
```

### C2 validity — 頻率、期別、狀態、HS 版本都是規定的寫法，期末日就是該期的最後一天
```sql
SELECT frequency, period, reporter_code, status, hs_edition, period_end FROM pop.comtrade_dataset WHERE status NOT IN ('released', 'not_reported', 'no_data_returned') OR (status = 'released' AND hs_edition !~ '^H[0-6]$') OR NOT CASE frequency WHEN 'M' THEN period ~ '^[0-9]{6}$' AND period_end = (to_date(period || '01', 'YYYYMMDD') + INTERVAL '1 month - 1 day')::date WHEN 'A' THEN period ~ '^[0-9]{4}$' AND period_end = make_date(period::int, 12, 31) ELSE false END
```

### C3 accuracy — 聯合國貿易統計自訂的地區碼（和一般國碼不同）對到正確的國家
```sql
-- 出處：UN Comtrade 說明頁 https://comtradewiki.azurewebsites.net/?p=279 的對照表，讀取於 2026-12-31
WITH golden(code, name) AS (VALUES (251, 'France'), (699, 'India'), (579, 'Norway'), (757, 'Switzerland'), (842, 'USA'))
SELECT g.code, g.name, d.reporter_name FROM golden g LEFT JOIN (SELECT DISTINCT reporter_code, reporter_name FROM pop.comtrade_dataset) d ON d.reporter_code = g.code WHERE d.reporter_name IS DISTINCT FROM g.name
UNION ALL SELECT DISTINCT d.reporter_code, 'wrong code', d.reporter_name FROM pop.comtrade_dataset d WHERE d.reporter_code IN (250, 356, 578, 756, 840)
```

可比對列數：
```sql
SELECT count(DISTINCT reporter_code) AS comparable FROM pop.comtrade_dataset WHERE reporter_code IN (251, 699, 579, 757, 842)
```

### C4 precision — 公布日是真的那一天：落在每月 1 日的不超過 8%（被捨入到月初時會全部擠在 1 日）
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE extract(day FROM first_released_date) = 1) AS first_day FROM pop.comtrade_dataset WHERE status = 'released' HAVING count(*) FILTER (WHERE extract(day FROM first_released_date) = 1) > 0.08 * count(*)
```

### C5 reasonableness — 公布日在期末之後，修訂日不早於首次公布日
```sql
SELECT frequency, period, reporter_name, first_released_date, last_released_date FROM pop.comtrade_dataset WHERE first_released_date <= period_end OR last_released_date < first_released_date
```

### C6 reasonableness — HS 新版不會在生效年之前公布（2012、2017、2022 年生效）
```sql
SELECT reporter_name, period, hs_edition, first_released_date FROM pop.comtrade_dataset WHERE first_released_date < CASE hs_edition WHEN 'H6' THEN DATE '2022-01-01' WHEN 'H5' THEN DATE '2017-01-01' WHEN 'H4' THEN DATE '2012-01-01' WHEN 'H3' THEN DATE '2007-01-01' END
```

### C7 consistency — 標成已公布的每一期在貿易值表都有列，沒公布的都沒有
```sql
SELECT d.frequency, d.period, d.reporter_name, d.status FROM pop.comtrade_dataset d LEFT JOIN (SELECT DISTINCT frequency, period, reporter_code FROM pop.comtrade_trade) t USING (frequency, period, reporter_code) WHERE (d.status = 'released') <> (t.period IS NOT NULL)
```

## 已知限制
- 喬治亞（Georgia）2021 年的 12 個月使用 2022 年版 HS，是 2026-08 重新編製後公布的。C6 比的是公布日，不是資料月份，所以不算錯。
- 地區碼的準確性只驗會和一般國碼搞混的 5 國。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 7／7 PASS | [run](../runs/2026-12-31_Q186_r161.md) | 第 161 輪：新題第一次執行 |
