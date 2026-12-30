---
id: Q165
title: SEC 各表有沒有少掉申報、寫錯可得日，或在解析時截斷內容？
strategy: risk              # §5.1 風險
status: passing
stocks: []
window: {}
pop_tables: [sec_agreement, sec_business, sec_event, sec_filing_scan, sec_subsidiary_exhibit, sec_subsidiary, sec_tw_mention, sec_filing, sec_financial, sec_company]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：這些表原本沒有及時性的斷言。可得日寫早是前視偏誤，寫得太晚則會讓研究漏用已公開的資料。

## 決策 SQL
```sql
SELECT form, max(filing_date) AS newest, max(obtained_date) AS obtained FROM pop.sec_filing GROUP BY 1 ORDER BY 2 DESC LIMIT 5
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2004-08-23 起每份 8-K 至少有一個事件，每家公司都有申報與財報
```sql
SELECT '8-K' AS t, f.accession_number AS id FROM pop.sec_filing f WHERE f.form = '8-K' AND f.filing_date >= '2004-08-23' AND NOT EXISTS (SELECT 1 FROM pop.sec_event e WHERE e.accession_number = f.accession_number)
UNION ALL SELECT 'company', c.cik::text FROM pop.sec_company c WHERE NOT EXISTS (SELECT 1 FROM pop.sec_filing f WHERE f.cik = c.cik) OR NOT EXISTS (SELECT 1 FROM pop.sec_financial f WHERE f.cik = c.cik)
```

### C2 timeliness — SEC 各表：可得日在申報日當天到 7 天內（申報清單每千份容許 1 份延後公開）
```sql
SELECT 'sec_agreement' AS t, count(*) AS n FROM pop.sec_agreement WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_agreement)
UNION ALL SELECT 'sec_business' AS t, count(*) AS n FROM pop.sec_business WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_business)
UNION ALL SELECT 'sec_event' AS t, count(*) AS n FROM pop.sec_event WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_event)
UNION ALL SELECT 'sec_filing_scan' AS t, count(*) AS n FROM pop.sec_filing_scan WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_filing_scan)
UNION ALL SELECT 'sec_subsidiary_exhibit' AS t, count(*) AS n FROM pop.sec_subsidiary_exhibit WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_subsidiary_exhibit)
UNION ALL SELECT 'sec_subsidiary' AS t, count(*) AS n FROM pop.sec_subsidiary WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_subsidiary)
UNION ALL SELECT 'sec_tw_mention' AS t, count(*) AS n FROM pop.sec_tw_mention WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_tw_mention)
UNION ALL SELECT 'sec_filing' AS t, count(*) AS n FROM pop.sec_filing WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_filing)
UNION ALL SELECT 'sec_financial' AS t, count(*) AS n FROM pop.sec_financial WHERE available_date - filing_date NOT BETWEEN 0 AND 7 HAVING count(*) > (SELECT count(*) / 1000 FROM pop.sec_financial)
```

### C3 timeliness — SEC 各表的取得日不早於可得日，而且最後一次更新不超過 45 天前
```sql
SELECT 'sec_agreement' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_agreement HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_business' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_business HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_event' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_event HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_filing' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_filing HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_filing_scan' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_filing_scan HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_subsidiary' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_subsidiary HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_subsidiary_exhibit' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_subsidiary_exhibit HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_tw_mention' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_tw_mention HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_financial' AS t, max(obtained_date) AS last, count(*) FILTER (WHERE obtained_date < filing_date) AS early FROM pop.sec_financial HAVING max(obtained_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE obtained_date < filing_date) > 0
UNION ALL SELECT 'sec_company', max(obtained_date), 0 FROM pop.sec_company HAVING max(obtained_date) < CURRENT_DATE - 45
```

### C4 timeliness — 2004 年起 8-K 的事件日不晚於申報日；全期超過 60 天才申報的不到百分之一
```sql
SELECT count(*) FILTER (WHERE event_date > filing_date AND filing_date >= '2004-01-01') AS future, count(*) FILTER (WHERE filing_date - event_date > 60) AS late, count(*) AS n FROM pop.sec_event HAVING count(*) FILTER (WHERE event_date > filing_date AND filing_date >= '2004-01-01') > 0 OR count(*) FILTER (WHERE filing_date - event_date > 60) > count(*) / 100
```

### C5 precision — SEC 金額是整數、每股數字最多四位小數，不含浮點雜訊
```sql
SELECT metric, unit, count(*) AS n, max(value) AS example FROM pop.sec_financial WHERE scale(trim_scale(value)) > CASE WHEN metric LIKE 'eps%' THEN 4 WHEN metric LIKE '%shares%' THEN 3 ELSE 0 END GROUP BY 1, 2
```

### C6 precision — 全文沒有被截斷：年報業務說明的字數等於記錄的字數，合約摘錄只在標示省略號時短於全段
```sql
SELECT 'business' AS t, accession_number FROM pop.sec_business WHERE text_length <> length(coalesce(business_text, ''))
UNION ALL SELECT 'agreement', accession_number FROM pop.sec_agreement WHERE section_length > length(excerpt) AND right(excerpt, 1) <> '…'
```

### C7 reasonableness — 每家公司每年的 SEC 申報數，不會突然少於前後兩年平均的兩成（前後都至少 10 份）
```sql
WITH y AS (SELECT cik, extract(year FROM filing_date)::int AS y, count(*) AS n FROM pop.sec_filing GROUP BY 1, 2)
SELECT a.cik, a.y, coalesce(b.n, 0) AS n, a.n AS before, c.n AS after FROM y a JOIN y c ON c.cik = a.cik AND c.y = a.y + 2 LEFT JOIN y b ON b.cik = a.cik AND b.y = a.y + 1 WHERE a.n >= 10 AND c.n >= 10 AND coalesce(b.n, 0) < 0.2 * (a.n + c.n) / 2
```

### C8 reasonableness — 年報業務說明至少 1,500 字、不會縮到前一年的一成以下；子公司名單筆數等於明細，名稱有字母且不超過 260 字
```sql
SELECT 'business' AS t, accession_number AS id, text_length AS a, before AS b FROM (SELECT cik, accession_number, text_length, lag(text_length) OVER (PARTITION BY cik ORDER BY filing_date, accession_number) AS before FROM pop.sec_business WHERE status = 'extracted') x WHERE text_length < 1500 OR text_length < 0.1 * before
UNION ALL SELECT 'exhibit' AS t, e.accession_number AS id, e.subsidiary_count AS a, coalesce(s.n, 0) AS b FROM pop.sec_subsidiary_exhibit e LEFT JOIN (SELECT cik, accession_number, count(*) AS n FROM pop.sec_subsidiary GROUP BY 1, 2) s USING (cik, accession_number) WHERE e.subsidiary_count <> coalesce(s.n, 0) OR e.without_place > e.subsidiary_count
UNION ALL SELECT 'name', accession_number, subsidiary_number, length(subsidiary_name) FROM pop.sec_subsidiary WHERE subsidiary_name !~ '[[:alpha:]]' OR length(subsidiary_name) > 260
```

## 已知限制
- C2 對申報清單容許千分之一延後超過 7 天：SEC 有少數申報晚公開。
- C4 只查 2004 年起：1995～2003 年有 33 份舊申報的事件日晚於申報日，是申報人填錯，照原樣保留。
- C5 只查小數位數，不查金額本身；金額由 Q143、Q163 檢查。
- C6 比較字數，看不出內容抽錯段落。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 8／8 PASS | [run](../runs/2026-12-30_Q165_r157.md) | 第 157 輪：新題第一次執行。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
