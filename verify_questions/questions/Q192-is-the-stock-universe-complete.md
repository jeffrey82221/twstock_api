---
id: Q192
title: 今天可以買的台股有哪些？名單、當日行情和董監資料有沒有缺漏或過期？
strategy: 市場
status: passing
stocks: []
window: {}
pop_tables: [listed_company_list, delisted_company_list, ohlcv_daily_current, ohlcv_current_day_list, company_basic_info_list, company_valuation, openfun_company_board_seat, sec_tw_alias_list]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：任一交易日，準備選股之前。

**決策規則**：名單完整、行情連續才開始選股。查不到的公司先補資料，不直接跳過。

## 決策 SQL
```sql
SELECT b.market, count(*) AS companies, min(b.listing_date) AS earliest, max(b.listing_date) AS latest FROM pop.listed_company_list l JOIN pop.company_basic_info_list b USING (stk_code) GROUP BY 1 ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 有估值或行情的公司，都在現行名單或下市名單裡
```sql
SELECT t.stk_code FROM (SELECT stk_code FROM pop.company_valuation UNION SELECT stk_code FROM pop.ohlcv_daily) t WHERE NOT EXISTS (SELECT 1 FROM pop.listed_company_list l WHERE l.stk_code = t.stk_code) AND NOT EXISTS (SELECT 1 FROM pop.delisted_company_list d WHERE d.stk_code = t.stk_code)
```

### C2 accuracy — 四家公司的簡稱和證交所除權息計算結果表相同
```sql
-- 出處：證交所 rwd/zh/exRight/TWT49U 2026-12-01～12-18，讀取於 2026-12-31
WITH golden(stk_code, name) AS (VALUES ('1437', '勤益控'), ('2345', '智邦'), ('3701', '大眾控'), ('2330', '台積電'))
SELECT g.stk_code, g.name, l.company_name FROM golden g LEFT JOIN pop.listed_company_list l USING (stk_code) WHERE l.company_name IS DISTINCT FROM g.name
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.listed_company_list WHERE stk_code IN ('1437', '2345', '3701', '2330')
```

### C3 availability — 上市、上櫃兩個來源都有回應：現行名單各至少 800 家，下市名單各至少 100 家
```sql
SELECT m.market, (SELECT count(*) FROM pop.listed_company_list l JOIN pop.company_basic_info_list b USING (stk_code) WHERE b.market = m.market) AS listed, (SELECT count(*) FROM pop.delisted_company_list d WHERE d.market = m.market) AS delisted FROM (VALUES ('上市'), ('上櫃')) AS m(market) WHERE (SELECT count(*) FROM pop.listed_company_list l JOIN pop.company_basic_info_list b USING (stk_code) WHERE b.market = m.market) < 800 OR (SELECT count(*) FROM pop.delisted_company_list d WHERE d.market = m.market) < 100
```

### C4 reasonableness — 每個市場一年下市 1～40 家，現行名單合計 1,800～2,300 家
```sql
SELECT market, y::text, n FROM (SELECT market, extract(year FROM delisting_date) AS y, count(*) AS n FROM pop.delisted_company_list WHERE delisting_date BETWEEN DATE '2005-01-01' AND DATE '2025-12-31' GROUP BY 1, 2) z WHERE n > 40 UNION ALL SELECT 'listed', 'all', count(*) FROM pop.listed_company_list HAVING count(*) NOT BETWEEN 1800 AND 2300
```

### C5 freshness — 下市名單在最近半年內，兩個市場都有新的紀錄
```sql
SELECT m.market, max(d.delisting_date) AS latest FROM (VALUES ('上市'), ('上櫃')) AS m(market) LEFT JOIN pop.delisted_company_list d USING (market) GROUP BY 1 HAVING max(d.delisting_date) IS NULL OR max(d.delisting_date) < (now() AT TIME ZONE 'Asia/Taipei')::date - 183
```

### C6 consistency — 下市公司的最後一筆行情，落在下市日之前 31 天內
```sql
SELECT d.stk_code, d.delisting_date, o.last_trade FROM pop.delisted_company_list d JOIN (SELECT stk_code, max(trade_date) AS last_trade FROM pop.ohlcv_daily GROUP BY 1) o USING (stk_code) WHERE d.delisting_date - o.last_trade NOT BETWEEN 1 AND 31
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.delisted_company_list d WHERE EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = d.stk_code)
```

### C7 completeness — 要抓的每一檔、每個交易日都有當日行情
```sql
SELECT l.stk_code, l.trade_date FROM pop.ohlcv_current_day_list l LEFT JOIN pop.ohlcv_daily_current c USING (stk_code, trade_date) WHERE c.close IS NULL
```

### C8 point-in-time — 當日行情沒有未來的日期，也沒有週日
```sql
SELECT stk_code, trade_date FROM pop.ohlcv_daily_current WHERE trade_date > (now() AT TIME ZONE 'Asia/Taipei')::date OR extract(isodow FROM trade_date) = 7
```

### C9 consistency — 收盤價減掉交易所公布的漲跌，等於前一個交易日的收盤價
```sql
WITH c AS (SELECT stk_code, trade_date, close, change, lag(close) OVER (PARTITION BY stk_code ORDER BY trade_date) AS before FROM pop.ohlcv_daily_current) SELECT * FROM c WHERE before IS NOT NULL AND change IS NOT NULL AND abs(close - change - before) > 0.001
```

可比對列數：
```sql
WITH c AS (SELECT change, lag(close) OVER (PARTITION BY stk_code ORDER BY trade_date) AS before FROM pop.ohlcv_daily_current) SELECT count(*) AS comparable FROM c WHERE before IS NOT NULL AND change IS NOT NULL
```

### C10 freshness — 董監名單最新的一版，離登記資料抓取日不超過 45 天
```sql
SELECT max(b.available_date) AS latest, (SELECT max(fetched_at)::date FROM pop.openfun_company) AS fetched FROM pop.openfun_company_board_seat b HAVING max(b.available_date) IS NULL OR max(b.available_date) < (SELECT max(fetched_at)::date FROM pop.openfun_company) - 45
```

### C11 availability — 英文名稱清單的兩個來源（貿易署登記、公司基本資料）都有回應
```sql
SELECT s.source_like, count(a.alias) AS n FROM (VALUES ('trade_registry%'), ('MOPS%')) AS s(source_like) LEFT JOIN pop.sec_tw_alias_list a ON a.source LIKE s.source_like GROUP BY 1 HAVING count(a.alias) < 100
```

## 已知限制
- 行情連續性（C9）遇到除權息日會跳過，因為交易所不公布那天的漲跌。
- 當日行情只抽樣 20 檔、2026-12，不能代表全市場。
- C6 只有 7 家下市公司有行情可以比對。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 11／11 PASS | [run](../runs/2026-12-31_Q192_r161.md) | 第 161 輪：新題第一次執行 |
