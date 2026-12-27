---
id: Q145
title: 在決策日 T，哪些美國供應鏈公司在台灣設有子公司或分公司？查不到時，是「名單裡沒有」還是「沒有附名單」？
strategy: event              # §5.1 事件
status: draft
stocks: []
window: {since: 1994-01-01}
pop_tables: [raw_sec_filing, raw_sec_subsidiary, sec_company, sec_filing, sec_subsidiary_exhibit, sec_subsidiary]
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
last_run: null
---

## 決策情境
決策時點 T：2026-11-30。取每家公司在 T 之前公開、最新一份附有可讀 Exhibit 21 的 10-K，列出註冊地是台灣的公司。

**品質目的**：「有名單、名單裡沒有台灣」和「沒有附名單」「讀不出來」要分得開；修正申報不可取代原本的版本；會計年度結束日（`report_date`）早於公開日，只能用 `available_date`。

## 決策 SQL
```sql
WITH latest AS (
  SELECT DISTINCT ON (cik) cik, accession_number, available_date, partial_list FROM pop.sec_subsidiary_exhibit
  WHERE available_date <= DATE '2026-11-30' AND status = 'extracted' AND form NOT LIKE '%/A'
  ORDER BY cik, available_at DESC)
SELECT l.cik, l.available_date, l.partial_list, s.subsidiary_name, s.place_text
FROM latest l JOIN pop.sec_subsidiary s ON s.cik = l.cik AND s.accession_number = l.accession_number
WHERE s.country = 'Taiwan' ORDER BY 1, 4
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每份 10-K 都有一列（沒有附名單的也有），反之亦然
```sql
SELECT coalesce(f.cik, x.cik) AS cik, coalesce(f.accession_number, x.accession_number) AS accession_number, x.status
FROM (SELECT * FROM pop.sec_filing WHERE form ~ '^10-K(405|T|T405)?(/A)?$') f
FULL JOIN pop.sec_subsidiary_exhibit x ON x.cik = f.cik AND x.accession_number = f.accession_number
WHERE f.cik IS NULL OR x.cik IS NULL
```

### C2 validity — 筆數與名單一致；沒有名單就要有原因，不可有名稱
```sql
SELECT x.cik, x.accession_number, x.status, x.subsidiary_count, count(s.subsidiary_number) AS listed, count(s.subsidiary_name) FILTER (WHERE s.place IS NULL) AS unplaced
FROM pop.sec_subsidiary_exhibit x LEFT JOIN pop.sec_subsidiary s ON s.cik = x.cik AND s.accession_number = x.accession_number
GROUP BY 1, 2, 3, 4, x.without_place
HAVING count(s.subsidiary_number) <> x.subsidiary_count OR count(s.subsidiary_name) FILTER (WHERE s.place IS NULL) <> x.without_place
    OR (x.status IN ('extracted', 'partly_read')) <> (count(s.subsidiary_number) > 0) OR x.status IS NULL
```

### C3 uniqueness — 主鍵不重複，序號連續
```sql
SELECT cik, accession_number, count(*) AS n, max(subsidiary_number) AS last FROM pop.sec_subsidiary
GROUP BY 1, 2 HAVING count(*) <> count(DISTINCT subsidiary_number) OR count(*) <> max(subsidiary_number)
```

### C4 point-in-time — 可得時間等於所屬申報，不早於 SEC 收件，也不早於會計年度結束
```sql
SELECT x.cik, x.accession_number, x.available_at, f.available_at AS filing_available, x.report_date
FROM pop.sec_subsidiary_exhibit x LEFT JOIN pop.sec_filing f ON f.cik = x.cik AND f.accession_number = x.accession_number
WHERE x.available_at IS DISTINCT FROM f.available_at OR x.available_date < x.filing_date OR x.available_date <= x.report_date
```

### C5 validity — 名稱、註冊地、國家的內容合理
```sql
SELECT cik, accession_number, subsidiary_number, subsidiary_name, place, country FROM pop.sec_subsidiary
WHERE subsidiary_name IS NULL OR length(subsidiary_name) NOT BETWEEN 2 AND 400 OR (country IS NOT NULL AND place IS NULL)
   OR (place IS NOT NULL AND place_text IS NULL) OR (place IS NOT NULL AND country IS NULL AND place <> 'Georgia')
```

### C6 completeness — 有附名單卻讀不出來或只讀一部分的，不超過 3%；沒有下載失敗的
```sql
SELECT count(*) FILTER (WHERE status IN ('no_names', 'partly_read')) AS unread, count(*) FILTER (WHERE status IN ('download_failed', 'no_document')) AS failed, count(*) AS total
FROM pop.sec_subsidiary_exhibit WHERE status <> 'no_exhibit'
HAVING count(*) FILTER (WHERE status IN ('no_names', 'partly_read')) > 0.03 * count(*) OR count(*) FILTER (WHERE status IN ('download_failed', 'no_document')) > 0
```

### C7 validity — 讀出的名單，認不出註冊地的不超過 5%
```sql
SELECT count(*) FILTER (WHERE place IS NULL) AS unplaced, count(*) AS total FROM pop.sec_subsidiary
HAVING count(*) FILTER (WHERE place IS NULL) > 0.05 * count(*)
```
@@C8@@
## 已知限制
- SEC 只要求列「重要」子公司，也允許省略；`partial_list = true` 是附件自己寫明的，`false` 不代表名單完整。沒有列不代表沒有台灣據點。
- 註冊地照原文。有申報人把中國寫成 Republic of China，會被歸為台灣，請對照 `place_text` 與名稱；有些附件只寫名稱、不寫註冊地，這時 `country` 是 NULL，名稱裡有 Taiwan 也不會被 `country` 篩到。
- 名單是會計年度結束時的狀態；子公司的註冊地不等於營運地點。交 20-F 的外國公司沒有 10-K，不在這張表。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
