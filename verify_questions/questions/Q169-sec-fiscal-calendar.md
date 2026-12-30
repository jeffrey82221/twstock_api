---
id: Q169
title: 美股財報的會計年度與會計季標對了嗎？
strategy: growth              # §5.1 成長
status: passing
stocks: []
window: {}
pop_tables: [sec_financial, sec_company, sec_filing]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I068, I073]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：年增率和跨公司比較都靠 `period_type`、`fiscal_year_start`、`fiscal_quarter`。標錯時數字本身是對的，所以只查金額的斷言抓不到（I073）。

## 決策 SQL
```sql
SELECT c.ticker, f.period_end, f.fiscal_year_start, f.fiscal_quarter, f.value FROM pop.sec_financial f JOIN pop.sec_company c USING (cik) WHERE f.metric = 'revenue' AND f.period_type = 'quarter' ORDER BY f.available_at DESC LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 consistency — internal — 10-Q 報告的那一季結束日，不會同時是會計年度的結束日
```sql
SELECT c.ticker, count(*) AS n, min(a.period_end) AS first, max(a.period_end) AS last FROM pop.sec_financial a JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik)
WHERE a.period_type = 'annual' AND a.form LIKE '10-Q%' AND EXISTS (SELECT 1 FROM pop.sec_filing f WHERE f.accession_number = a.accession_number AND abs(f.report_date - a.period_end) <= 10) GROUP BY 1
```

### C2 accuracy — 最近 400 天的會計季，和最新的會計年度結束日，都符合 SEC 公司檔登記的會計年度（破產重整後的 WOLF 除外）
```sql
SELECT ticker, fiscal_year_end, period_end, 'quarter ' || fiscal_quarter || ', expected ' || expected AS what FROM (SELECT ticker, fiscal_year_end, period_end, fiscal_quarter, expected FROM (
  SELECT c.ticker, c.fiscal_year_end, f.period_end, f.fiscal_quarter,
    (round(((f.period_end - to_date('2000' || replace(c.fiscal_year_end, '-', ''), 'YYYYMMDD')) % 365.25) / 91.3)::int + 3) % 4 + 1 AS expected
  FROM pop.sec_financial f JOIN (SELECT DISTINCT ON (cik) cik, ticker, fiscal_year_end FROM pop.sec_company WHERE fiscal_year_end IS NOT NULL ORDER BY cik, obtained_date DESC) c USING (cik) WHERE f.period_type = 'quarter' AND f.fiscal_quarter IS NOT NULL AND f.period_end > CURRENT_DATE - 400) x
WHERE fiscal_quarter <> expected AND ticker <> 'WOLF' GROUP BY 1, 2, 3, 4, 5) q
UNION ALL SELECT ticker, fiscal_year_end, period_end, 'year end' FROM (SELECT ticker, fiscal_year_end, period_end FROM (SELECT DISTINCT ON (f.cik) c.ticker, c.fiscal_year_end, f.period_end FROM pop.sec_financial f JOIN (SELECT DISTINCT ON (cik) cik, ticker, fiscal_year_end FROM pop.sec_company WHERE fiscal_year_end IS NOT NULL ORDER BY cik, obtained_date DESC) c USING (cik) WHERE f.period_type = 'annual' ORDER BY f.cik, f.period_end DESC) x
WHERE abs(extract(doy FROM period_end) - extract(doy FROM to_date('2025' || replace(fiscal_year_end, '-', ''), 'YYYYMMDD'))) NOT BETWEEN 0 AND 10
  AND abs(extract(doy FROM period_end) - extract(doy FROM to_date('2025' || replace(fiscal_year_end, '-', ''), 'YYYYMMDD'))) < 355) y
```

### C3 completeness — 97% 以上的單季數字有會計季
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE fiscal_quarter IS NULL) AS missing FROM pop.sec_financial WHERE period_type = 'quarter' HAVING count(*) FILTER (WHERE fiscal_quarter IS NULL) > 0.03 * count(*)
```

### C4 validity — 會計年度起點在期末前 80～380 天，會計季是 1～4
```sql
SELECT cik, metric, period_end, fiscal_year_start, fiscal_quarter FROM pop.sec_financial WHERE period_end - fiscal_year_start + 1 NOT BETWEEN 80 AND 380 OR fiscal_quarter NOT BETWEEN 1 AND 4
```

### C5 reasonableness — 毛利等於營收減營業成本（容許 2%），不符的季度少於 3%
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE abs(r - c - g) > 0.02 * abs(r)) AS bad FROM (
  SELECT cik, period_end, unit, max(value) FILTER (WHERE metric = 'revenue') AS r, max(value) FILTER (WHERE metric = 'cost_of_revenue') AS c, max(value) FILTER (WHERE metric = 'gross_profit') AS g
  FROM (SELECT DISTINCT ON (cik, metric, unit, period_start, period_end) * FROM pop.sec_financial WHERE period_type = 'quarter' AND metric IN ('revenue', 'cost_of_revenue', 'gross_profit') ORDER BY cik, metric, unit, period_start, period_end, available_at DESC) v GROUP BY 1, 2, 3) x
WHERE r IS NOT NULL AND c IS NOT NULL AND g IS NOT NULL HAVING count(*) FILTER (WHERE abs(r - c - g) > 0.02 * abs(r)) > 0.03 * count(*)
```

### C6 consistency — 同一時間公布、同一期末的數字，會計年度起點與會計季只有一種
```sql
SELECT cik, available_at, period_end, array_agg(DISTINCT fiscal_quarter) AS quarters, array_agg(DISTINCT fiscal_year_start) AS starts FROM pop.sec_financial WHERE period_type IN ('quarter', 'instant') GROUP BY 1, 2, 3 HAVING count(DISTINCT coalesce(fiscal_quarter, 0)) > 1 OR count(DISTINCT coalesce(fiscal_year_start, '1900-01-01')) > 1
```

### C7 validity — 期間類別和天數相符；單季、年度與時點有曆季或曆年，其他類別沒有；推算值都有算式與來源申報
```sql
SELECT cik, metric, period_type, period_start, period_end, calendar_period, derivation FROM pop.sec_financial
WHERE CASE period_type WHEN 'instant' THEN period_start IS NOT NULL WHEN 'quarter' THEN period_end - period_start + 1 NOT BETWEEN 80 AND 120 WHEN 'ytd_6m' THEN period_end - period_start + 1 NOT BETWEEN 165 AND 200
  WHEN 'ytd_9m' THEN period_end - period_start + 1 NOT BETWEEN 250 AND 290 WHEN 'annual' THEN period_end - period_start + 1 NOT BETWEEN 350 AND 380 WHEN 'trailing_12m' THEN period_end - period_start + 1 NOT BETWEEN 350 AND 380 WHEN 'other' THEN false ELSE true END
  OR (calendar_period IS NULL) <> (period_type NOT IN ('quarter', 'annual', 'instant'))
  OR is_derived <> (derivation IS NOT NULL) OR is_derived <> (derived_from_accession IS NOT NULL) OR derivation NOT IN ('6M - 3M', '9M - 6M', 'FY - 9M')
```

### C8 timeliness — 財報數字的取得日等於那份申報的取得日
```sql
SELECT f.cik, f.accession_number, f.obtained_date, s.obtained_date AS filing_obtained FROM pop.sec_financial f JOIN pop.sec_filing s USING (accession_number) WHERE f.obtained_date IS DISTINCT FROM s.obtained_date
```

## 已知限制
- C1、C2 在 I073 上線前會 FAIL；C4 在 I068 上線前會 FAIL。
- C2 的 WOLF：2025-09-30 破產重整後重新起算，當時的申報看不出是重整還是改會計年度。
- 只查得到最近的會計季是否正確；改過會計年度的公司（VFC、DECK、UAA、SEDG、BBY）歷史上同月份本來就有兩種會計季。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 5／8 PASS，C1、C2、C4 FAIL | [run](../runs/2026-12-30_Q169_r158.md) | 第 158 輪：新題第一次執行。C1、C2 全部是 AMZN → [I073](../issues/I073-trailing-twelve-months-labelled-annual.md)；C4 的 295 列是 [I068](../issues/I068-sec-fiscal-quarter-off-by-days.md)，已合併、待部署，用現在的程式重算是 0 列。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
