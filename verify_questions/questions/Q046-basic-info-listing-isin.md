---
id: Q046
title: 上市半導體業中掛牌未滿 5 年的新公司占多少？公司基本資料的上市日、產業別和 TWSE 證券編碼查詢（ISIN）一樣嗎？
strategy: industry           # §5.1 產業
status: draft
stocks: ["1101", "1103", "2002", "2308", "2317", "2330", "2454", "2882", "7769", "2501", "2903", "1342"]
window: {since: null, until: 2026-11-29}
pop_tables: [company_basic_info_list]
crawl: []                    # 出題時（2026-11-29）上市 480 家、上櫃 392 家都在；golden 12 檔都已爬
issues: []
last_run: null
---

## 決策情境
上市半導體業（產業代碼 24）中，掛牌未滿 5 年的公司占比 > 20% → 族群仍在擴張，研究清單優先納入新掛牌公司；≤ 20% → 以既有權值股為主。C1 FAIL 時（上市日或產業別錯）結論不可信。

邊界案例：7769 鴻勁 2025-11-27 掛牌（剛滿 1 年）；1101 1962 年掛牌（最早一批）；2882 金控；產業代碼 14、18、20 的名稱兩邊寫法不同（見 C1）。

## 決策 SQL
```sql
SELECT count(*) AS n_semis,
       count(*) FILTER (WHERE listing_date > (now() AT TIME ZONE 'Asia/Taipei')::date - INTERVAL '5 years') AS listed_within_5y,
       round(100.0 * count(*) FILTER (WHERE listing_date > (now() AT TIME ZONE 'Asia/Taipei')::date - INTERVAL '5 years') / count(*), 1) AS pct,
       CASE WHEN count(*) FILTER (WHERE listing_date > (now() AT TIME ZONE 'Asia/Taipei')::date - INTERVAL '5 years') > 0.2 * count(*)
            THEN '擴張' ELSE '以權值股為主' END AS signal
FROM pop.company_basic_info_list
WHERE market = '上市' AND industry_code = '24'
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上市日、產業別 = TWSE 證券編碼查詢（ISIN），12 檔完全相等
golden 來自 `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（TWSE 的 ISIN 編碼系統），管線用的是 TWSE OpenAPI `t187ap03_L`（`app/sources.py`）。兩者是不同系統：OpenAPI 的資料來自公司申報（MOPS），ISIN 是編碼登記。產業代碼 14、18、20 在 OpenAPI 叫「建材營造」「貿易百貨」「其他」，ISIN 叫「建材營造業」「貿易百貨業」「其他業」，比對前補上「業」（全部 480 家上市只有這 3 種寫法差異，56 家）。
```sql
WITH golden(stk_code, listing_date, industry) AS (VALUES
  ('1101', DATE '1962-02-09', '水泥工業'),       -- 出處：isin.twse.com.tw/isin/C_public.jsp?strMode=2，取得於 2026-11-29（以下同）
  ('2002', DATE '1974-12-26', '鋼鐵工業'),
  ('1103', DATE '1969-11-14', '水泥工業'),
  ('2308', DATE '1988-12-19', '電子零組件業'),
  ('2317', DATE '1991-06-18', '其他電子業'),
  ('2330', DATE '1994-09-05', '半導體業'),
  ('2454', DATE '2001-07-23', '半導體業'),
  ('2882', DATE '2001-12-31', '金融保險業'),
  ('7769', DATE '2025-11-27', '半導體業'),
  ('2501', DATE '1967-10-28', '建材營造業'),
  ('2903', DATE '1978-10-11', '貿易百貨業'),
  ('1342', DATE '2020-11-24', '其他業')
), b AS (
  SELECT stk_code, listing_date,
         CASE WHEN industry_code IN ('14','18','20') THEN industry_name || '業' ELSE industry_name END AS industry
  FROM pop.company_basic_info_list
)
SELECT g.stk_code, g.listing_date AS golden_listing, b.listing_date AS db_listing, g.industry AS golden_industry, b.industry AS db_industry
FROM golden g LEFT JOIN b USING (stk_code)
WHERE b.stk_code IS NULL OR b.listing_date <> g.listing_date OR b.industry <> g.industry
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.company_basic_info_list
WHERE stk_code IN ('1101','2002','1103','2308','2317','2330','2454','2882','7769','2501','2903','1342')
```

### C2 completeness — 全表每家公司都有上市日、產業代碼與名稱、實收資本額、統一編號
出題時（2026-11-29）872 家、0 違規。
```sql
SELECT stk_code, short_name, listing_date, industry_code, industry_name, paid_in_capital, tax_id
FROM pop.company_basic_info_list
WHERE listing_date IS NULL OR industry_code IS NULL OR industry_name IS NULL OR paid_in_capital IS NULL OR tax_id IS NULL
```

### C3 uniqueness — 一個統一編號只對應一個股票代號（全表；特別股另有代號，但不在本表）
```sql
SELECT tax_id, array_agg(stk_code ORDER BY stk_code) AS stk_codes
FROM pop.company_basic_info_list
GROUP BY tax_id HAVING count(*) > 1
```

### C4 reasonableness — 上市（櫃）日不早於公司成立日（全表）
```sql
SELECT stk_code, short_name, incorporation_date, listing_date
FROM pop.company_basic_info_list
WHERE listing_date < incorporation_date
```

## 已知限制
- golden 只挑「沒有轉上市、沒有換發 ISIN」的 12 檔。全表比對時有 5 家上市日與 ISIN 不同，但 DB 與 MOPS 公司基本資料（t05st03）一致，是 ISIN 的日期定義不同，不是錯值：3054（DB／MOPS 2002-11-18，ISIN 2026-09-01）、6869（2023-03-14 vs 2024-06-19）、7780（2025-09-09 vs 2026-01-19）的 ISIN 日期較晚，可能是轉上市或換發新 ISIN 的日期；1449（1992-05-06 vs 1992-03-12）、6133（2003-08-25 vs 2003-08-15）原因不明。1449、6133、3054 已用 MOPS t05st03 查證（2026-11-29）。
- 「掛牌年數」用的是 OpenAPI 的上市日期：從上櫃轉上市的公司，這個日期可能是首次掛牌日，不是轉上市日。
- 只驗上市；上櫃的 ISIN 在 `strMode=4`，不在本題範圍。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 12／12 相符，C2–C4 0 違規；決策 43 家半導體中 8 家未滿 5 年（18.6%） |
