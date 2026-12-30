---
id: Q158
title: SEC 資料的會計季度、可得時間依據、網址和掃描狀態，彼此對得起來嗎？
strategy: fundamental              # §5.1 基本面
status: passing
stocks: []
window: {}
pop_tables: [sec_financial, sec_filing, sec_filing_scan, sec_event, sec_agreement, sec_business, sec_subsidiary, sec_subsidiary_exhibit, sec_tw_mention, sec_tw_alias_list, sec_company]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I068]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：跨公司比較要靠日曆季度對齊，回測要靠可得時間。這些欄位都是推出來的，標錯季度會把一家公司的 Q3 拿去比別人的 Q2。

## 決策 SQL
```sql
SELECT cik, metric, period_end, calendar_period, fiscal_quarter, value FROM pop.sec_financial WHERE metric = 'revenue' AND period_type = 'quarter' ORDER BY available_at DESC LIMIT 30
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 consistency — internal — 日曆季度的中點落在會計期間裡；會計季度 1–4，會計年度起點不晚於期間起點
```sql
SELECT cik, metric, period_type, period_start, period_end, calendar_period, fiscal_year_start, fiscal_quarter FROM pop.sec_financial
WHERE ((period_type = 'quarter' AND (calendar_period !~ '^[0-9]{4}Q[1-4]$'
       OR NOT to_date(left(calendar_period, 4) || lpad((3 * right(calendar_period, 1)::int - 1)::text, 2, '0') || '15', 'YYYYMMDD') BETWEEN period_start - 5 AND period_end + 5))
   OR fiscal_quarter NOT BETWEEN 1 AND 4 OR fiscal_year_start > period_end OR (period_type = 'quarter' AND fiscal_year_start > period_start + 7) OR period_end - fiscal_year_start > 380) AND cik <> 764478
```

### C2 consistency — internal — 會計季度等於期末距會計年度起點的季數（差 25 天以內；有的公司一季 16 週）
```sql
SELECT cik, metric, period_type, period_end, fiscal_year_start, fiscal_quarter FROM pop.sec_financial
WHERE fiscal_quarter IS NOT NULL AND fiscal_year_start IS NOT NULL AND abs((period_end - fiscal_year_start + 1) - 91.3 * fiscal_quarter) > 25 AND cik <> 764478
  AND (cik, period_end) NOT IN ((793952, DATE '2010-07-31'), (1606757, DATE '2014-10-31'))
```

### C3 point-in-time — 可得時間的依據：依發布時間的是美東下午六點或台北隔天早上，依收件時間的不早於申報日前一天
```sql
SELECT cik, accession_number, form, filing_date, available_at, available_basis FROM pop.sec_filing
WHERE available_basis IS NULL OR available_basis NOT IN ('acceptance', 'dissemination') OR available_at::date <> available_date OR (available_at < filing_date)
   OR (available_basis = 'dissemination' AND available_at <> filing_date + INTERVAL '18 hours' AND available_at <> filing_date + INTERVAL '19 hours')
   OR (available_basis = 'acceptance' AND filing_date >= '2006-01-01' AND available_at > filing_date + INTERVAL '6 days' AND accession_number NOT LIKE '9999999997-%')
```

### C4 consistency — internal — 各子表的可得時間依據、期末日，和申報清單相同
```sql
WITH c AS (
  SELECT 'sec_event' AS t, accession_number, available_basis, NULL::date AS report_date FROM pop.sec_event
  UNION SELECT 'sec_agreement', accession_number, available_basis, NULL FROM pop.sec_agreement UNION SELECT 'sec_filing_scan', accession_number, available_basis, NULL FROM pop.sec_filing_scan
  UNION SELECT 'sec_business', accession_number, available_basis, report_date FROM pop.sec_business UNION SELECT 'sec_subsidiary_exhibit', accession_number, available_basis, report_date FROM pop.sec_subsidiary_exhibit
  UNION SELECT 'sec_tw_mention', accession_number, available_basis, NULL FROM pop.sec_tw_mention)
SELECT c.*, f.available_basis AS filing_basis, f.report_date AS filing_report_date FROM c JOIN pop.sec_filing f USING (accession_number)
WHERE c.available_basis <> f.available_basis OR c.report_date <> f.report_date
UNION ALL SELECT 'sec_subsidiary', s.accession_number, NULL, s.report_date, f.available_basis, f.report_date FROM (SELECT DISTINCT accession_number, report_date, filing_date, available_at FROM pop.sec_subsidiary) s
  JOIN pop.sec_filing f USING (accession_number) WHERE s.report_date <> f.report_date OR s.filing_date <> f.filing_date OR s.available_at <> f.available_at
```

### C5 consistency — internal — 8-K 的事件表和申報清單列的項目一一對上
```sql
SELECT f.cik, f.accession_number, f.form, f.filing_date, f.item_codes, e.codes FROM pop.sec_filing f
LEFT JOIN (SELECT accession_number, array_agg(DISTINCT item_code::text ORDER BY item_code::text) AS codes FROM pop.sec_event GROUP BY 1) e USING (accession_number)
WHERE f.form LIKE '8-K%' AND ARRAY(SELECT DISTINCT x FROM jsonb_array_elements_text(coalesce(f.item_codes, '[]'::jsonb)) x WHERE x <> '' ORDER BY x) <> coalesce(e.codes, '{}')
```

### C6 validity — 網址指向這家公司的這份申報；取得日不早於申報日；期末日不晚於申報日
```sql
SELECT cik, accession_number, form, filing_date, report_date, url, obtained_date FROM pop.sec_filing
WHERE url IS NULL OR strpos(url, '/data/' || cik || '/') = 0 OR (strpos(url, replace(accession_number, '-', '')) = 0 AND strpos(url, accession_number) = 0) OR obtained_date < filing_date OR (report_date > filing_date AND form ~ '^(10-|20-|40-)')
UNION ALL SELECT cik, accession_number, form, filing_date, NULL, url, obtained_date FROM pop.sec_business WHERE (strpos(url, replace(accession_number, '-', '')) = 0 AND strpos(url, accession_number) = 0) OR obtained_date < filing_date
UNION ALL SELECT cik, accession_number, form, filing_date, NULL, url, obtained_date FROM pop.sec_event WHERE (strpos(url, replace(accession_number, '-', '')) = 0 AND strpos(url, accession_number) = 0) OR obtained_date < filing_date
UNION ALL SELECT cik, accession_number, form, filing_date, NULL, url, obtained_date FROM pop.sec_agreement WHERE (strpos(url, replace(accession_number, '-', '')) = 0 AND strpos(url, accession_number) = 0) OR obtained_date < filing_date
```

### C7 completeness — 掃描過的申報至少讀到一份文件（2001 年已下架的檔案、只有 PDF 的 Magna 除外）；點名的台灣公司數等於提及表的公司數
```sql
SELECT s.cik, s.accession_number, s.form, s.filing_date, s.candidate_documents, s.unread_documents, s.companies_named, coalesce(m.n, 0) AS mentioned
FROM pop.sec_filing_scan s LEFT JOIN (SELECT accession_number, count(DISTINCT stock_id) AS n FROM pop.sec_tw_mention GROUP BY 1) m USING (accession_number)
WHERE (s.candidate_documents > 0 AND s.unread_documents >= s.candidate_documents AND s.filing_date >= '2002-01-01' AND s.cik <> 749098) OR s.unread_documents > s.candidate_documents OR s.companies_named <> coalesce(m.n, 0) OR (s.companies_named > 0 AND s.candidate_documents = 0) OR s.obtained_date < s.filing_date
```

### C8 validity — 公司主檔：SIC 四碼有說明，會計年度結束日是合法的月日，代號清單含主要代號，舊名的起迄次序正確
```sql
SELECT cik, ticker, scope_group, company_name, sic, sic_description, fiscal_year_end, state_of_incorporation, filer_category, tickers FROM pop.sec_company c
WHERE company_name IS NULL OR scope_group IS NULL OR sic::text !~ '^[0-9]{3,4}$' OR sic_description IS NULL OR fiscal_year_end !~ '^(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])$'
   OR (jsonb_array_length(c.tickers) > 0 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(c.tickers) t WHERE replace(t->>'ticker', '-', '.') = replace(c.ticker, '-', '.')))
   OR (state_of_incorporation IS NULL AND filer_category IS NULL AND EXISTS (SELECT 1 FROM pop.sec_filing f WHERE f.cik = c.cik AND f.form = '10-K' AND f.filing_date > CURRENT_DATE - 500))
   OR EXISTS (SELECT 1 FROM jsonb_array_elements(c.former_names) f WHERE f->>'from' > f->>'to' AND c.cik <> 103379)
```

## 已知限制
- C1、C2：BBY（764478）2012 年把會計年度結束從 2 月改到 1 月，申報裡有兩套年度起點，無法判斷，排除。
- C2：HOG 2010-07-31 與 Kimball Electronics 2014-10-31 是附註揭露的季中餘額，離季底一個月，季別沒有標錯，排除。
- C3：`9999999997-` 開頭是紙本申報，收件時間比申報日晚 10 天以上；可得時間取收件時間，較保守。
- C7：另有 25 份申報附了 PDF 副本或圖表檔，沒有讀，但同一份的網頁版已讀過。MGA 的 40-F 只有 PDF，沒有搜尋過台灣公司。
- C8：VFC 一筆舊名的起迄日在 SEC 就是相反的。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 6／8 PASS，C1、C2 FAIL | [run](../runs/2026-12-29_Q158_r155.md) | 第 155 輪：新題第一次執行。C1、C2 是會計季度標錯 → 開 [I068](../issues/I068-sec-fiscal-quarter-off-by-days.md)。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073；修正 C2：排除 2 筆附註揭露的季中餘額 |
