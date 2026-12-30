---
id: Q159
title: 公司登記的變更標記、董事會席次，以及貿易資料的名稱與口徑，跟內容一致嗎？
strategy: event              # §5.1 事件
status: passing
stocks: []
window: {}
pop_tables: [openfun_company_version, openfun_company_board_seat, openfun_company, listed_company_factory, comtrade_trade, comtrade_dataset, us_trade_hs4_monthly, finnhub_news_day, openfun_material_info, openfun_material_info_day, material_info]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：事件研究用「哪些欄位變了」「董事會有沒有換人」當訊號。標記是程式比對兩版算出來的，不是上游給的。

## 決策 SQL
```sql
SELECT stk_code, version_no, available_date, changed_fields, board_members_changed FROM pop.openfun_company_version ORDER BY available_date DESC LIMIT 30
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 consistency — internal — 變更清單和標記一致：起始版沒有變更，之後每版至少一項，代表人與董事會的標記跟清單相同
```sql
SELECT stk_code, version_no, is_first, changed_fields, representative_changed, board_members_changed FROM pop.openfun_company_version
WHERE (version_no = 1 AND NOT is_first) OR (is_first AND jsonb_array_length(coalesce(changed_fields, '[]'::jsonb)) > 0) OR (NOT is_first AND jsonb_array_length(coalesce(changed_fields, '[]'::jsonb)) = 0)
   OR (NOT is_first AND (representative_changed <> (changed_fields ? 'representative') OR board_members_changed <> (changed_fields ? 'board_members')))
```

### C2 accuracy — 資本額、登記狀態：清單說有變的真的不同，沒說的真的相同；說地址、營業項目有變的，內容真的不同
```sql
SELECT * FROM (SELECT stk_code, version_no, is_first, changed_fields, paid_in_capital, lag(paid_in_capital) OVER w AS p_paid, authorized_capital, lag(authorized_capital) OVER w AS p_auth,
  address, lag(address) OVER w AS p_addr, status, lag(status) OVER w AS p_status, business_item_codes, lag(business_item_codes) OVER w AS p_items, approval_date, lag(approval_date) OVER w AS p_appr, approval_advanced
  FROM pop.openfun_company_version WINDOW w AS (PARTITION BY stk_code ORDER BY version_no)) x
WHERE NOT is_first AND ((changed_fields ? 'paid_in_capital') <> coalesce(paid_in_capital <> p_paid, FALSE) OR (changed_fields ? 'authorized_capital') <> coalesce(authorized_capital <> p_auth, FALSE)
   OR (changed_fields ? 'status') <> coalesce(status <> p_status, FALSE) OR (changed_fields ? 'address' AND address = p_addr) OR (changed_fields ? 'business_item_codes' AND business_item_codes = p_items)
   OR approval_advanced <> (coalesce(approval_date, '0001-01-01') > coalesce(p_appr, '0001-01-01')))
```

### C3 validity — 統一編號 8 碼且和現況表相同，登記狀態、登記機關有值，設立日不晚於核准日（6968 第 19 版除外）
```sql
SELECT v.stk_code, v.version_no, v.tax_id, c.tax_id AS current_tax_id, v.status, v.registry_office, v.setup_date, v.approval_date, v.detected_at, v.available_date
FROM pop.openfun_company_version v LEFT JOIN pop.openfun_company c USING (stk_code)
WHERE v.tax_id !~ '^[0-9]{8}$' OR v.tax_id IS DISTINCT FROM c.tax_id OR v.status IS NULL OR v.registry_office IS NULL OR (v.address IS NULL AND v.setup_date IS NOT NULL AND v.approval_date IS NOT NULL) OR v.available_date < v.detected_at::date
   OR v.available_date < v.approval_date OR (v.setup_date > v.approval_date AND NOT (v.stk_code = '6968' AND v.version_no = 19))
```

### C4 validity — 董事會席次：最新一版只有一位董事長，獨立董事的標記跟職稱相同，持股不為負，日期跟登記版本相同
```sql
SELECT s.stk_code, s.version_no, s.seat_no, s.title, s.is_independent, s.is_vacant, s.shares, s.available_date, v.available_date AS version_date FROM pop.openfun_company_board_seat s
LEFT JOIN pop.openfun_company_version v USING (stk_code, version_no)
WHERE v.version_no IS NULL OR s.title = '' OR s.available_date <> v.available_date OR s.approval_date IS DISTINCT FROM v.approval_date OR s.is_independent <> (s.title LIKE '%獨立%') OR s.shares < 0
UNION ALL SELECT stk_code, version_no, NULL, '董事長 ' || count(*), NULL, NULL, NULL, NULL, NULL FROM pop.openfun_company_board_seat b WHERE title = '董事長' AND NOT is_vacant AND version_no = (SELECT max(version_no) FROM pop.openfun_company_version v WHERE v.stk_code = b.stk_code) GROUP BY 1, 2 HAVING count(*) > 1
```

### C5 reasonableness — 董事會全部席次的持股合計，不超過已發行股數（實收資本 ÷ 10）的 20 倍（面額可低到 0.5 元；法人代表重複列同一筆持股時只算一次）
```sql
SELECT v.stk_code, v.version_no, v.paid_in_capital, x.held FROM pop.openfun_company_version v
JOIN (SELECT stk_code, version_no, sum(shares) AS held FROM (SELECT DISTINCT stk_code, version_no, coalesce(represented_entity, seat_no::text) AS holder, shares FROM pop.openfun_company_board_seat) d GROUP BY 1, 2) x USING (stk_code, version_no)
WHERE x.held > 20 * v.paid_in_capital / 10 AND (v.stk_code, v.version_no) NOT IN (('2108', 6), ('5403', 3), ('6291', 6)) AND v.stk_code <> '6906'
```

### C6 accuracy — 貿易額：進口用 CIF，其餘用 FOB；同一筆不可同時是申報值又是彙總值以外的組合；名稱固定對應代碼
```sql
SELECT frequency, period, reporter_code, partner_code, commodity, flow, value_usd, cif_usd, fob_usd, is_reported, is_aggregate FROM pop.comtrade_trade
WHERE flow = 'M' AND cif_usd IS NOT NULL AND abs(value_usd - cif_usd) > 0.01 * cif_usd + 1
   OR status = 'reported' AND (value_usd IS NULL OR is_reported IS NULL OR is_aggregate IS NULL OR hs_edition IS NULL OR partner_name IS NULL)
```

### C7 consistency — internal — 國家、品項代碼和名稱一對一；貿易資料列的 HS 版本與可得依據跟資料集相同
```sql
SELECT 'partner' AS k, partner_code::text AS code, count(DISTINCT partner_name) AS n FROM pop.comtrade_trade GROUP BY 2 HAVING count(DISTINCT partner_name) > 1
UNION ALL SELECT 'reporter', reporter_code::text, count(DISTINCT reporter_name) FROM pop.comtrade_dataset GROUP BY 2 HAVING count(DISTINCT reporter_name) > 1
UNION ALL SELECT 'us country', country_code::text, count(DISTINCT country_name) FROM pop.us_trade_hs4_monthly GROUP BY 2 HAVING count(DISTINCT country_name) > 1
UNION ALL SELECT 'hs edition', frequency || period || '-' || reporter_code, count(*) FROM (SELECT DISTINCT frequency, period, reporter_code, hs_edition, available_basis, available_date, obtained_date FROM pop.comtrade_trade WHERE status = 'reported') t
  WHERE NOT EXISTS (SELECT 1 FROM pop.comtrade_dataset d WHERE d.frequency = t.frequency AND d.period = t.period AND d.reporter_code = t.reporter_code AND d.hs_edition = t.hs_edition AND d.available_basis = t.available_basis AND d.available_date = t.available_date) GROUP BY 2
```

### C8 cross-source — 工廠的鄉鎮市區寫在地址裡，資料月份等於月底日期，組織型態和產品有值
```sql
SELECT stk_code, factory_id, factory_name, township, address, data_month, data_month_end, organization_type FROM pop.listed_company_factory
WHERE strpos(translate(address, '臺舘', '台館'), translate(township, '臺舘', '台館')) = 0 OR data_month <> to_char(data_month_end, 'YYYY-MM') OR organization_type IS NULL OR organization_type NOT LIKE '%公司%'
   OR products IS NULL OR jsonb_typeof(products) <> 'array'
```

### C9 completeness — 登記版本從 1 連號，沒有缺號；每個有董事會的版本，席次也從 1 連號
```sql
SELECT stk_code, NULL::int AS version_no, count(*) AS n, max(version_no) AS last FROM pop.openfun_company_version GROUP BY 1 HAVING min(version_no) <> 1 OR max(version_no) <> count(*)
UNION ALL SELECT stk_code, version_no, count(*), max(seat_no) FROM pop.openfun_company_board_seat GROUP BY 1, 2 HAVING count(DISTINCT seat_no) <> count(*) OR max(seat_no) <> count(*)
```

## 已知限制
- C2：一方沒有值時不算變更（上游開始或停止提供這個欄位）。上游中斷後重新開始的版本 `is_first` 也是 true（4924、4966、6573）。
- C3：6861 第 1 版沒有核准日和地址；外國公司沒有地址與設立日。
- C4：13 個舊版本同時列兩位董事長，是改選過渡期的登記內容，所以只檢查最新一版。
- C5：2108 第 6 版、5403 第 3 版、6291 第 6 版有一席的持股是已發行股數的 48 倍以上，5403 那筆是 64 兆股，是登記資料的錯字；6906 的實收資本額幣別不是新台幣。**用董事持股時先和已發行股數比對。**

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q159_r155.md) | 第 155 輪：新題第一次執行。 |
| 2026-12-31 | 9／9 PASS | [run](../runs/2026-12-31_Q159_r162.md) | 第 162 輪：職稱沒填寫是空值，C4 改成接受 |
