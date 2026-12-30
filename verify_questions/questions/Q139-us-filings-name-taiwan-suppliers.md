---
id: Q139
title: 在決策日 T，哪些美國公司的申報把這家台灣公司寫成供應商、客戶或競爭者？「只是提到」有沒有被當成供應關係？
strategy: fundamental        # §5.1 基本面
status: passing
stocks: ["2330", "2317", "2382", "3231", "2454"]
window: {since: 2001-01-01}
pop_tables: [raw_sec_filing, raw_sec_tw_mention, raw_sec_filing_scan, sec_filing, sec_tw_mention, sec_filing_scan, sec_tw_alias_list, company_basic_info_list]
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
  - seed: sec_tw_alias_list
    filters: {}
    order_by: ["stock_id"]
    since: 2026-12-26
    budget: 5000
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：5 個台灣日期。對每家台灣公司，列出最近 400 天內公開的美國申報裡，把它寫成供應商、客戶或競爭者的公司數，作為供應鏈題材的線索。

**品質目的**：名稱出現在申報裡，多半只是列舉、訴訟、合資或產業描述。沒有明確句型就必須是未分類，不能算成供應關係；而「沒有列」要能分辨是搜尋過沒有，還是沒有搜尋。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['2010-03-31', '2016-03-31', '2020-03-31', '2024-03-31', '2026-11-30']::date[]) AS t)
SELECT t.t, m.stock_id, max(m.company_name) AS company_name,
       count(DISTINCT m.cik) FILTER (WHERE m.relation = 'supplier') AS named_supplier_by,
       count(DISTINCT m.cik) FILTER (WHERE m.relation = 'customer') AS named_customer_by,
       count(DISTINCT m.cik) FILTER (WHERE m.relation = 'competitor') AS named_competitor_by,
       count(DISTINCT m.cik) AS named_by
FROM t JOIN pop.sec_tw_mention m ON m.available_date <= t.t AND m.available_date > t.t - 400
WHERE m.stock_id IN ('2330', '2317', '2382', '3231', '2454')
GROUP BY 1, 2 ORDER BY 2, 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 句子的可得時間等於它所屬申報的可得時間，不早於申報日（美東）
```sql
SELECT m.cik, m.accession_number, m.available_at, f.available_at AS filing_available_at
FROM (SELECT DISTINCT cik, accession_number, form, filing_date, available_at, available_date FROM pop.sec_tw_mention) m
LEFT JOIN pop.sec_filing f ON f.cik = m.cik AND f.accession_number = m.accession_number
WHERE f.available_at IS DISTINCT FROM m.available_at OR f.form <> m.form OR m.available_date < m.filing_date - 1
```

### C2 uniqueness — 主鍵不重複
```sql
SELECT cik, accession_number, document, stock_id, evidence_number, count(*) FROM pop.sec_tw_mention
GROUP BY 1, 2, 3, 4, 5 HAVING count(*) > 1
```

### C3 validity — 每句都有連結、段落位置，而且證據句裡真的有命中的名稱
```sql
SELECT cik, accession_number, document, matched_text, evidence FROM pop.sec_tw_mention
WHERE strpos(evidence, matched_text) = 0 OR url NOT LIKE 'https://www.sec.gov/Archives/%'
   OR paragraph_number NOT BETWEEN 1 AND paragraph_count OR sentence_count > mention_count OR length(evidence) > 420
```

### C4 validity — 有關係一定有規則；合約附件不分類
```sql
SELECT cik, accession_number, document_type, relation, relation_rule FROM pop.sec_tw_mention
WHERE (relation IS NULL) <> (relation_rule IS NULL) OR relation NOT IN ('supplier', 'customer', 'competitor', 'joint_venture')
   OR relation IS NOT NULL AND document_type ~ '^EX-(1|2|3|4|10)(\.|$)'
```

### C5 completeness — 2001 年起的年報與 8-K 都搜尋過
```sql
SELECT f.cik, f.accession_number, f.form, f.filing_date FROM pop.sec_filing f
WHERE f.form ~ '^(10-K(405|T)?|20-F|40-F|8-K)(/A)?$' AND f.filing_date >= DATE '2001-01-01'
  AND NOT EXISTS (SELECT 1 FROM pop.sec_filing_scan s WHERE s.cik = f.cik AND s.accession_number = f.accession_number)
```

### C6 consistency — 搜尋清單寫的家數，等於句子裡的家數
```sql
SELECT s.cik, s.accession_number, s.companies_named, coalesce(m.n, 0) AS found FROM pop.sec_filing_scan s
LEFT JOIN (SELECT cik, accession_number, count(DISTINCT stock_id) AS n FROM pop.sec_tw_mention GROUP BY 1, 2) m
  ON m.cik = s.cik AND m.accession_number = s.accession_number
WHERE s.companies_named <> coalesce(m.n, 0)
```

### C7 validity — 命中的名稱都在名稱表，而且同一天只屬於一家公司
```sql
SELECT m.* FROM (SELECT DISTINCT stock_id, alias, alias_kind FROM pop.sec_tw_mention) m
WHERE NOT EXISTS (SELECT 1 FROM pop.sec_tw_alias_list a WHERE a.stock_id = m.stock_id AND a.alias = m.alias AND a.alias_kind = m.alias_kind)
   OR EXISTS (SELECT 1 FROM pop.sec_tw_alias_list a JOIN pop.sec_tw_alias_list b ON (b.stock_id, b.alias) = (m.stock_id, m.alias) WHERE a.stock_id <> b.stock_id AND lower(a.alias) = lower(b.alias)
                AND a.valid_from <= b.valid_to AND b.valid_from <= a.valid_to)
```

### C8 validity — 台灣公司自己的申報不算提及自己（台積電、聯電、日月光投控）
```sql
SELECT cik, stock_id, count(*) FROM pop.sec_tw_mention
WHERE (cik, stock_id) IN ((1046179, '2330'), (1033767, '2303'), (1122411, '3711'), (1122411, '2311')) GROUP BY 1, 2
```

### C9 accuracy — 開發時由 AI 讀過證據句的申報，關係正確
```sql
SELECT v.* FROM (VALUES
  (1045810, DATE '2026-02-25', '2330', 'supplier'), (2488, DATE '2022-02-03', '2330', 'supplier'),
  (1045810, DATE '2015-03-12', '3037', 'supplier'), (4127, DATE '2014-11-25', '2317', 'customer'),
  (1101302, DATE '2019-02-11', '2330', 'customer'), (1730168, DATE '2017-12-21', '2317', 'customer'),
  (1047127, DATE '2018-02-23', '2330', 'competitor'), (1177394, DATE '2022-01-28', '2347', 'competitor'),
  (1413447, DATE '2019-03-01', '2330', 'joint_venture')) AS v(cik, filing_date, stock_id, relation)
WHERE NOT EXISTS (SELECT 1 FROM pop.sec_tw_mention m WHERE (m.filing_date, m.stock_id, m.relation) = (v.filing_date, v.stock_id, v.relation)
                    AND m.cik IN (v.cik, CASE v.cik WHEN 1730168 THEN 1649338 ELSE v.cik END))
```

### C10 accuracy — 容易誤認的名稱沒有命中
```sql
SELECT cik, accession_number, stock_id, evidence FROM pop.sec_tw_mention
WHERE stock_id = '2906' AND evidence ILIKE '%rockwell collins%' OR stock_id = '2351' AND evidence ILIKE '%samsung sdi%' AND matched_text = 'SDI'
```

### C11 point-in-time — 換過公司的名稱（Powerchip、MiTAC、BenQ）只在它指這家公司的期間命中
```sql
SELECT m.cik, m.accession_number, m.filing_date, m.stock_id, m.alias, a.valid_from, a.valid_to FROM pop.sec_tw_mention m
JOIN pop.sec_tw_alias_list a ON (a.stock_id, a.alias, a.alias_kind) = (m.stock_id, m.alias, m.alias_kind)
WHERE m.filing_date NOT BETWEEN a.valid_from AND a.valid_to
```

### C12 point-in-time — 公司設立前的申報不會提到它（留 1 年給換股前就公布名稱的控股公司）
```sql
SELECT m.cik, m.accession_number, m.filing_date, m.stock_id, m.matched_text, b.incorporation_date FROM pop.sec_tw_mention m
JOIN pop.company_basic_info_list b ON b.stock_id = m.stock_id WHERE m.filing_date < b.incorporation_date - 365
```

### C13 accuracy — 名稱後面還有字、其實是另一家法人的，不算這家
```sql
SELECT cik, accession_number, filing_date, stock_id, matched_text, evidence FROM pop.sec_tw_mention
WHERE stock_id = '6770' AND (filing_date < DATE '2019-01-01' OR matched_text !~* 'manufacturing' AND evidence ~* 'powerchip (semiconductor corp|technology)')
   OR stock_id = '3706' AND (filing_date < DATE '2013-09-12' OR evidence ~* 'mitac (digital|industrial)' AND evidence !~* 'mitac holdings')
   OR stock_id = '2408' AND evidence ~* 'nanya (pcb|printed|plastic)' AND evidence !~* 'nanya(?! (pcb|printed|plastic))'
   OR stock_id = '6789' AND evidence ~* 'visera holding' AND evidence !~* 'visera(?! holding)'
```

## 已知限制
- 舊力晶（5346）與力積電（6770）：力積電官網只寫 2019 年取得三座 12 吋廠，沒有日期，所以 2019 年申報裡單獨的「Powerchip」不歸給任何公司；寫全名的照全名歸屬。
- 文字本身寫錯的照原文：NVIDIA 2011、2014 年寫向「Nanya Technology Corporation」買基板，仍列在 2408。
- 有關係的句數是下限：`relation` 只在句型明確時才有值，未分類的句子要讀原文。
- 名稱是現在的名稱。沒有英文名稱的公司列不出來；早期改名的公司會漏。
- 10-Q、6-K 不搜尋，2001 年以前沒有全文搜尋。
- 客戶與供應商常以「一家客戶」匿名揭露，沒有名字就找不到。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | C1–C13 皆 0 列（PASS） | — | 拋棄式 Postgres（pg_ivm）加分支 API；共用資料庫部署後再正式跑 |
| 2026-12-29 | 13／13 PASS | [run](../runs/2026-12-29_Q139_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-30 | 13／13 PASS | I069 重載後回歸 |
