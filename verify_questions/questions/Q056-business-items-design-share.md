---
id: Q056
title: 上市半導體業中登記「產品設計業」（I501010）的公司占多少？營業項目都拿得到、代碼格式有效、敘述裡的代碼有拆出來嗎？
strategy: industry           # §5.1 產業
status: passing
stocks: []
window: {since: null, until: 2026-11-30}
pop_tables: [company_business_items, raw_company_info, company_basic_info_list]
crawl: []                    # 出題時（2026-11-30）company_basic_info_list 915 家的經濟部營業項目都已爬；2026-12-21 重跑時保留不補爬（§10.7 第 6 條的例外）：全表題，補齊要對 900 多家各打一次經濟部（§8.3），斷言只看已在庫的列
issues: []
last_run: 2026-12-01
---

## 決策情境
上市半導體業（產業代碼 24）中，營業項目含 I501010（產品設計業）的公司占「有營業項目代碼的公司」> 50% → 族群以 IC 設計為主，研究清單用設計業的估值框架（本益成長比）；≤ 50% → 以製造／封測為主，用資本支出與產能利用率框架。C2 FAIL 時有些公司的代碼沒進表，比例會低估。

邊界案例：2329、2337、2436 等早年登記的公司只有文字敘述、沒有代碼（L0）；6695 的代碼寫在敘述裡（C2）。母體缺 10 家不在產業鏈上的公司（[I028](../issues/I028-company-list-only-ic-chain-members.md)）。

## 決策 SQL
```sql
SELECT count(*) AS listed_semis,
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i WHERE i.stock_id = b.stk_code)) AS with_codes,
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i WHERE i.stock_id = b.stk_code AND i.code = 'I501010')) AS design,
       round(100.0 * count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i WHERE i.stock_id = b.stk_code AND i.code = 'I501010'))
             / NULLIF(count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i WHERE i.stock_id = b.stk_code)), 0), 1) AS design_pct
FROM pop.company_basic_info_list b
WHERE b.market = '上市' AND b.industry_code = '24'
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 field — 每家公司的經濟部營業項目至少有代碼或文字敘述其中一種（全表；上游本來就沒有營業項目的外國公司除外）
外國註冊公司（KY、開曼控股）不在經濟部公司登記（API 回 200 空 body），或有登記（外國公司認許）但 `Cmp_Business` 是空清單；I031 起回應帶 `registry_status`（`not_in_gcis`／`no_business_items`），這些公司在上游本來就沒有營業項目，不算違規。
```sql
SELECT r.stk_code
FROM pop.raw_company_info r
WHERE r.stk_code IN (SELECT stk_code FROM pop.company_basic_info_list)
  AND jsonb_array_length(coalesce(r.business_items->'categories', '[]'::jsonb)) = 0
  AND jsonb_array_length(coalesce(r.business_items->'narrative', '[]'::jsonb)) = 0
  AND coalesce(r.business_items->>'registry_status', '') NOT IN ('not_in_gcis', 'no_business_items')
```

### C2 completeness — 文字敘述裡以營業項目代碼開頭的條目，都有拆進代碼表（全表；與 C1 範圍不同）
經濟部有時把代碼寫在說明欄、代碼欄留空，adapter（`app/sources.py` 771 行）只看代碼欄，會把這些條目當成文字敘述，`company_business_items` 就沒有它們。
```sql
SELECT r.stk_code, n.item
FROM pop.raw_company_info r
CROSS JOIN LATERAL jsonb_array_elements_text(coalesce(r.business_items->'narrative', '[]'::jsonb)) AS n(item)
WHERE n.item ~ '^[A-Z]{1,2}[0-9]{5,6}\s'
  AND NOT EXISTS (SELECT 1 FROM pop.company_business_items i
                  WHERE i.stock_id = r.stk_code AND i.code = substring(n.item FROM '^([A-Z]{1,2}[0-9]{5,6})'))
```

### C3 validity — 代碼是 1–2 個大寫字母加 5–6 位數字、說明不為空（全表）
出題時全表 20,032 列、0 違規。
```sql
SELECT stock_id, code, "desc"
FROM pop.company_business_items
WHERE code !~ '^[A-Z]{1,2}[0-9]{5,6}$' OR "desc" IS NULL OR btrim("desc") = ''
```

### C4 availability — 經濟部營業項目的 raw 都是 found=true、沒有錯誤（全表 915 家）
```sql
SELECT stk_code, business_items->>'found' AS found, business_items->>'error' AS error
FROM pop.raw_company_info
WHERE stk_code IN (SELECT stk_code FROM pop.company_basic_info_list)
  AND (business_items IS NULL OR business_items->>'found' <> 'true' OR business_items->>'error' IS NOT NULL OR business_items ? 'source_errors')
```

## 已知限制
- `not_in_gcis` 只表示經濟部查無這個統編，沒有另外驗證它真的是外國公司；I031 修復時 99 家全部是 KY／開曼／控股公司（見 [I031](../issues/I031-gcis-empty-body-as-error.md)）。
- **沒有錯值防線**：營業項目只有經濟部一個來源。試過「TWSE 半導體業都登記 CC01080 或 I501010」，不成立：129 家有代碼的半導體業中 15 家沒有（設備商、控股公司，例：3711 日月光投控只有 H201010 一般投資業），不是錯值。
- 沒有寫唯一性：`(stock_id, code)` 有 261 組重複是經濟部清單本身重複（剖析基線：合法）；6123 的 I199990 有兩個不同說明，也是上游如此。
- 7 家早年登記的公司只有文字敘述、沒有代碼（2329、2337、2436、5490、6904、8083、8291），決策的分母只算有代碼的公司。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | FAIL（d，C2） | — | 出題試跑：C2 6 列（6695 的 6 個代碼寫在敘述裡），其餘 0 違規；開 [I029](../issues/I029-business-item-code-in-description.md) |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q056.md) | I029 修好後 4／4 PASS；6695 的 6 個代碼拆出，設計業占比 48.2% |
| 2026-12-01 | failing（C1 111、C4 99） | [run](../runs/2026-12-01_Q056.md) | I028 補進的外國註冊公司（KY、開曼控股）經濟部回 200 空 body，adapter 記成錯誤（[I031](../issues/I031-gcis-empty-body-as-error.md)） |
| 2026-12-01 | passing（4／4） | [run](../runs/2026-12-01_Q056b.md) | 指令 5 修 I031：外國公司的空營業項目改帶 `registry_status`，C1 改成排除上游本來就沒有營業項目的公司；C1 111 → 0、C4 99 → 0 |
| 2026-12-21 | PASS 4／4 | [r147](../runs/2026-12-21_Q056_r147.md) | §10.7 第 6 條的例外：保留 `crawl: []`（全表題，補齊要對 900 多家各打一次經濟部），唯讀重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
