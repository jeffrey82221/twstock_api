---
id: Q146
title: 在決策日 T，能讀到的最新 10-K 業務說明（Item 1）是哪一份？沒切出來的有沒有標明原因？
strategy: value              # §5.2 基本面
status: passing
stocks: []
window: {since: 1994-01-01}
pop_tables: [raw_sec_filing, raw_sec_business, sec_company, sec_filing, sec_business]
crawl:
  - seed: sec_update_list
    filters: {}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-26
    budget: 220
  - seed: sec_annual_update_list
    filters: {}
    order_by: ["obtained_date", "cik"]
    since: 2026-12-27
    budget: 220
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：2026-11-30。讀每家公司在 T 之前公開的最新一份年報業務說明，用來了解產品、客戶與供應來源。

**品質目的**：沒切出來的要寫明原因，不可留成空白；修正申報不可蓋掉原本的版本；內容必須是 Item 1，不能多切到風險因素，也不能只切到目錄。

## 決策 SQL
```sql
SELECT DISTINCT ON (b.cik) c.ticker, b.form, b.report_date, b.available_date, b.status, b.text_length, left(b.business_text, 200) AS opening, b.url
FROM pop.sec_business b JOIN pop.sec_company c ON c.cik = b.cik
WHERE b.available_date <= DATE '2026-11-30' AND b.form NOT LIKE '%/A'
ORDER BY b.cik, b.available_at DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每份 10-K 都有一列，反之亦然
```sql
SELECT coalesce(f.cik, b.cik) AS cik, coalesce(f.accession_number, b.accession_number) AS accession_number, b.status
FROM (SELECT * FROM pop.sec_filing WHERE form ~ '^10-K(405|T|T405)?(/A)?$') f
FULL JOIN pop.sec_business b ON b.cik = f.cik AND b.accession_number = f.accession_number
WHERE f.cik IS NULL OR b.cik IS NULL
```

### C2 validity — 有切出來才有內文，沒切出來一定有原因
```sql
SELECT cik, accession_number, status, text_length FROM pop.sec_business
WHERE status IS NULL OR (status IN ('extracted', 'combined')) <> (business_text IS NOT NULL)
   OR (business_text IS NOT NULL AND length(business_text) <> text_length) OR status = 'download_failed'
```

### C3 uniqueness — 主鍵不重複
```sql
SELECT cik, accession_number, count(*) FROM pop.sec_business GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 point-in-time — 可得時間等於所屬申報，不早於 SEC 收件，也不早於會計年度結束
```sql
SELECT b.cik, b.accession_number, b.available_at, f.available_at AS filing_available, b.report_date
FROM pop.sec_business b LEFT JOIN pop.sec_filing f ON f.cik = b.cik AND f.accession_number = b.accession_number
WHERE b.available_at IS DISTINCT FROM f.available_at OR b.available_date < b.filing_date OR b.available_date < b.report_date
```

### C5 validity — 長度合理，後面接的是另一個 Item 的標題
```sql
SELECT cik, accession_number, status, text_length, next_heading FROM pop.sec_business
WHERE business_text IS NOT NULL AND (text_length NOT BETWEEN 1500 AND 1000000 OR next_heading IS NULL OR next_heading !~* 'item|part|risk factors|properties')
```

### C6 completeness — 原始申報切出的比例至少 97%
```sql
SELECT count(*) FILTER (WHERE business_text IS NOT NULL) AS extracted, count(*) AS total FROM pop.sec_business WHERE form NOT LIKE '%/A'
HAVING count(*) FILTER (WHERE business_text IS NOT NULL) < 0.97 * count(*)
```

### C7 point-in-time — 修正申報自成一列，原本的版本還在
```sql
SELECT a.cik, a.accession_number, a.report_date FROM pop.sec_filing a
WHERE a.form LIKE '10-K%/A' AND NOT EXISTS (SELECT 1 FROM pop.sec_business b WHERE b.cik = a.cik AND b.accession_number = a.accession_number AND b.form = a.form)
```

## 已知限制
- Intel 2018 年起的 10-K 只有對照索引，沒有連續的 Item 1，標為 `index_only`；內容在年報其他章節，要到 `url` 讀原文。
- 修正申報多半只改部分章節，常是 `not_found`，要讀原本的那份。`combined` 是 Item 1 和 Item 2 合寫，內文含不動產段落。
- 內文是從 HTML 取出的純文字，表格會攤平成一行一列，圖片裡的內容沒有。
- 4 份申報（3 份 10-K/A、1995 年思科 10-K）在 SEC 的期間結束日填的是申報日當天，`report_date` 照原樣保留；可得日不受影響。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | 試跑 | — | 出題（未部署共享 DB）：同 Q145 的測試資料庫，5,236 列。決策 SQL 202 列；C1–C7 全部 0 違規。C4 的條件同 Q145 一起調整 |
| 2026-12-29 | 7／7 PASS | [run](../runs/2026-12-29_Q146_r150.md) | 第 150 輪第一次正式執行 |
