---
id: Q160
title: 更正註記、產業鏈名稱、公司名稱、來源與取得日這些標籤，跟內容對得上嗎？
strategy: event              # §5.1 事件
status: passing
stocks: []
window: {}
pop_tables: [openfun_material_info, openfun_material_info_day, openfun_company, financial_yearly_yfinance, material_info, chain_info_list, finmind_news_daily, foreign_ownership, sec_tw_alias_list, sec_tw_mention, sec_subsidiary, sec_subsidiary_exhibit, sec_agreement, sec_business, sec_financial, delisted_company_list, listed_company_list, us_macro_daily, us_trade_hs4_monthly, finnhub_news_day, product_revenue, sbl_history, dividend_yfinance, company_basic_info_list, sec_filing_scan]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：篩選和分組直接用這些標籤：把更正公告當成新消息、把別家公司的名稱接錯，都不會報錯。

## 決策 SQL
```sql
SELECT stk_code, spoke_date, subject, correction_type FROM pop.openfun_material_info WHERE correction_type IS NOT NULL ORDER BY announced_at DESC LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 consistency — internal — 公告標成更正或補充的，主旨都有這個字；公司名稱、市場別有值，市場別只有上市、上櫃
```sql
SELECT stk_code, spoke_date, seq_no, correction_type, openfun_market FROM pop.openfun_material_info
WHERE (correction_type IS NOT NULL AND strpos(subject, correction_type) = 0) OR correction_type NOT IN ('更正', '補充') OR company_name IS NULL OR openfun_market NOT IN ('上市', '上櫃')
UNION ALL SELECT stk_code, spoke_date, seq_no, 'material_info', NULL FROM pop.material_info WHERE company_name IS NULL OR data_date <> spoke_date
```

### C2 consistency — internal — 歐噴每日摘要的筆數：收錄加排除不超過全部類型；深夜缺漏的標記從 2022-07-01 開始，之後 23:50 後真的幾乎沒有公告
```sql
WITH late AS (SELECT spoke_date, count(*) AS n FROM pop.openfun_material_info WHERE spoke_time::time >= '23:50' GROUP BY 1)
SELECT d.spoke_date, d.item_count, d.excluded_count, d.all_types_count, d.late_night_incomplete, late.n FROM pop.openfun_material_info_day d LEFT JOIN late USING (spoke_date)
WHERE d.is_loaded AND (d.item_count + d.excluded_count > d.all_types_count OR d.excluded_count < 0 OR d.late_night_incomplete IS DISTINCT FROM (d.spoke_date >= '2022-07-01') OR (d.late_night_incomplete AND late.n > 10))
```

### C3 consistency — internal — 產業鏈：代碼和名稱一對一，次分類的代碼與名稱同時有值或同時沒有
```sql
SELECT 'ic' AS k, ic_code AS code, count(DISTINCT ic_name) AS n FROM pop.chain_info_list GROUP BY 2 HAVING count(DISTINCT ic_name) <> 1
UNION ALL SELECT 'top', ic_code || '/' || top_code, count(DISTINCT top_name) FROM pop.chain_info_list GROUP BY 2 HAVING count(DISTINCT top_name) <> 1
UNION ALL SELECT 'sub', ic_code || '/' || top_code || '/' || sub_code, count(DISTINCT sub_name) FROM pop.chain_info_list GROUP BY 2 HAVING count(DISTINCT sub_name) <> 1
UNION ALL SELECT 'segment', ic_code || '/' || stk_code, 1 FROM pop.chain_info_list WHERE coalesce(segment_key, '') = '' OR coalesce(top_name, '') = '' OR (sub_code IS NULL) <> (sub_name IS NULL)
```

### C4 cross-source — 台灣公司名稱：SEC 提及表的名稱和別名表相同，上市櫃清單、產品營收的名稱和公司基本資料的前兩個字相同
```sql
SELECT 'mention' AS t, m.stock_id, m.company_name, a.company_name AS other, NULL::text AS more FROM pop.sec_tw_mention m JOIN pop.sec_tw_alias_list a USING (stock_id)
GROUP BY 2, 3, 4 HAVING m.company_name IS NULL OR m.company_name NOT IN (SELECT company_name FROM pop.sec_tw_alias_list x WHERE x.stock_id = m.stock_id)
UNION ALL SELECT n.t, n.code, n.name, b.company_name, b.short_name FROM (SELECT 'listed' AS t, stk_code AS code, company_name AS name FROM pop.listed_company_list UNION SELECT 'product', stk_code, company_name FROM pop.product_revenue) n
  JOIN pop.company_basic_info_list b ON b.stk_code = n.code
WHERE n.name IS NULL OR left(translate(n.name, '臺 　*', '台'), 2) NOT IN (left(translate(b.company_name, '臺 　*', '台'), 2), left(translate(b.short_name, '臺 　*', '台'), 2))
UNION ALL SELECT 'delisted', stk_code, company_name, market, NULL::text FROM pop.delisted_company_list WHERE company_name IS NULL OR market NOT IN ('上市', '上櫃')
UNION ALL SELECT 'basic', stk_code, error::text, website::text, english_name::text FROM pop.company_basic_info_list WHERE (error IS NOT NULL AND error <> 'null'::jsonb) OR NOT found OR website IS NULL OR english_name IS NULL
```

### C5 point-in-time — 每日新聞的新聞日期等於取樣日，標題和媒體有值；外資持股上限異動日不晚於資料日，陸資上限在 0–100%；Yahoo 淨利和 EPS 正負號相同
```sql
SELECT 'finmind_news_daily' AS t, stk_code, as_of, news_date::text AS d FROM pop.finmind_news_daily WHERE news_date::date <> as_of OR data_date <> as_of OR title IS NULL OR source IS NULL OR link !~ '^https?://'
UNION ALL SELECT 'foreign_ownership', stk_code, as_of, last_change_date::text FROM pop.foreign_ownership WHERE last_change_date > data_date OR china_investment_limit_ratio_pct NOT BETWEEN 0 AND 100
UNION ALL SELECT 'sbl_history', stk_code, as_of, data_date::text FROM pop.sbl_history WHERE data_date > as_of
UNION ALL SELECT 'dividend_yfinance', stk_code, as_of, cash_payment_date::text FROM pop.dividend_yfinance WHERE cash_payment_date < cash_ex_dividend_date OR announcement_date > cash_ex_dividend_date
UNION ALL SELECT 'financial_yearly_yfinance', stk_code, as_of, net_income_ttm::text FROM pop.financial_yearly_yfinance WHERE stock_id <> stk_code OR sign(net_income_ttm) <> sign(eps_ttm) OR sign(latest_quarter_net_income) <> sign(latest_quarter_eps) OR revenue_ttm < 0 OR (revenue_ttm > 0 AND operating_margin_pct > 100)
UNION ALL SELECT 'openfun_company', stk_code, fetched_at::date, format_only_count::text FROM pop.openfun_company WHERE is_loaded AND (fetched_at IS NULL OR fetched_at > (now() AT TIME ZONE 'Asia/Taipei') OR format_only_count < 0)
```

### C6 validity — SEC 文字資料：摘錄有章節長度，8-K 合約只來自 1.01，標題與網址、文件名有值，取得日不早於申報日，可得時間和申報清單相同
```sql
SELECT 'agreement' AS t, accession_number FROM pop.sec_agreement WHERE (status = 'extracted' AND coalesce(section_length, 0) <= 0) OR NOT (item_codes ? '1.01')
UNION ALL SELECT 'business', accession_number FROM pop.sec_business WHERE status = 'extracted' AND heading IS NULL
UNION ALL SELECT 'exhibit', accession_number FROM pop.sec_subsidiary_exhibit WHERE obtained_date < filing_date OR (status = 'extracted' AND strpos(url, replace(accession_number, '-', '')) = 0 AND strpos(url, accession_number) = 0) OR (partial_list IS NULL AND status = 'extracted')
UNION ALL SELECT DISTINCT 'subsidiary', accession_number FROM pop.sec_subsidiary WHERE (document IS NULL AND filing_date >= '2001-07-01') OR obtained_date < filing_date
UNION ALL SELECT DISTINCT 'mention', m.accession_number FROM pop.sec_tw_mention m JOIN pop.sec_filing f USING (accession_number) WHERE m.obtained_date < m.filing_date OR (m.item_codes <> f.item_codes) OR m.section = ''
UNION ALL SELECT 'scan', s.accession_number FROM pop.sec_filing_scan s JOIN pop.sec_filing f USING (accession_number) WHERE s.available_at <> f.available_at
UNION ALL SELECT DISTINCT 'financial', f.accession_number FROM pop.sec_financial f JOIN pop.sec_filing s USING (accession_number) WHERE f.available_basis <> s.available_basis OR f.obtained_date < f.filing_date
```

### C7 consistency — internal — 序列、品項和來源名稱固定：利率與油價的每個序列對應一個上游代號，HS4 代碼每月一個名稱，別名都有來源
```sql
SELECT 'macro' AS k, series_id AS code, count(DISTINCT source_series_id) AS n FROM pop.us_macro_daily GROUP BY 2 HAVING count(DISTINCT source_series_id) <> 1
UNION ALL SELECT 'hs4', hs4 || ' ' || flow || ' ' || data_month, count(DISTINCT hs4_name) FROM pop.us_trade_hs4_monthly GROUP BY 2 HAVING count(DISTINCT hs4_name) <> 1
UNION ALL SELECT 'alias', stock_id || ' ' || alias, 1 FROM pop.sec_tw_alias_list WHERE source IS NULL OR obtained_date > CURRENT_DATE OR (source = '人工檢查 SEC 命中句子' AND note IS NULL)
UNION ALL SELECT 'news day', symbol || ' ' || news_day, not_returned_count FROM pop.finnhub_news_day WHERE is_settled IS NULL OR not_returned_count < 0 OR (is_settled AND obtained_date <= news_day)
```

### C8 completeness — 提到台灣公司的申報都在掃描紀錄和申報清單裡；每份子公司名單都有附件紀錄
```sql
SELECT DISTINCT 'mention' AS t, accession_number FROM pop.sec_tw_mention m WHERE NOT EXISTS (SELECT 1 FROM pop.sec_filing_scan s WHERE s.accession_number = m.accession_number) OR NOT EXISTS (SELECT 1 FROM pop.sec_filing f WHERE f.accession_number = m.accession_number)
UNION ALL SELECT DISTINCT 'subsidiary', accession_number FROM pop.sec_subsidiary s WHERE NOT EXISTS (SELECT 1 FROM pop.sec_subsidiary_exhibit e WHERE e.accession_number = s.accession_number AND e.status IN ('extracted', 'partly_read'))
```

## 已知限制
- C4：公司基本資料沒有的代號（已下市）不比。別名表用全名、清單用簡稱（中航、中國航運），不能互相比。
- C6：2001 年上半以前，附件包在整份申報裡，沒有檔名。
- C7：Finnhub 只檢查計數與日期，不輸出新聞內容。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q160_r155.md) | 第 155 輪：新題第一次執行。 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q160_r162.md) | 第 162 輪：C5 的時區寫錯（取得時間是台北時間），改正 |
