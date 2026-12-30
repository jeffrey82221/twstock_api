---
id: Q166
title: 公司登記、工廠名錄與重大訊息，有沒有缺漏、延遲，或殘留網頁字元碼？
strategy: risk              # §5.1 風險
status: passing
stocks: []
window: {}
pop_tables: [openfun_company, openfun_company_version, openfun_material_info, openfun_material_info_day, material_info, listed_company_factory, finnhub_news, us_trade_hs4_monthly, sec_filing, sec_event, sec_subsidiary, taifex_derivatives_daily]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I071]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：精確性是缺口最大的維度（55% 的表沒有斷言）。殘留的字元碼會讓名稱比對失敗；一天只爬到一部分時，每一列看起來都正常。

## 決策 SQL
```sql
SELECT spoke_date, item_count FROM pop.openfun_material_info_day ORDER BY 1 DESC LIMIT 5
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 歐噴每一天宣告的公告數，都等於實際存下的筆數
```sql
SELECT d.spoke_date, d.item_count, coalesce(m.n, 0) AS stored FROM pop.openfun_material_info_day d LEFT JOIN (SELECT spoke_date, count(*) AS n FROM pop.openfun_material_info GROUP BY 1) m USING (spoke_date) WHERE d.is_loaded AND d.item_count <> coalesce(m.n, 0)
```

### C2 timeliness — 公司登記：可得日不早於核准日與偵測日，一半以上在核准後 31 天內
```sql
SELECT count(*) FILTER (WHERE available_date < approval_date) AS before_approval, count(*) FILTER (WHERE available_date < detected_at::date) AS before_detected, percentile_disc(0.5) WITHIN GROUP (ORDER BY available_date - approval_date) AS median FROM pop.openfun_company_version HAVING count(*) FILTER (WHERE available_date < approval_date OR available_date < detected_at::date) > 0 OR percentile_disc(0.5) WITHIN GROUP (ORDER BY available_date - approval_date) > 31
```

### C3 timeliness — 重大訊息的公布時點就是發言日，資料更新到 45 天內
```sql
SELECT max(spoke_date) AS last, count(*) FILTER (WHERE announced_at::date <> spoke_date) AS other_day FROM pop.openfun_material_info HAVING max(spoke_date) < CURRENT_DATE - 45 OR count(*) FILTER (WHERE announced_at::date <> spoke_date) > 0
```

### C4 timeliness — Finnhub 新聞的可得時點不早於發布時點
```sql
SELECT count(*) AS n FROM pop.finnhub_news WHERE available_at < published_at HAVING count(*) > 0
```

### C5 precision — 代碼保留補零與固定長度：HS4、統一編號、工廠編號、SEC 申報編號、歐噴統編
```sql
SELECT 'hs4' AS t, hs4 AS code FROM pop.us_trade_hs4_monthly WHERE hs4 !~ '^[0-9]{4}$'
UNION ALL SELECT 'factory', factory_id FROM pop.listed_company_factory WHERE factory_id !~ '^[0-9A-Z]{8}$' OR tax_id !~ '^[0-9]{8}$'
UNION ALL SELECT 'filing', accession_number FROM pop.sec_filing WHERE accession_number !~ '^[0-9]{10}-[0-9]{2}-[0-9]{6}$'
UNION ALL SELECT 'openfun', tax_id FROM pop.openfun_company WHERE tax_id !~ '^[0-9]{8}$'
UNION ALL SELECT 'version', tax_id FROM pop.openfun_company_version WHERE tax_id !~ '^[0-9]{8}$'
UNION ALL SELECT 'item', item_code FROM pop.sec_event WHERE item_code !~ '^[0-9]{1,2}([.][0-9]{2})?$'
```

### C6 precision — 文字沒有殘留的網頁字元碼與前後空白
```sql
SELECT 'subsidiary' AS t, subsidiary_name AS x FROM pop.sec_subsidiary WHERE subsidiary_name ~ '&(#[0-9]+|[a-z]+)\x3b' OR subsidiary_name <> btrim(subsidiary_name)
UNION ALL SELECT 'material', left(subject, 80) FROM pop.openfun_material_info WHERE subject ~ '&(#[0-9]+|amp|lt|gt|nbsp|quot)\x3b'
UNION ALL SELECT 'version', company_name FROM pop.openfun_company_version WHERE company_name ~ '&(#[0-9]+|[a-z]+)\x3b' OR company_name <> btrim(company_name)
UNION ALL SELECT 'factory', factory_name FROM pop.listed_company_factory WHERE factory_name ~ '&(#[0-9]+|[a-z]+)\x3b' OR factory_name <> btrim(factory_name)
UNION ALL SELECT 'finnhub', article_id::text FROM pop.finnhub_news WHERE headline ~ '&(#[0-9]+|amp|lt|gt|nbsp|quot)\x3b'
```

### C7 reasonableness — 重大訊息：主旨 1–1,700 字，款次 1–60，同一家公司同一天不超過 60 則；兩個來源的事件日晚於發言日的不到一成五
```sql
SELECT 'text' AS t, stk_code AS id, count(*) AS n FROM pop.openfun_material_info WHERE length(subject) NOT BETWEEN 1 AND 1700 OR clause NOT BETWEEN 0 AND 60 GROUP BY 2
UNION ALL SELECT 'many', stk_code || ' ' || spoke_date, count(*) FROM pop.openfun_material_info GROUP BY 2 HAVING count(*) > 60
UNION ALL SELECT 'mops', 'future event', count(*) FROM pop.material_info HAVING count(*) FILTER (WHERE event_date > spoke_date) > 0.15 * count(*)
```

### C8 reasonableness — 台股交易日的公告則數，不會低於前後兩週中位數的兩成（中位數至少 50 則）
```sql
WITH d AS (SELECT spoke_date, item_count FROM pop.openfun_material_info_day WHERE is_loaded AND extract(isodow FROM spoke_date) < 6 AND item_count > 0), m AS (SELECT a.spoke_date, a.item_count, (SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY b.item_count) FROM d b WHERE b.spoke_date BETWEEN a.spoke_date - 14 AND a.spoke_date + 14) AS median FROM d a)
SELECT * FROM m WHERE median >= 50 AND item_count < 0.2 * median AND EXISTS (SELECT 1 FROM pop.taifex_derivatives_daily t WHERE t.trade_date = m.spoke_date AND t.data_date = t.trade_date AND t.tx_close IS NOT NULL)
```

## 已知限制
- C6 的 Finnhub 部分只查標題，不查摘要；結果只記通過或失敗與列數，不寫新聞內容。
- C8 只查台股交易日。休市日公告本來就少，149 個偏少的平日全部是休市日。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 7／8 PASS，C6 FAIL | [run](../runs/2026-12-30_Q166_r157.md) | 第 157 輪：新題第一次執行。C6 是新聞標題與工廠名稱殘留網頁字元碼 → [I071](../issues/I071-html-escapes-and-float-noise.md)。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
