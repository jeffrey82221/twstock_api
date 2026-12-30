---
id: Q137
title: 在決策日 T，四大雲端公司最近幾季的資本支出是加速還是減速？NVIDIA 的營收是否跟上？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 2012-01-01}
pop_tables: [raw_sec_financial, sec_financial]
crawl:
  - seed: sec_update_list
    filters: {cik: [789019, 1652044, 1018724, 1326801, 1045810]}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-26
    budget: 5
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：6 個台灣日期，涵蓋財報季前後。雲端資本支出是台灣伺服器、散熱、電源與先進製程的需求領先指標。每個 T 只能用 `available_date <= T` 的最新版本。

**品質目的**：現金流量表只有年初至今的累計數，單季要用相減推算；各公司會計年度不同（Microsoft 6 月、NVIDIA 1 月底結束），要用 `calendar_period` 對齊；T 當天可能有公司還沒申報，不可以拿不齊的合計相比。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['2016-08-15', '2019-03-01', '2020-05-15', '2022-11-15', '2024-02-28', '2026-11-30']::date[]) AS t),
known AS (
  SELECT DISTINCT ON (t.t, f.cik, f.metric, f.period_start, f.period_end) t.t, f.*
  FROM t JOIN pop.sec_financial f ON f.available_date <= t.t AND f.period_end > t.t - 900
  WHERE f.unit = 'USD' AND f.period_type = 'quarter'
    AND (f.cik IN (789019, 1652044, 1018724, 1326801) AND f.metric = 'capital_expenditure' OR f.cik = 1045810 AND f.metric = 'revenue')
  ORDER BY t.t, f.cik, f.metric, f.period_start, f.period_end, f.available_at DESC),
q AS (
  SELECT t, calendar_period, count(DISTINCT cik) FILTER (WHERE metric = 'capital_expenditure') AS cloud_companies,
         round(sum(value) FILTER (WHERE metric = 'capital_expenditure') / 1e9, 1) AS cloud_capex_bn,
         round(max(value) FILTER (WHERE metric = 'revenue') / 1e9, 1) AS nvidia_revenue_bn
  FROM known GROUP BY 1, 2)
SELECT a.t, a.calendar_period, a.cloud_companies, a.cloud_capex_bn, a.nvidia_revenue_bn,
       CASE WHEN a.cloud_companies = 4 AND b.cloud_companies = 4 THEN round(100 * (a.cloud_capex_bn / b.cloud_capex_bn - 1)) END AS capex_yoy_pct
FROM q a LEFT JOIN q b ON b.t = a.t AND b.calendar_period = (left(a.calendar_period, 4)::int - 1)::text || right(a.calendar_period, 2)
WHERE a.calendar_period >= (SELECT max(c.calendar_period) FROM q c WHERE c.t = a.t AND c.calendar_period < to_char(a.t - 300, 'YYYY"Q"Q'))
ORDER BY 1, 2
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個 T 的五家公司都查得到 200 天內結束的季度
```sql
SELECT t.t, c.cik, max(f.period_end) AS newest
FROM (SELECT unnest(ARRAY['2016-08-15', '2019-03-01', '2020-05-15', '2022-11-15', '2024-02-28', '2026-11-30']::date[]) AS t) AS t
CROSS JOIN (VALUES (789019, 'capital_expenditure'), (1652044, 'capital_expenditure'), (1018724, 'capital_expenditure'), (1326801, 'capital_expenditure'), (1045810, 'revenue')) AS c(cik, metric)
LEFT JOIN pop.sec_financial f ON f.cik = c.cik AND f.metric = c.metric AND f.period_type = 'quarter' AND f.available_date <= t.t
GROUP BY 1, 2 HAVING max(f.period_end) IS NULL OR max(f.period_end) < t.t - 200
```

### C2 accuracy — 推算的單季加上前一段累計數，等於申報的累計數
```sql
SELECT q.cik, q.metric, q.period_end, q.value, c.value AS cumulative, p.value AS earlier
FROM pop.sec_financial q
JOIN pop.sec_financial c ON c.cik = q.cik AND c.metric = q.metric AND c.unit = q.unit AND c.period_end = q.period_end
  AND c.accession_number = q.accession_number AND NOT c.is_derived AND c.period_type = CASE left(q.derivation, 2) WHEN 'FY' THEN 'annual' WHEN '9M' THEN 'ytd_9m' ELSE 'ytd_6m' END
LEFT JOIN pop.sec_financial p ON p.cik = q.cik AND p.metric = q.metric AND p.unit = q.unit AND p.period_start = c.period_start
  AND p.period_end = q.period_start - 1 AND p.accession_number = q.derived_from_accession AND NOT p.is_derived
WHERE q.is_derived AND q.cik IN (789019, 1652044, 1018724, 1326801, 1045810) AND (p.value IS NULL OR p.value + q.value <> c.value)
```

### C3 accuracy — 公司新聞稿的單季數字（人工核對的申報事實）
```sql
SELECT e.*, f.value FROM (VALUES
  (1045810, 'revenue', DATE '2026-01-25', 68127000000), (1045810, 'net_income', DATE '2026-01-25', 42960000000),
  (789019, 'revenue', DATE '2020-06-30', 38033000000), (1018724, 'revenue', DATE '2021-12-31', 137412000000)) AS e(cik, metric, period_end, expected)
LEFT JOIN pop.sec_financial f ON f.cik = e.cik AND f.metric = e.metric AND f.period_end = e.period_end
  AND f.period_type = 'quarter' AND f.unit = 'USD' AND f.change_type = 'first'
WHERE f.value IS DISTINCT FROM e.expected
```

### C4 consistency — 同一季的值不會有兩個不同的起訖對到同一個 calendar_period
```sql
SELECT cik, metric, calendar_period, count(DISTINCT period_end) FROM pop.sec_financial
WHERE cik IN (789019, 1652044, 1018724, 1326801, 1045810) AND period_type = 'quarter' AND unit = 'USD' AND period_end >= DATE '2012-01-01'
GROUP BY 1, 2, 3 HAVING count(DISTINCT period_end) > 1
```

## 已知限制
- 資本支出是現金流量表的購置固定資產（Amazon 是 `PaymentsToAcquireProductiveAssets`），不含融資租賃；公司對外說的 capex 可能含租賃。
- 財報數字從 10-Q、10-K 公布那天算起；公司通常早幾天到幾週先用新聞稿公布，這裡不會提早。
- 12／16 週制的公司（例如 Costco）有兩季會落在同一個 `calendar_period`，這類公司不要用 C4 的對齊方式。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C4 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，220 個 CIK 共 327,933 列；共用資料庫部署後再正式跑 |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q137_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-30 | 4／4 PASS | 部署後回歸，I065～I073 |
| 2026-12-30 | 4／4 PASS | I069 重載後回歸 |
