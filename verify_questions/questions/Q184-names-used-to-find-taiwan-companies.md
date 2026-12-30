---
id: Q184
title: 用來在美國申報裡找台灣公司的英文名稱，會不會漏掉公司或認錯人？
strategy: 事件
status: passing
stocks: []
window: {}
pop_tables: [sec_tw_alias_list, sec_tw_mention, listed_company_list]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：任一交易日，要從美國申報找出被點名的台股。

**決策規則**：名稱清單有列、而且同一時間只指一家公司，才採用命中結果。

## 決策 SQL
```sql
SELECT stock_id, company_name, string_agg(alias, '、' ORDER BY alias) AS names FROM pop.sec_tw_alias_list WHERE stock_id IN ('2330', '2317', '3231', '2303', '2454') GROUP BY 1, 2 ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 現行上市櫃公司至少 99% 有英文名稱可以搜尋
```sql
SELECT count(*) AS listed, count(a.stock_id) AS named FROM pop.listed_company_list l LEFT JOIN (SELECT DISTINCT stock_id FROM pop.sec_tw_alias_list) a ON a.stock_id = l.stk_code HAVING count(a.stock_id) < 0.99 * count(*)
```

### C2 uniqueness — 同一個名稱在同一段期間只指一家公司
```sql
SELECT a.alias, a.stock_id, b.stock_id AS other, a.valid_from, a.valid_to FROM pop.sec_tw_alias_list a JOIN pop.sec_tw_alias_list b ON lower(a.alias) = lower(b.alias) AND a.stock_id < b.stock_id AND a.valid_from <= b.valid_to AND b.valid_from <= a.valid_to
```

### C3 validity — 名稱是英文、代號是四碼（存託憑證是 91 開頭的六碼）、期間先後正確
```sql
SELECT stock_id, alias, valid_from, valid_to FROM pop.sec_tw_alias_list WHERE alias !~ '[A-Za-z]' OR stock_id !~ '^([0-9]{4}|91[0-9]{4})$' OR valid_from > valid_to OR alias_kind NOT IN ('legal', 'short', 'former')
```

### C4 accuracy — 美國年報原文使用的公司全名，清單裡都有，而且代號正確
```sql
-- 出處：NVIDIA 10-K 0001045810-26-000021 Item 1（前三列）與 AMD 10-K 0000002488-26-000018（聯電），讀取於 2026-12-31
WITH golden(stock_id, name) AS (VALUES ('2330', 'Taiwan Semiconductor Manufacturing'), ('2317', 'Hon Hai Precision Industry'), ('3231', 'Wistron'), ('2303', 'United Microelectronics'))
SELECT g.stock_id, g.name FROM golden g WHERE NOT EXISTS (SELECT 1 FROM pop.sec_tw_alias_list a WHERE a.stock_id = g.stock_id AND lower(a.alias) = lower(g.name))
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.sec_tw_alias_list WHERE stock_id IN ('2330', '2317', '3231', '2303')
```

### C5 consistency — 每一筆點名用的名稱都在清單裡，指同一家公司
```sql
SELECT m.stock_id, m.alias, count(*) AS n FROM pop.sec_tw_mention m WHERE NOT EXISTS (SELECT 1 FROM pop.sec_tw_alias_list a WHERE a.stock_id = m.stock_id AND lower(a.alias) = lower(m.alias)) GROUP BY 1, 2
```

### C6 point-in-time — 點名的申報日落在名稱的有效期間內，不會把後來改名的公司套到舊申報
```sql
SELECT m.stock_id, m.alias, m.filing_date FROM pop.sec_tw_mention m WHERE NOT EXISTS (SELECT 1 FROM pop.sec_tw_alias_list a WHERE a.stock_id = m.stock_id AND lower(a.alias) = lower(m.alias) AND m.filing_date BETWEEN a.valid_from AND a.valid_to)
```

### C7 freshness — 清單取得日不早於最近一次掃描的 7 天前
```sql
SELECT max(a.obtained_date) AS names, (SELECT max(obtained_date) FROM pop.sec_filing_scan) AS scans FROM pop.sec_tw_alias_list a HAVING max(a.obtained_date) < (SELECT max(obtained_date) FROM pop.sec_filing_scan) - 7 OR max(a.obtained_date) IS NULL
```

### C8 reasonableness — 名稱至少 3 個字元，每家公司不超過 10 個名稱（太短或太多就容易認錯）
```sql
SELECT stock_id, count(*) AS names, min(length(alias)) AS shortest FROM pop.sec_tw_alias_list GROUP BY 1 HAVING count(*) > 10 OR min(length(alias)) < 3
```

## 已知限制
- 清單是現值。公司過去用過、清單沒有列的名稱不會被找到。
- 這張表是文字清單，沒有數值，所以沒有精確性可以檢查。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q184_r161.md) | 第 161 輪：新題第一次執行 |
