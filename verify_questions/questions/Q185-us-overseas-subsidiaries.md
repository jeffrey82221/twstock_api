---
id: Q185
title: 美國大廠的子公司設在哪些國家？關稅或出口管制時，哪些公司受影響？
strategy: 事件
status: passing
stocks: []
window: {}
pop_tables: [sec_subsidiary, sec_subsidiary_exhibit, sec_company]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：年報公布後的下一個交易日。

**決策規則**：只比較有讀完整份附件的公司。沒有附件或只讀到一部分的，列為資料不足。

## 決策 SQL
```sql
WITH e AS (SELECT DISTINCT ON (cik) cik, accession_number, filing_date, status, subsidiary_count FROM pop.sec_subsidiary_exhibit ORDER BY cik, filing_date DESC) SELECT c.ticker, e.filing_date, CASE WHEN e.status = 'extracted' THEN 'ok' ELSE '資料不足' END AS data_status, e.subsidiary_count, count(s.country) FILTER (WHERE s.country IN ('CN', 'HK', 'China', 'Hong Kong')) AS in_china FROM e JOIN pop.sec_company c USING (cik) LEFT JOIN pop.sec_subsidiary s USING (cik, accession_number) GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC, 1 LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2003 年起的每一份 10-K 都有子公司附件的處理結果
```sql
SELECT f.cik, f.accession_number, f.filing_date FROM pop.sec_filing f WHERE f.form = '10-K' AND f.filing_date >= DATE '2003-01-01' AND NOT EXISTS (SELECT 1 FROM pop.sec_subsidiary_exhibit e WHERE e.cik = f.cik AND e.accession_number = f.accession_number)
```

### C2 accuracy — NVIDIA、Apple、Microsoft 2026 年附件 21 的子公司家數和原文相同
```sql
-- 出處：SEC EDGAR 各申報的 Exhibit 21 原文（subsidiariesofregistrantfy.htm、a10-kexhibit21109262026.htm、msft-ex21.htm），人工數，讀取於 2026-12-31
WITH golden(accession_number, n) AS (VALUES ('0001045810-26-000021', 3), ('0000320193-26-000026', 20), ('0001193125-26-323660', 8))
SELECT g.accession_number, g.n, e.subsidiary_count, e.without_place FROM golden g LEFT JOIN pop.sec_subsidiary_exhibit e USING (accession_number) WHERE e.subsidiary_count IS DISTINCT FROM g.n OR e.without_place <> 0 OR e.partial_list IS NULL
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.sec_subsidiary_exhibit WHERE accession_number IN ('0001045810-26-000021', '0000320193-26-000026', '0001193125-26-323660')
```

### C3 point-in-time — 子公司名單的可用日不早於申報日，報告期末也不晚於申報日
```sql
SELECT cik, accession_number, filing_date, report_date, available_date FROM pop.sec_subsidiary WHERE available_date < filing_date OR available_at::date < filing_date OR report_date > filing_date GROUP BY 1, 2, 3, 4, 5
```

### C4 precision — 每年至少 90% 的子公司有註冊地，才能按國家比較
```sql
SELECT extract(year FROM filing_date)::int AS y, sum(subsidiary_count) AS n, sum(without_place) AS without_place FROM pop.sec_subsidiary_exhibit WHERE filing_date >= DATE '2003-01-01' GROUP BY 1 HAVING sum(without_place) > 0.10 * sum(subsidiary_count)
```

### C5 point-in-time — 舊公司名稱的停用日不晚於取得日，不會提前知道改名
```sql
SELECT c.cik, c.ticker, n->>'name' AS name, n->>'from' AS f, n->>'to' AS t FROM pop.sec_company c CROSS JOIN LATERAL jsonb_array_elements(c.former_names) AS n WHERE (n->>'to')::date > c.obtained_date
```

### C6 precision — 產業代碼細到四碼，只到大類（後兩碼是 00）的公司不超過 5%
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE sic ~ '00$') AS broad FROM pop.sec_company HAVING count(*) FILTER (WHERE sic ~ '00$') > 0.05 * count(*) OR count(*) FILTER (WHERE sic !~ '^[0-9]{4}$' OR sic IS NULL) > 0
```

### C7 reasonableness — 會計年度結束日離月底不超過 7 天（52／53 週制也是如此）
```sql
WITH d AS (SELECT ticker, fiscal_year_end, to_date('2025' || fiscal_year_end, 'YYYYMMDD') AS d FROM pop.sec_company WHERE fiscal_year_end ~ '^[0-9]{4}$') SELECT ticker, fiscal_year_end FROM d WHERE least((date_trunc('month', d) + INTERVAL '1 month - 1 day')::date - d, d - (date_trunc('month', d) - INTERVAL '1 day')::date) > 7
```

### C8 validity — 公司主檔的文字欄位沒有網頁標籤
```sql
SELECT ticker, filer_category, company_name FROM pop.sec_company WHERE concat_ws(' ', company_name, filer_category, sic_description, state_of_incorporation) ~ '<[a-zA-Z/]'
```

## 已知限制
- 依 SEC 規定，公司可以省略不重要的子公司，所以家數是「揭露的」家數。
- V.F. 公司一個舊名稱的起日比迄日晚一個月，是 SEC 原始資料就這樣寫，不影響 C5。
- C1 只看 10-K：20-F 的子公司附件編號不同，目前不擷取。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 7／8 PASS，C8 FAIL | [run](../runs/2026-12-31_Q185_r161.md) | 第 161 輪：新題第一次執行；I078 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q185_r162.md) | 第 162 輪：I078 部署後通過 |
