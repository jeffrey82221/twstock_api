---
id: Q140
title: 在決策日 T，供應鏈相關的美國公司簽了哪些重大合約？8-K 事件是否由 Item 代碼判斷、沒有漏件？
strategy: event              # §5.1 事件
status: passing
stocks: []
window: {since: 2004-08-23}
pop_tables: [raw_sec_filing, raw_sec_agreement, sec_filing, sec_event, sec_agreement]
crawl:
  - seed: sec_update_list
    filters: {}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-26
    budget: 220
  - seed: sec_text_update_list
    filters: {}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-26
    budget: 220
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：2026-11-30。列出最近 400 天公開、類別是供應或授權的重大合約，作為台灣供應鏈題材的線索。

**品質目的**：重大合約由公司申報的 Item 代碼決定，不是用關鍵字猜；讀不到內容的要標出來，不可當成沒有合約；合約生效日（`event_date`）早於公開日，只能用 `available_date`。

## 決策 SQL
```sql
SELECT a.available_at, c.ticker, a.agreement_type, a.agreement_term, left(a.excerpt, 160) AS excerpt, a.url
FROM pop.sec_agreement a JOIN pop.sec_company c ON c.cik = a.cik
WHERE a.available_date <= DATE '2026-11-30' AND a.available_date > DATE '2026-11-30' - 400 AND a.agreement_type IN ('supply', 'license')
ORDER BY 1 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每份帶 1.01 的 8-K 都有合約列，反之亦然
```sql
SELECT coalesce(e.cik, a.cik) AS cik, coalesce(e.accession_number, a.accession_number) AS accession_number, e.item_code, a.status
FROM (SELECT * FROM pop.sec_event WHERE item_code = '1.01') e
FULL JOIN pop.sec_agreement a ON a.cik = e.cik AND a.accession_number = e.accession_number
WHERE e.cik IS NULL OR a.cik IS NULL
```

### C2 completeness — 每份 8-K 至少有一個事件
```sql
SELECT cik, accession_number, filing_date FROM pop.sec_filing f WHERE form LIKE '8-K%'
  AND NOT EXISTS (SELECT 1 FROM pop.sec_event e WHERE e.cik = f.cik AND e.accession_number = f.accession_number)
```

### C3 uniqueness — 兩張表的主鍵不重複
```sql
SELECT 'event' AS t, cik, accession_number, item_code FROM pop.sec_event GROUP BY 2, 3, 4 HAVING count(*) > 1
UNION ALL
SELECT 'agreement', cik, accession_number, NULL FROM pop.sec_agreement GROUP BY 2, 3 HAVING count(*) > 1
```

### C4 validity — 代碼都有名稱，新舊制在 2004-08-23 切開
```sql
SELECT cik, accession_number, item_code, item_scheme, filing_date FROM pop.sec_event
WHERE item_name IS NULL OR (item_scheme = 'since_2004') <> (filing_date >= DATE '2004-08-23')
```

### C5 point-in-time — 事件與合約的可得時間等於所屬申報的可得時間
```sql
SELECT f.cik, f.accession_number, f.available_at, x.available_at AS other
FROM (SELECT DISTINCT cik, accession_number, available_at FROM pop.sec_event
      UNION SELECT cik, accession_number, available_at FROM pop.sec_agreement) x
LEFT JOIN pop.sec_filing f ON f.cik = x.cik AND f.accession_number = x.accession_number
WHERE f.available_at IS DISTINCT FROM x.available_at
```

### C6 validity — 有內容才有摘要；沒有下載失敗的列；類別一定有據以分類的原文
```sql
SELECT cik, accession_number, status, agreement_type FROM pop.sec_agreement
WHERE (excerpt IS NULL) <> (status IN ('not_found', 'no_document')) OR status = 'download_failed'
   OR (agreement_type IS NULL) <> (agreement_term IS NULL) OR strpos(lower(url), 'sec.gov') = 0
```

### C7 completeness — 切不出段落的不超過 2%
```sql
SELECT count(*) FILTER (WHERE status IN ('not_found', 'no_document')) AS missing, count(*) AS total FROM pop.sec_agreement
HAVING count(*) FILTER (WHERE status IN ('not_found', 'no_document')) > 0.02 * count(*)
```

### C8 accuracy — 開發時由 AI 讀過段落的合約，日期與類別正確
```sql
SELECT v.* FROM (VALUES
  (2488, DATE '2020-10-27', DATE '2020-10-27', 'merger'), (2488, DATE '2019-01-29', DATE '2019-01-30', 'supply'),
  (2488, DATE '2009-11-17', DATE '2009-11-18', 'license'), (50863, DATE '2008-03-31', DATE '2008-03-31', 'supply'),
  (2488, DATE '2022-02-14', DATE '2022-02-14', 'financing')) AS v(cik, filing_date, available_date, agreement_type)
WHERE NOT EXISTS (SELECT 1 FROM pop.sec_agreement a
                  WHERE (a.cik, a.filing_date, a.available_date, a.agreement_type) = (v.cik, v.filing_date, v.available_date, v.agreement_type))
```

## 已知限制
- 摘要是 Item 1.01 段落的開頭，不是合約全文；全文通常在附件或下一份季報。
- `agreement_type` 取段落裡最先出現的合約名稱，一份 8-K 有多份合約時只反映第一份。
- 公司認為不重大、或屬於一般業務的供貨合約不會申報 1.01，沒有列不代表沒有簽約。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | C1–C8 皆 0 列（PASS） | — | 拋棄式 Postgres（pg_ivm）加分支 API；共用資料庫部署後再正式跑 |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q140_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-30 | 8／8 PASS | I069 重載後回歸 |
