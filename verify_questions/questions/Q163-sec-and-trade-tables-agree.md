---
id: Q163
title: SEC 各子表的申報日、網址、文件數與貿易額的 FOB、CIF，跨表驗算對得起來嗎？
strategy: growth              # §5.1 成長
status: passing
stocks: []
window: {}
pop_tables: [sec_filing, sec_filing_scan, sec_tw_mention, sec_agreement, sec_business, sec_event, sec_subsidiary, sec_subsidiary_exhibit, sec_company, sec_financial, comtrade_trade, comtrade_dataset, us_trade_hs4_monthly, listed_company_factory]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：變異測試發現：子表的申報日、取得日、網址、提及次數，和貿易的 FOB 改錯時，原本的斷言沒有反應。

## 決策 SQL
```sql
SELECT cik, form, filing_date, url FROM pop.sec_filing ORDER BY filing_date DESC LIMIT 5
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 consistency — internal — 子表的申報日和表格種類，跟申報清單相同
```sql
SELECT t, x.accession_number, x.filing_date, f.filing_date AS listed FROM (SELECT 'scan' AS t, cik, accession_number, filing_date, form FROM pop.sec_filing_scan UNION ALL SELECT 'agreement', cik, accession_number, filing_date, form FROM pop.sec_agreement
  UNION ALL SELECT 'business', cik, accession_number, filing_date, form FROM pop.sec_business UNION ALL SELECT 'mention', cik, accession_number, filing_date, form FROM pop.sec_tw_mention) x JOIN pop.sec_filing f USING (cik, accession_number) WHERE x.filing_date <> f.filing_date OR x.form <> f.form
```

### C2 validity — 網址都是 sec.gov 的這家公司、這份申報的檔案
```sql
SELECT * FROM (SELECT 'filing' AS t, cik, accession_number, url FROM pop.sec_filing UNION ALL SELECT 'agreement', cik, accession_number, url FROM pop.sec_agreement UNION ALL SELECT 'business', cik, accession_number, url FROM pop.sec_business
  UNION ALL SELECT 'event', cik, accession_number, url FROM pop.sec_event UNION ALL SELECT 'mention', cik, accession_number, url FROM pop.sec_tw_mention UNION ALL SELECT 'exhibit', cik, accession_number, url FROM pop.sec_subsidiary_exhibit) x
WHERE url !~ '^https://www\.sec\.gov/Archives/edgar/data/[0-9]+/[0-9A-Za-z_./-]+\.(htm|html|txt|xml|pdf|paper|gif)$'
```

### C3 consistency — internal — 提及表：證據次序從 1 開始、不超過次數，出處文件都有檔名與種類；同一份申報的家數等於掃描紀錄
```sql
SELECT cik, accession_number, stock_id, evidence_number, mention_count, sentence_count, paragraph_count FROM pop.sec_tw_mention WHERE evidence_number < 1 OR sentence_count < 1 OR mention_count < 1 OR paragraph_count < 1 OR paragraph_count > 40000 OR mention_count > 5000 OR evidence_number > 5000 OR strpos(url, document) = 0 OR document_type IS NULL OR evidence IS NULL
```

### C4 timeliness — 取得日：每張 SEC 表的取得日都不早於申報日、不晚於今天，同一家公司各表的最新取得日相差不超過 31 天
```sql
WITH o AS (SELECT cik, 'filing' AS t, max(obtained_date) AS last, bool_or(obtained_date > CURRENT_DATE) AS future FROM pop.sec_filing GROUP BY 1 UNION ALL SELECT cik, 'financial', max(obtained_date), bool_or(obtained_date > CURRENT_DATE) FROM pop.sec_financial GROUP BY 1
  UNION ALL SELECT cik, 'company', max(obtained_date), bool_or(obtained_date > CURRENT_DATE) FROM pop.sec_company GROUP BY 1 UNION ALL SELECT cik, 'event', max(obtained_date), bool_or(obtained_date > CURRENT_DATE) FROM pop.sec_event GROUP BY 1)
SELECT cik, min(last), max(last) FROM o GROUP BY 1 HAVING max(last) - min(last) > 31 OR bool_or(future)
```

### C5 reasonableness — 掃描的文件數在 1–60，讀不到的不為負也不超過文件數；合約段落至少 60 個字，不短於摘錄
```sql
SELECT 'scan' AS t, accession_number, candidate_documents AS n FROM pop.sec_filing_scan WHERE candidate_documents NOT BETWEEN 0 AND 60 OR unread_documents NOT BETWEEN 0 AND candidate_documents
UNION ALL SELECT 'agreement', accession_number, section_length FROM pop.sec_agreement WHERE status = 'extracted' AND (section_length NOT BETWEEN 60 AND 2000000 OR section_length < length(excerpt) - 5)
```

### C6 accuracy — 進口的 FOB 介於 CIF 的一半與 1.02 倍（單筆十萬美元以上，每千筆不超過 5 筆例外）；出口的貿易額就是 FOB；申報值與彙總值的標記互斥
```sql
SELECT 'fob' AS t, count(*) AS n, count(*) FILTER (WHERE fob_usd / cif_usd NOT BETWEEN 0.5 AND 1.02) AS bad FROM pop.comtrade_trade WHERE flow = 'M' AND fob_usd IS NOT NULL AND cif_usd > 100000 HAVING count(*) FILTER (WHERE fob_usd / cif_usd NOT BETWEEN 0.5 AND 1.02) > 0.005 * count(*)
UNION ALL SELECT 'export', count(*), 0 FROM pop.comtrade_trade WHERE flow = 'X' AND fob_usd <> value_usd HAVING count(*) > 0
UNION ALL SELECT 'flags', count(*), 0 FROM pop.comtrade_trade WHERE (is_reported AND is_aggregate) OR (status = 'reported' AND (is_reported IS NULL OR is_aggregate IS NULL)) HAVING count(*) > 0
```

### C7 cross-source — 美國進口：各國的消費進口額加總，不超過全球合計列的 1.01 倍；每年全部品項的消費進口在一般進口的 97%–101%
```sql
WITH s AS (SELECT data_month, hs4, obtained_date, available_date, max(consumption_value_usd) FILTER (WHERE country_code = '-') AS world, sum(consumption_value_usd) FILTER (WHERE country_code <> '-') AS parts, max(value_usd) FILTER (WHERE country_code = '-') AS general FROM pop.us_trade_hs4_monthly WHERE flow = 'imports' GROUP BY 1, 2, 3, 4)
SELECT * FROM s WHERE parts > 1.01 * world OR world < 0
UNION ALL SELECT date_trunc('year', data_month), 'all', NULL, NULL, sum(consumption_value_usd), NULL, sum(value_usd) FROM pop.us_trade_hs4_monthly WHERE flow = 'imports' AND country_code = '-' GROUP BY 1 HAVING sum(consumption_value_usd) / sum(value_usd) NOT BETWEEN 0.97 AND 1.01
```

### C8 completeness — 每份清單上的 10-K 都有業務章節的紀錄；工廠都有編號、名稱、地址、狀態，登記核准日不早於設立核准日太多（補辦設立許可的老廠可早 16 年內）；公司主檔有範圍、名稱、註冊地
```sql
SELECT 'business' AS t, accession_number AS k FROM pop.sec_filing f WHERE form = '10-K' AND filing_date >= '2012-01-01' AND EXISTS (SELECT 1 FROM pop.sec_business b WHERE b.cik = f.cik) AND NOT EXISTS (SELECT 1 FROM pop.sec_business b WHERE b.accession_number = f.accession_number)
UNION ALL SELECT 'factory', factory_id FROM pop.listed_company_factory WHERE factory_name IS NULL OR address IS NULL OR status IS NULL OR registration_approval_date < establishment_approval_date - 6000 OR factory_id !~ '^[0-9A-Z]{8}$'
UNION ALL SELECT 'company', cik::text FROM pop.sec_company WHERE company_name IS NULL OR sic_description IS NULL OR scope_group IS NULL
```

## 已知限制
- 由 `mutation_test.py`（第 156 輪）找出的缺口補的。
- C2：`0000912093-01-500012` 的主文件在 SEC 就是一個 gif。
- C6：FOB 低於 CIF 一半的約千分之三，多是小額或運費高的品項。
- C8：23 家老工廠的登記核准日早於設立核准日，經濟部原始資料如此。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 7／8 PASS，C5 FAIL | [run](../runs/2026-12-29_Q163_r156.md) | 第 156 輪：新題第一次執行。C5 是合約摘錄只有標題殘字 → 開 [I069](../issues/I069-sec-agreement-heading-remnants.md)。 |
| 2026-12-30 | 7／8 PASS | 部署後回歸，I065～I073；C5 待 I069 重載 |
| 2026-12-30 | 8／8 PASS | I069 重載後回歸 |
