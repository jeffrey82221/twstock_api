---
id: Q138
title: 用美國公司財報回測時，會不會用到當時還沒申報的數字、被重編蓋掉的原始值，或口徑不同的推算值？
strategy: fundamental        # §5.1 基本面
status: passing
stocks: []
window: {since: 2009-01-01}
pop_tables: [raw_sec_company, raw_sec_filing, raw_sec_financial, sec_company, sec_filing, sec_financial]
crawl:
  - seed: sec_update_list
    filters: {}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-26
    budget: 220
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：Western Digital 會計年度 2023（2023-06-30 結束）的營收，分別在申報前、第一次申報後、分拆 SanDisk 重編後查詢。

**品質目的**：同一個年度先後有 123.18 億與 62.55 億美元兩個正確答案，取決於 T。直接取最新值會把 2025 年才有的口徑用在 2023 年。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['2023-08-21', '2023-08-22', '2024-12-31', '2025-08-31']::date[]) AS t)
SELECT t.t, k.value, k.change_type, k.previous_value, k.form, k.accession_number, k.available_at
FROM t LEFT JOIN LATERAL (
  SELECT * FROM pop.sec_financial f WHERE f.cik = 106040 AND f.metric = 'revenue' AND f.period_type = 'annual'
    AND f.period_end = DATE '2023-06-30' AND f.available_date <= t.t
  ORDER BY f.available_at DESC LIMIT 1) AS k ON true
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可得時間晚於期末，不早於申報日（美東）
```sql
SELECT cik, metric, period_end, filing_date, available_at FROM pop.sec_financial
WHERE available_date <= period_end OR available_date <> available_at::date OR available_date < filing_date - 1
```

### C2 point-in-time — 數字的可得時間等於它所屬申報的可得時間
```sql
SELECT f.cik, f.accession_number, f.available_at, s.available_at AS filing_available_at
FROM (SELECT DISTINCT cik, accession_number, form, available_at FROM pop.sec_financial) f
LEFT JOIN pop.sec_filing s ON s.cik = f.cik AND s.accession_number = f.accession_number
WHERE s.available_at IS DISTINCT FROM f.available_at OR s.form <> f.form
```

### C3 point-in-time — 推算的單季，用到的前一段累計數當時已經公布
```sql
SELECT q.cik, q.metric, q.period_end, q.available_at, s.available_at AS earlier
FROM pop.sec_financial q JOIN pop.sec_filing s ON s.cik = q.cik AND s.accession_number = q.derived_from_accession
WHERE q.is_derived AND s.available_at > q.available_at
```

### C4 uniqueness — 主鍵不重複
```sql
SELECT cik, metric, unit, period_start, period_end, accession_number, count(*) FROM pop.sec_financial
GROUP BY 1, 2, 3, 4, 5, 6 HAVING count(*) > 1
```

### C5 uniqueness — 申報的主鍵不重複
```sql
SELECT cik, accession_number, count(*) FROM pop.sec_filing GROUP BY 1, 2 HAVING count(*) > 1
```

### C6 consistency — 每一版都和前一版不同，而且記得前一版的值
```sql
SELECT * FROM (
  SELECT cik, metric, unit, period_start, period_end, value, previous_value, change_type,
         lag(value) OVER (PARTITION BY cik, metric, unit, period_start, period_end ORDER BY available_at, accession_number) AS prior
  FROM pop.sec_financial) AS v
WHERE prior IS DISTINCT FROM previous_value OR value = prior OR (change_type = 'first') <> (prior IS NULL)
```

### C7 validity — 推算的營收、成本、研發費用不是負數；每股數字與股數沒有推算值
```sql
SELECT cik, metric, period_end, value FROM pop.sec_financial
WHERE is_derived AND (value < 0 AND metric IN ('revenue', 'cost_of_revenue', 'research_and_development')
                      OR metric IN ('eps_basic', 'eps_diluted', 'diluted_shares'))
```

### C8 validity — 同一份申報裡，營收減成本等於毛利（誤差 0.2% 內；總營收可以更大，例如含融資收入）
```sql
SELECT r.cik, r.period_start, r.period_end, r.value AS revenue, c.value AS cost, g.value AS gross_profit, r.accession_number
FROM pop.sec_financial r
JOIN pop.sec_financial c USING (cik, unit, period_start, period_end, accession_number)
JOIN pop.sec_financial g USING (cik, unit, period_start, period_end, accession_number)
WHERE r.metric = 'revenue' AND c.metric = 'cost_of_revenue' AND g.metric = 'gross_profit'
  AND NOT r.is_derived AND NOT c.is_derived AND NOT g.is_derived AND NOT r.scale_suspect
  AND abs(r.value - c.value - g.value) > 0.0021 * abs(r.value)
  AND NOT (r.concept = 'us-gaap:Revenues' AND r.value > c.value + g.value)
```

### C9 completeness — 取得過的公司都有申報、財報與基本資料
```sql
SELECT u.cik FROM (SELECT DISTINCT cik FROM pop.sec_update_list) u
WHERE NOT EXISTS (SELECT 1 FROM pop.sec_filing s WHERE s.cik = u.cik)
   OR NOT EXISTS (SELECT 1 FROM pop.sec_company c WHERE c.cik = u.cik)
   OR NOT EXISTS (SELECT 1 FROM pop.sec_financial f WHERE f.cik = u.cik)
```

### C10 accuracy — 重編前後的值都查得到（人工核對兩份 10-K）
```sql
SELECT e.*, f.value FROM (VALUES
  (106040, DATE '2023-06-30', DATE '2023-12-31', 12318000000), (106040, DATE '2023-06-30', DATE '2025-12-31', 6255000000),
  (1645590, DATE '2015-10-31', DATE '2016-01-31', 52107000000), (1645590, DATE '2015-10-31', DATE '2018-01-31', 31077000000),
  (26780, DATE '2023-12-31', DATE '2024-06-30', 10555000000), (26780, DATE '2023-12-31', DATE '2026-06-30', 7613000000)) AS e(cik, period_end, t, expected)
LEFT JOIN LATERAL (SELECT value FROM pop.sec_financial f WHERE f.cik = e.cik AND f.metric = 'revenue' AND f.period_type = 'annual'
  AND f.period_end = e.period_end AND f.available_date <= e.t ORDER BY f.available_at DESC LIMIT 1) AS f ON true
WHERE f.value IS DISTINCT FROM e.expected
```

### C11 consistency — 兩種淨利各自只用自己的 XBRL 科目，沒有互相填補
```sql
SELECT cik, metric, concept, count(*) FROM pop.sec_financial
WHERE metric = 'net_income' AND concept NOT IN ('us-gaap:NetIncomeLoss', 'ifrs-full:ProfitLossAttributableToOwnersOfParent')
   OR metric = 'net_income_including_nci' AND concept NOT IN ('us-gaap:ProfitLoss', 'ifrs-full:ProfitLoss')
GROUP BY 1, 2, 3
```

### C12 accuracy — 歸屬母公司淨利與合併淨利（人工核對年報；NULL = 公司沒有用該科目申報，必須留空）
```sql
SELECT e.*, p.value AS parent, g.value AS including_nci FROM (VALUES
  (1730168, DATE '2026-11-01', NULL::numeric, 45466000000), (37996, DATE '2025-12-31', NULL, -8162000000),
  (1144879, DATE '2026-05-31', NULL, -184339000), (50863, DATE '2025-12-27', -267000000, 26000000),
  (732717, DATE '2025-12-31', 21953000000, 23386000000), (1166691, DATE '2025-12-31', 19998000000, 19660000000),
  (1419612, DATE '2025-12-31', -405448000, -405448000), (936395, DATE '2014-10-31', -40637000, NULL)) AS e(cik, period_end, own, grp)
LEFT JOIN LATERAL (SELECT value FROM pop.sec_financial f WHERE f.cik = e.cik AND f.metric = 'net_income' AND f.period_type = 'annual'
  AND f.period_end = e.period_end ORDER BY f.available_at DESC LIMIT 1) AS p ON true
LEFT JOIN LATERAL (SELECT value FROM pop.sec_financial f WHERE f.cik = e.cik AND f.metric = 'net_income_including_nci' AND f.period_type = 'annual'
  AND f.period_end = e.period_end ORDER BY f.available_at DESC LIMIT 1) AS g ON true
WHERE p.value IS DISTINCT FROM e.own OR g.value IS DISTINCT FROM e.grp
```

## 已知限制
- `net_income`（歸屬母公司）與 `net_income_including_nci`（含少數股權）口徑不同，不可 `COALESCE`；算 EPS、本益比用前者。2026-12-26 有 10 家最近一年只有後者，例如 Broadcom、Ford。
- `sec_company` 是目前值，沒有歷史：SIC、交易所、會計年度結束日、公司名稱都不可以當成 T 當時的狀態。`obtained_date` 以前看不到以前的值。
- 重編後，同一年度的 Q4 不重新推算（九個月數字還是舊口徑），會留著第一次的推算值；要新口徑的單季只能等公司自己公布。
- 上游 companyfacts 有缺：例如 TSMC、UMC 2026 年申報的 20-F 沒有數字。用 `sec_filing.is_xbrl` 對照可以找出來。
- `scale_suspect = true` 的列先不要用；第一次申報就填錯單位、又沒有第二個數字可比的，標不出來。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 C1–C12 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，220 個 CIK 共 338,823 列；共用資料庫部署後再正式跑 |
| 2026-12-29 | 12／12 PASS | [run](../runs/2026-12-29_Q138_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-29 | 12／12 PASS | [run](../runs/2026-12-29_Q138_r152.md) | 第 152 輪：PR #121 部署、5 家公司重載後回歸。 |
| 2026-12-30 | 12／12 PASS | 部署後回歸，I065～I073 |
