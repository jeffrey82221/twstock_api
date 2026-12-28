---
id: Q124
title: 2330、1101、2317、3324、6488、2412 在台灣各有幾間登記工廠、做哪些產品？名錄有沒有漏抓公司、漏抓工廠，或把別家的工廠算進來？
strategy: cross_section      # §5.1 橫斷面
status: passing
stocks: ["2330", "1101", "2317", "3324", "6488", "2412"]
window: {since: 2026-12-25}
pop_tables: [raw_factory_registry, listed_company_factory]
crawl:
  - seed: factory_registry_snapshot_list
    filters: {}
    order_by: ["available_date"]
    since: 2026-12-25
    budget: 1                # 每列 = 一份快照（全市場）；上游每天最多下載一次
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T = 最新一份快照的 `available_date` 收盤後。工廠數與主要產品分類只用來描述公司在台灣的生產據點，不能推論產能或產值。工廠數 0 的公司（例：電信、IC 設計、金融）標示「台灣沒有登記工廠」，和「沒有資料」分開。

**品質目的**：第一次驗 `listed_company_factory`：
1. 完整性：沒有工廠的公司也要在 `companies[]`，工廠數和攤平後的列數一致。
2. 準確性：工廠數和官方名錄相同。
3. 有效性：登記編號唯一、日期合理、統編不是 `00000000`（TDR 都填這個值，會誤配到同樣填 `00000000` 的工廠）。

golden：2026-12-25 用 `curl` 另外下載官方 ZIP（內含 `11511.csv`），不經 adapter、直接以統編計數。只適用於 `source_sha256` 開頭是 `36a63bae2405` 的版本。

## 決策 SQL
```sql
WITH latest AS (
  SELECT available_date, factory_registry FROM pop.raw_factory_registry
  WHERE factory_registry IS NOT NULL ORDER BY available_date DESC LIMIT 1),
expected AS (SELECT unnest(ARRAY['2330', '1101', '2317', '3324', '6488', '2412']) AS stk_code),
company AS (
  SELECT l.available_date, c->>'stock_id' AS stk_code, (c->>'factory_count')::INT AS factory_count
  FROM latest l CROSS JOIN LATERAL jsonb_array_elements(l.factory_registry->'companies') AS c)
SELECT e.stk_code, c.available_date, c.factory_count,
       (SELECT string_agg(DISTINCT p->>'name', '、')
        FROM pop.listed_company_factory f CROSS JOIN LATERAL jsonb_array_elements(f.products) AS p
        WHERE f.stk_code = e.stk_code AND f.available_date = c.available_date) AS products,
       CASE WHEN c.stk_code IS NULL OR c.factory_count IS NULL THEN '資料不足'
            WHEN c.factory_count = 0 THEN '台灣沒有登記工廠'
            ELSE '有登記工廠' END AS decision
FROM expected e LEFT JOIN company c USING (stk_code)
ORDER BY e.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每份快照都有回應，每家公司的工廠數 = 攤平後的列數
```sql
SELECT s.available_date, c->>'stock_id' AS stk_code, c->>'factory_count' AS factory_count, count(f.factory_id) AS flattened
FROM pop.factory_registry_snapshot_list s
LEFT JOIN pop.raw_factory_registry r USING (available_date)
LEFT JOIN LATERAL jsonb_array_elements(r.factory_registry->'companies') AS c ON TRUE
LEFT JOIN pop.listed_company_factory f ON f.available_date = s.available_date AND f.stk_code = c->>'stock_id'
GROUP BY s.available_date, c->>'stock_id', c->>'factory_count'
HAVING c->>'stock_id' IS NULL OR coalesce((c->>'factory_count')::INT, 0) <> count(f.factory_id)
```

### C2 accuracy — 工廠數 = 官方名錄（只比對 golden 的版本）
```sql
WITH g(stk_code, n) AS (VALUES ('2330', 41), ('1101', 20), ('2317', 15), ('3324', 6), ('6488', 5), ('2412', 0)),
v AS (SELECT available_date FROM pop.raw_factory_registry WHERE factory_registry->>'source_sha256' LIKE '36a63bae2405%')
SELECT v.available_date, g.stk_code, g.n AS official, count(f.factory_id) AS pop
FROM v CROSS JOIN g
LEFT JOIN pop.listed_company_factory f ON f.available_date = v.available_date AND f.stk_code = g.stk_code
GROUP BY v.available_date, g.stk_code, g.n
HAVING count(f.factory_id) <> g.n
```
可比對列數（預期 6；0 表示 pop 沒有這個版本，要用官方 ZIP 重算 golden，不算 PASS）：
```sql
SELECT 6 * count(*) FROM pop.raw_factory_registry WHERE factory_registry->>'source_sha256' LIKE '36a63bae2405%'
```

### C3 uniqueness — 同一份快照、同一家公司、同一登記編號只有一列
```sql
SELECT available_date, stk_code, factory_id, count(*) AS n
FROM pop.listed_company_factory GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 validity — 必要欄位有值，統編格式正確，登記狀態不是空的
```sql
SELECT available_date, stk_code, factory_id, tax_id, status
FROM pop.listed_company_factory
WHERE coalesce(factory_id, '') = '' OR coalesce(factory_name, '') = '' OR coalesce(address, '') = ''
   OR coalesce(status, '') = '' OR tax_id !~ '^\d{8}$' OR tax_id = '00000000' OR jsonb_array_length(industries) = 0
```

### C5 reasonableness — 有工廠的公司數在合理範圍（上市櫃的 40%–80%；2026-12-25 為 59%）
```sql
SELECT available_date, count(*) FILTER (WHERE (c->>'factory_count')::INT > 0) AS with_factory, count(*) AS companies
FROM pop.raw_factory_registry CROSS JOIN LATERAL jsonb_array_elements(factory_registry->'companies') AS c
GROUP BY available_date
HAVING count(*) FILTER (WHERE (c->>'factory_count')::INT > 0) NOT BETWEEN count(*) * 0.4 AND count(*) * 0.8
```

## 已知限制
- 不含海外工廠；子公司、分公司以自己的統編登記，不算在母公司。
- 沒有產能、產值或稼動率；主要產品是分類名稱，不是實際品項。
- 工廠登記不等於實際生產量，同一廠區可能有多張登記。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-25 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（pg_ivm，port 55432）＋分支 API（port 5003）；C1–C5 全部 0 違規，C2 可比對 6；另以官方 CSV 逐欄核對 12 家與全市場 2,873 間，0 差異 |
| 2026-12-29 | 5／5 PASS | [run](../runs/2026-12-29_Q124_r150.md) | 第 150 輪第一次正式執行 |
