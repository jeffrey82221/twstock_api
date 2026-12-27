---
id: Q114
title: 台積電、鴻海、國巨*、長華*、富采的董事長是不是也兼總經理（經營權集中）？公司基本資料的統一編號、董事長、實收資本額、設立日對得上經濟部商工登記（GCIS）嗎？全表人名、地址沒有未解碼的 HTML 字元參照（&#NNNNN;）、統一編號檢查碼正確、五檔欄位都在嗎？
strategy: governance         # §5.1 治理（人名欄位的編碼邊界）
status: passing
stocks: ["2330", "2317", "2327", "8070", "3714"]
window: {since: 2026-12-20, until: 2026-12-20}
pop_tables: [company_basic_info_list]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_basic_info_list
    filters: {stk_code: ["2330", "2317", "2327", "8070", "3714"]}
    budget: 5                # 出題時五檔都已在庫
issues: [I051]
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 2026-12-20。董事長同時是總經理（或總經理欄裡有董事長的名字，例：「總裁: 某董事長」）→ 「董事長兼總經理」，治理評分扣分、部位降一級；否則不動作。

**品質目的**：`company_basic_info_list` 從證交所 OpenAPI `t187ap03_L`（上市）與櫃買中心 `mopsfin_t187ap03_O`（上櫃）原樣載入。兩個上游對 Big5 以外的罕用字都輸出 HTML 數字字元參照：出題時（2026-12-20 下載）`t187ap03_L` 有 75 個欄位值、`mopsfin_t187ap03_O` 有 59 個含 `&#NNNNN;`（例：8070 長華* 總經理「某某&#21234;」= 某某勲，3714 富采董事長「某&#21452;某」= 某双某）。資料庫全表 1,995 家裡 43 家的董事長、總經理、公司名稱或地址含字元參照，管線沒有解碼。用人名做比對（董事長兼總經理、跨表找同一個人、新聞人名）時，同一個人在不同表會對不上。

另一個介面：經濟部商工登記公示資料 OpenData（`https://data.gcis.nat.gov.tw/od/data/api/5F64D864-61CB-4D0D-8AD9-492047CC1EA6?$format=json&$filter=Business_Accounting_NO eq <統一編號>`，公司登記基本資料），用統一編號查代表人、實收資本額、設立日（README §7.1 accuracy 第 1 類）。2026-12-20 下載：

| 股票 | 統一編號 | GCIS 代表人 | 實收資本額 | 設立日（民國） | 資料庫董事長 |
| --- | --- | --- | ---: | --- | --- |
| 2330 | 22099131 | 某董事長甲 | 259,323,649,700 | 0760221 | 某董事長甲 |
| 2317 | 04541302 | 某董事長乙 | 140,757,464,970 | 0630220 | 某董事長乙 |
| 2327 | 22636630 | 某董事長丙 | 5,157,821,155 | 0760909 | 某董事長丙 |
| 8070 | 23307811 | 某董事長丁 | 725,648,455 | 0780513 | 某董事長丁 |
| 3714 | 83202930 | 某双某 | 4,000,000,000 | 1100106 | 某&#21452;某 |

預期：C1 FAIL 1（3714 董事長）、C2 FAIL 43（全表）；其餘 PASS。

## 決策 SQL
```sql
SELECT DISTINCT stk_code, short_name, chairman, general_manager,
       CASE WHEN chairman IS NULL OR general_manager IS NULL THEN '資料不足'
            WHEN general_manager = chairman OR strpos(general_manager, chairman) > 0 THEN '董事長兼總經理'
            ELSE '不動作' END AS signal
FROM pop.company_basic_info_list
WHERE stk_code IN ('2330','2317','2327','8070','3714')
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 五檔的統一編號、董事長、實收資本額、設立日 = 經濟部商工登記（GCIS）
公開 repo 不放真實人名：董事長比對 GCIS 代表人姓名（UTF-8）的 MD5，不是保密用途。執行紀錄也不要寫姓名，寫「某董事長」。

```sql
WITH g(stk_code, tax_id, chairman_md5, capital, setup) AS (VALUES
  ('2330', '22099131', 'f19f80e1dcbdaf855c341d1fb10983f7', 259323649700::numeric, DATE '1987-02-21'),
  ('2317', '04541302', 'ed4aebd0e528c5e853b374411e59a87d', 140757464970, DATE '1974-02-20'),
  ('2327', '22636630', 'c5fdaa3db2103dfe7ec50f832b19772c', 5157821155, DATE '1987-09-09'),
  ('8070', '23307811', '2d9cd3effba832f4c33fc9bf455da56d', 725648455, DATE '1989-05-13'),
  ('3714', '83202930', '1e5e21064c7cd2136fd072d35870091e', 4000000000, DATE '2021-01-06'))
SELECT g.stk_code, b.tax_id, md5(b.chairman) IS NOT DISTINCT FROM g.chairman_md5 AS chairman_same, b.paid_in_capital, b.incorporation_date
FROM g JOIN (SELECT DISTINCT stk_code, tax_id, chairman, paid_in_capital, incorporation_date FROM pop.company_basic_info_list) b USING (stk_code)
WHERE b.tax_id IS DISTINCT FROM g.tax_id OR md5(b.chairman) IS DISTINCT FROM g.chairman_md5
   OR b.paid_in_capital::numeric IS DISTINCT FROM g.capital OR b.incorporation_date::date IS DISTINCT FROM g.setup
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.company_basic_info_list WHERE stk_code IN ('2330','2317','2327','8070','3714') AND tax_id IS NOT NULL
```

### C2 validity — 全表：董事長、總經理、公司名稱、全名、簡稱、地址沒有未解碼的 HTML 字元參照
```sql
SELECT DISTINCT stk_code, market, chairman, general_manager, company_name, address
FROM pop.company_basic_info_list
WHERE concat_ws('|', chairman, general_manager, company_name, full_name, short_name, address) ~ '&#[0-9]{2,7}'           -- 結尾的分號不寫（run_checks 不允許 SQL 裡有分號）
```

### C3 validity — 全表：統一編號是 8 位數字、檢查碼正確（權數 1,2,1,2,1,2,4,1；各積的位數和能被 5 整除，第 7 碼為 7 時加 1 也可）
```sql
WITH t AS (SELECT DISTINCT stk_code, tax_id FROM pop.company_basic_info_list),
d AS (
  SELECT stk_code, tax_id,
         (SELECT sum(p / 10 + p % 10)
            FROM (SELECT substr(tax_id, i, 1)::int * (ARRAY[1,2,1,2,1,2,4,1])[i] AS p FROM generate_series(1, 8) i) x) AS s
  FROM t WHERE tax_id ~ '^[0-9]{8}$')
SELECT stk_code, tax_id FROM t WHERE tax_id IS NULL OR tax_id !~ '^[0-9]{8}$'
UNION ALL
SELECT stk_code, tax_id FROM d WHERE NOT (s % 5 = 0 OR (substr(tax_id, 7, 1) = '7' AND (s + 1) % 5 = 0))
```

### C4 completeness — 五檔都有統一編號、董事長、總經理、實收資本額、設立日
```sql
SELECT s.stk_code FROM unnest(ARRAY['2330','2317','2327','8070','3714']) s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.company_basic_info_list b WHERE b.stk_code = s.stk_code
                  AND b.tax_id IS NOT NULL AND b.chairman IS NOT NULL AND b.general_manager IS NOT NULL
                  AND b.paid_in_capital IS NOT NULL AND b.incorporation_date IS NOT NULL)
```

### C5 consistency — 全表：同一個統一編號的公司全名只有一個（不同股票代號共用統一編號時名稱相同）
```sql
SELECT tax_id, count(DISTINCT full_name) AS names
FROM pop.company_basic_info_list
WHERE tax_id IS NOT NULL
GROUP BY tax_id
HAVING count(DISTINCT full_name) > 1
```

## 已知限制
- 櫃買中心 `mopsfin_t187ap03_O` 的 `Address` 是英文地址（2026-12-21 下載 903／903 家），上市 `t187ap03_L` 是中文；上游如此（L0），地址不做跨市場比對。
- 董事長、總經理是上游自由文字：法人董事寫成「XX 投資股份有限公司代表人：某某」、總經理寫成「總裁: 某董事長」「執行長：某某」（全表 23 家含冒號），是上游的填法（L7），不斷言；決策用 `strpos` 找名字。
- GCIS 的 `Share_Val`（面額）是整數（國巨* 2.5 元顯示 2），本題不用；發行股數 `Equity_Amt` 留給 Q113 的面額問題。
- 只抽 5 檔對 GCIS；GCIS 代表人是登記的代表人，法人董事時與公司公告的董事長可能不同。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 124 輪）：SQL 都可執行、沒有 WARN §5.2；五檔已在庫、dry-run 0；C1 FAIL 1（3714 董事長「某&#21452;某」vs GCIS「某双某」）、C2 FAIL 43（全表字元參照）、C3 ～ C5 PASS（全表 1,995 家統一編號檢查碼都對）；決策 2317、2330、3714 董事長兼總經理；golden GCIS 公司登記基本資料，2026-12-20 下載 |
| 2026-12-21 | FAIL（C1 1、C2 43） | [r131](../runs/2026-12-21_Q114_r131.md) | 第一次正式執行（第 131 輪，使用者指定）：3714 董事長「某&#21452;某」vs GCIS「某双某」；全表 43 家含字元參照；開 [I051](../issues/I051-basic-info-html-character-references.md)（S3）；上櫃地址全是英文（L0，已知限制） |
| 2026-12-21 | PASS（5／5） | [r132](../runs/2026-12-21_Q114_r132.md) | 修復同步（第 132 輪）：I051 修後 C1、C2 PASS（3714「某双某」、全表 0 列字元參照）；I051 closed |
