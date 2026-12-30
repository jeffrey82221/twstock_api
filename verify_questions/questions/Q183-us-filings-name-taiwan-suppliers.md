---
id: Q183
title: 美國大廠的年報點名了哪些台灣供應商？名單抓得完整、沒有認錯嗎？
strategy: 事件
status: passing
stocks: []
window: {}
pop_tables: [sec_filing, sec_filing_scan, sec_tw_mention, sec_business]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：美國公司年報公布後的下一個交易日。

**決策規則**：年報在業務說明裡點名、而且關係是供應商，才列為受惠股。沒有掃描到的年報不能當成「沒有提到」。

## 決策 SQL
```sql
SELECT m.stock_id, m.company_name, count(DISTINCT m.cik) AS customers FROM pop.sec_tw_mention m WHERE m.form = '10-K' AND m.relation = 'supplier' AND m.filing_date >= DATE '2026-01-01' GROUP BY 1, 2 ORDER BY 3 DESC, 1 LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2003 年起的每一份 10-K、20-F 都掃描過
```sql
SELECT f.cik, f.accession_number, f.form, f.filing_date FROM pop.sec_filing f WHERE f.form IN ('10-K', '20-F') AND f.filing_date >= DATE '2003-01-01' AND NOT EXISTS (SELECT 1 FROM pop.sec_filing_scan s WHERE s.cik = f.cik AND s.accession_number = f.accession_number)
```

### C2 accuracy — NVIDIA 2026 年 10-K 原文點名的台灣公司只有台積電、鴻海、緯創，掃描結果也是這三家
```sql
-- 出處：https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm，Item 1 Manufacturing，讀取於 2026-12-31
WITH golden(stock_id) AS (VALUES ('2330'), ('2317'), ('3231')),
got AS (SELECT DISTINCT stock_id FROM pop.sec_tw_mention WHERE accession_number = '0001045810-26-000021'),
n AS (SELECT max(companies_named) AS named FROM pop.sec_filing_scan WHERE accession_number = '0001045810-26-000021')
SELECT g.stock_id AS expected, t.stock_id AS found, n.named FROM golden g FULL JOIN got t USING (stock_id) CROSS JOIN n WHERE g.stock_id IS NULL OR t.stock_id IS NULL OR n.named IS DISTINCT FROM 3
```

可比對列數：
```sql
SELECT count(DISTINCT stock_id) AS comparable FROM pop.sec_tw_mention WHERE accession_number = '0001045810-26-000021'
```

### C3 accuracy — NVIDIA 2026 年 10-K 的業務說明，開頭、代工廠那一句和下一章的標題都和原文相同
```sql
-- 出處：同 C2 的原文，讀取於 2026-12-31
WITH golden(n, phrase) AS (VALUES (1, 'NVIDIA pioneered accelerated computing'), (2, 'contract manufacturers such as Hon Hai Precision Industry Co., Ltd., Wistron Corporation, and Fabrinet'))
SELECT g.n, g.phrase, b.status, b.next_heading FROM golden g LEFT JOIN pop.sec_business b ON b.accession_number = '0001045810-26-000021' WHERE b.business_text IS NULL OR position(g.phrase IN b.business_text) = 0 OR b.next_heading NOT LIKE 'Item 1A%'
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.sec_business WHERE accession_number = '0001045810-26-000021' AND business_text IS NOT NULL
```

### C4 point-in-time — 掃描結果的可用時間等於那份申報的可用時間，也不早於申報日
```sql
SELECT s.cik, s.accession_number, s.available_at, f.available_at AS filing_available_at FROM pop.sec_filing_scan s JOIN pop.sec_filing f USING (cik, accession_number) WHERE s.available_at IS DISTINCT FROM f.available_at OR s.available_date IS DISTINCT FROM f.available_date OR s.available_date < s.filing_date
```

### C5 precision — 2003 年起的申報時間精確到秒（整分的每年不超過 5%），才分得出盤中或盤後
```sql
SELECT extract(year FROM filing_date)::int AS y, count(*) AS n, count(*) FILTER (WHERE extract(second FROM available_at) = 0) AS whole_minute FROM pop.sec_filing WHERE filing_date >= DATE '2003-01-01' AND available_basis = 'acceptance' GROUP BY 1 HAVING count(*) FILTER (WHERE extract(second FROM available_at) = 0) > 0.05 * count(*)
```

### C6 precision — 掃描紀錄的時間同樣精確到秒
```sql
SELECT extract(year FROM filing_date)::int AS y, count(*) AS n FROM pop.sec_filing_scan WHERE filing_date >= DATE '2003-01-01' AND available_basis = 'acceptance' GROUP BY 1 HAVING count(*) FILTER (WHERE extract(second FROM available_at) = 0) > 0.05 * count(*)
```

### C7 precision — 每一筆點名都指到一個段落，附上的原文在 400 字內而且真的有那個名稱
```sql
SELECT cik, accession_number, stock_id, evidence_number, length(evidence) AS len FROM pop.sec_tw_mention WHERE paragraph_number IS NULL OR paragraph_number NOT BETWEEN 1 AND paragraph_count OR length(evidence) > 400 OR position(lower(matched_text) IN lower(evidence)) = 0
```

### C8 reasonableness — 2003 年起，每年在年報裡被最多份點名的台灣公司都有台積電
```sql
WITH n AS (SELECT extract(year FROM filing_date)::int AS y, stock_id, count(DISTINCT accession_number) AS n FROM pop.sec_tw_mention WHERE form IN ('10-K', '20-F') AND filing_date >= DATE '2003-01-01' GROUP BY 1, 2), r AS (SELECT *, rank() OVER (PARTITION BY y ORDER BY n DESC) AS place FROM n) SELECT y, stock_id, n, place FROM r WHERE stock_id = '2330' AND place > 1 UNION ALL SELECT g.y, '2330', 0, NULL FROM generate_series(2003, 2026) AS g(y) WHERE NOT EXISTS (SELECT 1 FROM n WHERE n.y = g.y AND n.stock_id = '2330')
```

## 已知限制
- 2002 年以前的申報只有日期，沒有時間，所以 C5、C6 從 2003 年開始。純屬巧合時整分的約占 1.7%，實際最高的年份是 3.1%（有些公司排定整點送出），所以門檻訂 5%。
- C2、C3 只驗一份年報。其他年報的點名靠 C7（原文真的有那個名稱）。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q183_r161.md) | 第 161 輪：新題第一次執行 |
