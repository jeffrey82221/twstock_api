---
id: Q066
title: 上市食品工業公司中，營業項目登記食品什貨零售（F203010）的比例是否過半？母體對得上 TWSE ISIN、基本資料都拿得到、營業項目沒有互相矛盾的重複嗎？
strategy: industry           # §5.1 產業
status: passing
stocks: []                   # 母體題：上市食品工業（industry_code 02），2026-12-05 TWSE ISIN 24 家
window: {since: 2026-12-05, until: 2026-12-05}
pop_tables: [company_basic_info_list, company_business_items, raw_company_info]
crawl:                       # 自足（README §10.7 第 6 步）：不等全表母體回補，只補 golden 的 24 家
  - seed: company_list
    filters: {stk_code: ["1201", "1203", "1210", "1213", "1215", "1216", "1217", "1218", "1219", "1220", "1225", "1227", "1229", "1231", "1232", "1233", "1234", "1235", "1236", "1256", "1702", "1737", "7780", "7791"]}
    budget: 24
  - seed: company_basic_info_list
    filters: {stk_code: ["1201", "1203", "1210", "1213", "1215", "1216", "1217", "1218", "1219", "1220", "1225", "1227", "1229", "1231", "1232", "1233", "1234", "1235", "1236", "1256", "1702", "1737", "7780", "7791"]}
    budget: 24               # 經濟部商工登記＋TWSE 基本資料；連帶 company_business_items
issues: []
last_run: 2026-12-31
---

## 決策情境
上市食品工業公司中，營業項目有 F203010（食品什貨、飲料零售業）的家數比例 > 50% → 產業研究時把通路業者（統一超、全家）列入比較組；否則只比同業。

邊界案例：7780 大研生醫 2026-01-19 才上市（新上市）；1256 鮮活果汁-KY 是外國註冊公司，經濟部商工登記查無資料（I031：`registry_status = not_in_gcis`，合法的空營業項目）；1229 聯華、1702 南僑、1737 臺鹽的代號不在 12xx 區段。

PIT：產業別與營業項目都是**現在**的登記（I034，README §13.3 第 7 條），本題只回答「今天」的結構，不能拿來回測。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code FROM pop.company_basic_info_list WHERE market = '上市' AND industry_code = '02'
)
SELECT count(*) AS food_listed,
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i
                                      WHERE i.stock_id = f.stk_code AND i.code = 'F203010')) AS with_f203010,
       round(100.0 * count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i
                                                     WHERE i.stock_id = f.stk_code AND i.code = 'F203010')) / NULLIF(count(*), 0), 1) AS pct,
       CASE WHEN count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pop.company_business_items i
                                                WHERE i.stock_id = f.stk_code AND i.code = 'F203010')) > 0.5 * count(*)
            THEN '列入通路比較組' ELSE '只比同業' END AS signal
FROM f
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上市食品工業的母體 = TWSE 證券編碼查詢（ISIN）的「食品工業」上市股（雙向）
golden 來自 `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（上市，產業別欄「食品工業」、CFICode ESVUFR），取得於 2026-12-05 12:17，和管線用的 OpenAPI t187ap03 不是同一個 endpoint（README §7.1 accuracy 第 1 類：主檔類）。抓得到 adapter 的產業代碼錯置與母體漏收（I028），抓不到 TWSE 兩邊同時錯。
```sql
WITH golden(stk_code) AS (VALUES
  ('1201'), ('1203'), ('1210'), ('1213'), ('1215'), ('1216'), ('1217'), ('1218'), ('1219'), ('1220'),
  ('1225'), ('1227'), ('1229'), ('1231'), ('1232'), ('1233'), ('1234'), ('1235'), ('1236'), ('1256'),
  ('1702'), ('1737'), ('7780'), ('7791')
), db AS (
  SELECT stk_code FROM pop.company_basic_info_list WHERE market = '上市' AND industry_code = '02'
)
SELECT 'ISIN 有、DB 沒有' AS side, g.stk_code FROM golden g WHERE g.stk_code NOT IN (SELECT stk_code FROM db)
UNION ALL
SELECT 'DB 有、ISIN 沒有', d.stk_code FROM db d WHERE d.stk_code NOT IN (SELECT stk_code FROM golden)
```
可比對列數（雙方都有的家數；預期 24）：
```sql
SELECT count(*) FROM pop.company_basic_info_list
WHERE market = '上市' AND industry_code = '02'
  AND stk_code IN ('1201','1203','1210','1213','1215','1216','1217','1218','1219','1220','1225','1227',
                   '1229','1231','1232','1233','1234','1235','1236','1256','1702','1737','7780','7791')
```

### C2 availability — 現行上市櫃清單（`listed_company_list`）的每一家，基本資料 raw 都是 found（全表）
`raw_company_info` found=false 約 17%（清空前 17.7%）都應該是產業鏈平台上的興櫃／下市代號（I014、I015）；上市櫃公司拿不到基本資料，就進不了 `company_basic_info_list`，所有主題 seed 都不會有它（README §8.1）。還沒回補到的代號不算違規。
```sql
SELECT l.stk_code, l.company_name, r.basic->>'found' AS found, left(r.basic->>'error', 80) AS error
FROM pop.listed_company_list l
JOIN pop.raw_company_info r ON r.stk_code = l.stk_code
WHERE r.basic IS NULL OR r.basic->>'found' IS DISTINCT FROM 'true'
```
可比對列數（已回補的上市櫃公司；母體回補完成後應等於 `listed_company_list` 的列數）：
```sql
SELECT count(*) FROM pop.listed_company_list l JOIN pop.raw_company_info r ON r.stk_code = l.stk_code
```

### C3 uniqueness — 食品工業公司的同一營業項目代碼，不會有兩種不同的敘述
經濟部清單有完全相同的重複列（全表 16 家，剖析基線歸「合法」，決策用 `EXISTS` 不受影響）；同一代碼兩種敘述才是互相矛盾的實體。
```sql
SELECT i.stock_id, i.code, count(DISTINCT i."desc") AS n_desc, array_agg(DISTINCT left(i."desc", 30)) AS descs
FROM pop.company_business_items i
JOIN pop.company_basic_info_list b ON b.stk_code = i.stock_id AND b.industry_code = '02'
GROUP BY 1, 2 HAVING count(DISTINCT i."desc") > 1
```

### C4 completeness — 每一家上市食品工業公司都有營業項目，或經濟部明確回報沒有（`registry_status`）
```sql
SELECT b.stk_code, b.company_name, r.business_items->>'registry_status' AS registry_status
FROM pop.company_basic_info_list b
JOIN pop.raw_company_info r ON r.stk_code = b.stk_code
WHERE b.market = '上市' AND b.industry_code = '02'
  AND NOT EXISTS (SELECT 1 FROM pop.company_business_items i WHERE i.stock_id = b.stk_code)
  AND r.business_items->>'registry_status' IS NULL
```

### C5 validity — 營業項目代碼符合經濟部格式（1 碼大類＋1 碼英數＋5 碼數字，全表）
出題時全表 40,303 列、0 違規。
```sql
SELECT stock_id, code, left("desc", 30) AS descr FROM pop.company_business_items
WHERE code !~ '^[A-Z][A-Z0-9][0-9]{5}$'
```

## 已知限制
- 沒有時點正確性斷言：產業別、營業項目都只有現行版本（I034），不是週期性資料（README §13.5 只要求週期性資料）。
- C1 的 golden 是 2026-12-05 的 ISIN；之後有新上市或轉列產業別時要重抓（7780、7791 都是近一年新上市）。
- 1702 南僑是控股公司，營業項目只有 H201010 一般投資業，零售在子公司；21／24 家登記 ZZ99999（概括條款），形式上都能零售，決策只看明確登記的 F203010。
- C2 在母體回補完成前，可比對列數會少於 `listed_company_list`；FAIL 的列如果是回補當下經濟部逾時，先依 §10.5 重試。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：C2 PASS（可比對 1,988 家上市櫃，全部 found）、C3–C5 0 違規；`company_basic_info_list` 回補中，C1 可比對 0（INCONCLUSIVE） |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q066.md) | 第一次執行；crawl 改成自足（24 家）；17／24 = 70.8% → 列入通路比較組；C1 可比對 24、C2 1,988 |
| 2026-12-21 | PASS 5／5 | [r144](../runs/2026-12-21_Q066_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
| 2026-12-31 | 4／5 PASS，C2 FAIL | [run](../runs/2026-12-31_Q066_r162.md) | 第 162 輪：更新名單後 3 家新上櫃公司查無 → I081 |
| 2026-12-31 | 5／5 PASS | [run](../runs/2026-12-31_Q066_r163.md) | 第 163 輪：I081 更新後通過 |
