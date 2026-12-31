---
id: Q168
title: 每張表必定有值的欄位，有沒有任何一列是空的？
strategy: risk              # §5.1 風險
status: passing
stocks: []
window: {}
pop_tables: [sec_filing, sec_filing_scan, sec_event, sec_agreement, sec_business, sec_subsidiary, sec_subsidiary_exhibit, sec_tw_mention, sec_financial, us_stock_daily, us_stock_valuation_daily, us_stock_valuation_basis, us_trade_hs4_monthly, comtrade_trade, comtrade_dataset, us_macro_daily, finnhub_news, finnhub_news_day, openfun_material_info, openfun_material_info_day, material_info, openfun_company, openfun_company_version, openfun_company_board_seat, listed_company_factory, ohlcv_daily, sbl_history, company_basic_info_list, listed_company_list, chain_info_list, company_business_items]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：變異測試發現：把 1% 的值改成空的，過半的欄位沒有任何斷言反應。空值正是上游失敗、解析失敗最常見的樣子（I070），也最容易被研究當成「沒有資料」。

## 決策 SQL
```sql
SELECT 'us_stock_daily' AS t, count(*) AS n, count(close) AS with_close FROM pop.us_stock_daily
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — SEC 各表的必填欄位沒有空值
```sql
SELECT 'sec_filing' AS t, count(*) AS n FROM pop.sec_filing WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR report_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR item_codes IS NULL OR url IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_filing_scan' AS t, count(*) AS n FROM pop.sec_filing_scan WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR candidate_documents IS NULL OR unread_documents IS NULL OR companies_named IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_event' AS t, count(*) AS n FROM pop.sec_event WHERE cik IS NULL OR accession_number IS NULL OR item_code IS NULL OR item_name IS NULL OR item_scheme IS NULL OR form IS NULL OR filing_date IS NULL OR event_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR url IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_agreement' AS t, count(*) AS n FROM pop.sec_agreement WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR item_codes IS NULL OR status IS NULL OR section_length IS NULL OR url IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_business' AS t, count(*) AS n FROM pop.sec_business WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR report_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR status IS NULL OR text_length IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_subsidiary' AS t, count(*) AS n FROM pop.sec_subsidiary WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR report_date IS NULL OR available_at IS NULL OR available_date IS NULL OR subsidiary_number IS NULL OR subsidiary_name IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_subsidiary_exhibit' AS t, count(*) AS n FROM pop.sec_subsidiary_exhibit WHERE cik IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR report_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR status IS NULL OR subsidiary_count IS NULL OR without_place IS NULL OR partial_list IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_tw_mention' AS t, count(*) AS n FROM pop.sec_tw_mention WHERE cik IS NULL OR stock_id IS NULL OR company_name IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR item_codes IS NULL OR document IS NULL OR document_type IS NULL OR evidence_number IS NULL OR evidence IS NULL OR alias IS NULL OR alias_kind IS NULL OR matched_text IS NULL OR paragraph_number IS NULL OR paragraph_count IS NULL OR mention_count IS NULL OR sentence_count IS NULL OR url IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sec_financial' AS t, count(*) AS n FROM pop.sec_financial WHERE cik IS NULL OR metric IS NULL OR period_type IS NULL OR period_end IS NULL OR value IS NULL OR unit IS NULL OR concept IS NULL OR alternatives IS NULL OR is_derived IS NULL OR scale_suspect IS NULL OR change_type IS NULL OR accession_number IS NULL OR form IS NULL OR filing_date IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR obtained_date IS NULL HAVING count(*) > 0
```

### C2 completeness — 美股、貿易、總經與 Finnhub 各表的必填欄位沒有空值
```sql
SELECT 'us_stock_daily' AS t, count(*) AS n FROM pop.us_stock_daily WHERE symbol IS NULL OR trade_date IS NULL OR open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL OR split_factor IS NULL OR total_return_factor IS NULL OR return_status IS NULL OR price_check IS NULL OR change_type IS NULL OR available_date IS NULL OR available_basis IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'us_stock_valuation_daily' AS t, count(*) AS n FROM pop.us_stock_valuation_daily WHERE symbol IS NULL OR trade_date IS NULL OR basis_date IS NULL OR report_frequency IS NULL OR market_cap_status IS NULL OR pe_status IS NULL OR pb_status IS NULL OR ps_status IS NULL OR change_type IS NULL OR available_date IS NULL OR available_basis IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'us_stock_valuation_basis' AS t, count(*) AS n FROM pop.us_stock_valuation_basis WHERE symbol IS NULL OR basis_date IS NULL OR report_frequency IS NULL OR currency IS NULL OR shares_per_unit IS NULL OR newest_accession IS NULL OR newest_form IS NULL OR net_income_status IS NULL OR revenue_status IS NULL OR equity_status IS NULL OR diluted_shares_status IS NULL OR change_type IS NULL OR available_date IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'us_trade_hs4_monthly' AS t, count(*) AS n FROM pop.us_trade_hs4_monthly WHERE flow IS NULL OR data_month IS NULL OR country_code IS NULL OR hs4 IS NULL OR available_date IS NULL OR value_usd IS NULL OR country_name IS NULL OR hs4_name IS NULL OR available_basis IS NULL OR vintage_date IS NULL OR is_revised_history IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'comtrade_trade' AS t, count(*) AS n FROM pop.comtrade_trade WHERE frequency IS NULL OR period IS NULL OR reporter_code IS NULL OR partner_code IS NULL OR partner_name IS NULL OR commodity IS NULL OR flow IS NULL OR status IS NULL OR hs_edition IS NULL OR available_date IS NULL OR available_basis IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'comtrade_dataset' AS t, count(*) AS n FROM pop.comtrade_dataset WHERE frequency IS NULL OR period IS NULL OR period_end IS NULL OR reporter_code IS NULL OR reporter_name IS NULL OR status IS NULL OR available_date IS NULL OR available_basis IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'us_macro_daily' AS t, count(*) AS n FROM pop.us_macro_daily WHERE series_id IS NULL OR observation_date IS NULL OR available_date IS NULL OR unit IS NULL OR source_series_id IS NULL OR available_basis IS NULL OR is_estimated IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'finnhub_news' AS t, count(*) AS n FROM pop.finnhub_news WHERE symbol IS NULL OR article_id IS NULL OR change_type IS NULL OR headline IS NULL OR medium IS NULL OR url IS NULL OR mention IS NULL OR finnhub_datetime IS NULL OR published_at IS NULL OR clock_basis IS NULL OR available_at IS NULL OR available_date IS NULL OR available_basis IS NULL OR is_backfilled IS NULL OR news_day IS NULL OR obtained_date IS NULL HAVING count(*) > 0
UNION ALL SELECT 'finnhub_news_day' AS t, count(*) AS n FROM pop.finnhub_news_day WHERE symbol IS NULL OR news_day IS NULL OR article_count IS NULL OR is_capped IS NULL OR is_settled IS NULL OR not_returned_count IS NULL OR obtained_date IS NULL HAVING count(*) > 0
```

### C3 completeness — 重大訊息、公司登記與工廠名錄的必填欄位沒有空值
```sql
SELECT 'openfun_material_info' AS t, count(*) AS n FROM pop.openfun_material_info WHERE stk_code IS NULL OR as_of IS NULL OR spoke_date IS NULL OR spoke_time IS NULL OR announced_at IS NULL OR session IS NULL OR seq_no IS NULL OR company_name IS NULL OR listing_basis IS NULL OR subject IS NULL OR has_detail IS NULL HAVING count(*) > 0
UNION ALL SELECT 'openfun_material_info_day' AS t, count(*) AS n FROM pop.openfun_material_info_day WHERE spoke_date IS NULL OR is_loaded IS NULL OR item_count IS NULL OR no_detail_count IS NULL OR excluded_count IS NULL OR all_types_count IS NULL OR coverage_status IS NULL OR coverage_gaps IS NULL OR late_night_incomplete IS NULL HAVING count(*) > 0
UNION ALL SELECT 'material_info' AS t, count(*) AS n FROM pop.material_info WHERE stk_code IS NULL OR as_of IS NULL OR data_date IS NULL OR spoke_date IS NULL OR spoke_time IS NULL OR announced_at IS NULL OR session IS NULL OR seq_no IS NULL OR company_name IS NULL OR market IS NULL OR subject IS NULL OR clause IS NULL OR event_date IS NULL OR description IS NULL HAVING count(*) > 0
UNION ALL SELECT 'openfun_company' AS t, count(*) AS n FROM pop.openfun_company WHERE stk_code IS NULL OR is_loaded IS NULL OR found IS NULL OR tax_id IS NULL OR fetched_at IS NULL OR version_count IS NULL OR format_only_count IS NULL OR chain_breaks IS NULL HAVING count(*) > 0
UNION ALL SELECT 'openfun_company_version' AS t, count(*) AS n FROM pop.openfun_company_version WHERE stk_code IS NULL OR version_no IS NULL OR approval_advanced IS NULL OR is_first IS NULL OR changed_fields IS NULL OR company_name IS NULL OR status IS NULL OR registry_office IS NULL OR business_item_codes IS NULL OR representative_changed IS NULL OR board_members_changed IS NULL HAVING count(*) > 0
UNION ALL SELECT 'openfun_company_board_seat' AS t, count(*) AS n FROM pop.openfun_company_board_seat WHERE stk_code IS NULL OR version_no IS NULL OR seat_no IS NULL OR is_independent IS NULL OR is_vacant IS NULL HAVING count(*) > 0
UNION ALL SELECT 'listed_company_factory' AS t, count(*) AS n FROM pop.listed_company_factory WHERE stk_code IS NULL OR available_date IS NULL OR data_month IS NULL OR data_month_end IS NULL OR factory_id IS NULL OR factory_name IS NULL OR tax_id IS NULL OR address IS NULL OR township IS NULL OR organization_type IS NULL OR status IS NULL OR industries IS NULL OR products IS NULL HAVING count(*) > 0
```

### C4 completeness — 台股日線、借券與公司清單的必填欄位沒有空值
```sql
SELECT 'ohlcv_daily' AS t, count(*) AS n FROM pop.ohlcv_daily WHERE trade_date IS NULL OR stk_code IS NULL OR volume IS NULL OR trade_value IS NULL OR transaction_count IS NULL HAVING count(*) > 0
UNION ALL SELECT 'sbl_history' AS t, count(*) AS n FROM pop.sbl_history WHERE stk_code IS NULL OR as_of IS NULL OR stock_id IS NULL OR data_date IS NULL OR transaction_date IS NULL OR stock_name IS NULL OR transaction_type IS NULL OR quantity_lots IS NULL OR fee_rate_pct IS NULL OR completion_close_price IS NULL OR completion_date IS NULL OR lending_days IS NULL HAVING count(*) > 0
UNION ALL SELECT 'company_basic_info_list' AS t, count(*) AS n FROM pop.company_basic_info_list WHERE stk_code IS NULL OR company_name IS NULL OR found IS NULL OR market IS NULL OR stock_id IS NULL OR short_name IS NULL OR full_name IS NULL OR listing_date IS NULL OR industry_code IS NULL OR industry_name IS NULL HAVING count(*) > 0
UNION ALL SELECT 'listed_company_list' AS t, count(*) AS n FROM pop.listed_company_list WHERE stk_code IS NULL OR company_name IS NULL HAVING count(*) > 0
UNION ALL SELECT 'chain_info_list' AS t, count(*) AS n FROM pop.chain_info_list WHERE ic_code IS NULL OR ic_name IS NULL OR segment_key IS NULL OR top_code IS NULL OR top_name IS NULL OR stk_code IS NULL OR company_name IS NULL HAVING count(*) > 0
UNION ALL SELECT 'company_business_items' AS t, count(*) AS n FROM pop.company_business_items WHERE stock_id IS NULL OR code IS NULL OR "desc" IS NULL HAVING count(*) > 0
```

### C5 consistency — internal — SEC 子表的取得日，都對得到同一家公司同一天的下載紀錄
```sql
SELECT 'sec_event' AS t, count(*) AS n FROM pop.sec_event x WHERE NOT EXISTS (SELECT 1 FROM pop.sec_update_list s WHERE s.cik = x.cik AND s.obtained_date = x.obtained_date) HAVING count(*) > 0
UNION ALL SELECT 'sec_business' AS t, count(*) AS n FROM pop.sec_business x WHERE NOT EXISTS (SELECT 1 FROM pop.sec_annual_update_list s WHERE s.cik = x.cik AND s.obtained_date = x.obtained_date) HAVING count(*) > 0
UNION ALL SELECT 'sec_subsidiary_exhibit' AS t, count(*) AS n FROM pop.sec_subsidiary_exhibit x WHERE NOT EXISTS (SELECT 1 FROM pop.sec_annual_update_list s WHERE s.cik = x.cik AND s.obtained_date = x.obtained_date) HAVING count(*) > 0
```

### C6 consistency — internal — 覆蓋狀態互相吻合：歐噴的缺口清單與狀態、總則數與上市櫃則數；Finnhub 的截斷旗標與完整起點、滿 4 天就算定案
```sql
SELECT 'openfun' AS t, spoke_date::text AS id FROM pop.openfun_material_info_day WHERE (coverage_status = 'no_gap_found') <> (jsonb_array_length(coverage_gaps) = 0) OR all_types_count < item_count OR no_detail_count > item_count
UNION ALL SELECT 'finnhub', symbol || ' ' || news_day FROM pop.finnhub_news_day WHERE is_capped <> (complete_from IS NOT NULL) OR (complete_from AT TIME ZONE 'UTC')::date NOT BETWEEN news_day - 1 AND news_day + 2 OR (obtained_date - news_day >= 4 AND NOT is_settled)
```

### C7 validity — 分類欄位只有已知的值，同一個 8-K 項目代號只有一個名稱
```sql
SELECT 'factory' AS t, factory_id AS id FROM pop.listed_company_factory WHERE status <> '生產中' OR organization_type NOT IN ('股份有限公司', '有限公司', '外國公司之分公司', '外國公司認許')
UNION ALL SELECT 'openfun', coverage_status FROM pop.openfun_material_info_day WHERE coverage_status NOT IN ('no_gap_found', 'gap_confirmed', 'gap_suspected')
UNION ALL SELECT 'item', item_scheme || ' ' || item_code FROM pop.sec_event GROUP BY 2 HAVING count(DISTINCT item_name) > 1
UNION ALL SELECT 'us_trade', available_basis FROM pop.us_trade_hs4_monthly WHERE available_basis NOT IN ('official_release', 'obtained')
```

### C8 reasonableness — 年報業務說明的標題是 Item 1 或 Business，後面接的是另一個項目
```sql
SELECT cik, accession_number, left(heading, 80) AS heading, left(next_heading, 80) AS next_heading FROM pop.sec_business WHERE status = 'extracted' AND (heading !~* '(item|business|part)' OR next_heading !~* '(item|risk|propert|executive|part)')
```

## 已知限制
- 必填欄位的清單取自 2026-12-30 沒有任何空值的欄位，只收 1,000 列以上的表；本來就可能沒有的欄位（公司網址、總經理等）不列入。
- 新增欄位或新表時要自己補進來。小表（財報、估值等）由各題的完整性斷言檢查。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 8／8 PASS | [run](../runs/2026-12-30_Q168_r157.md) | 第 157 輪：新題第一次執行。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q168_r162.md) | 第 162 輪：職稱沒填寫是空值，C3 改成接受 |
