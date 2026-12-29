---
id: Q143
title: 用歐噴的公司登記歷史回測時，T 日看得到的公司名稱、實收資本額是哪個版本？現在的版本和交易所公布的一致嗎？
strategy: event              # §5.1 事件（資料品質）
status: passing
stocks: ["全部上市櫃"]
window: {since: 2013-02-01, until: 2026-12-27}
pop_tables: [openfun_company_list, openfun_company, openfun_company_version, openfun_company_board_seat, company_basic_info_list]
crawl:
  - seed: openfun_company_list
    filters: {}
    order_by: ["stk_code"]
    budget: 2100             # 每家公司打歐噴一次，約 1.2 秒；全部約 40 分鐘
issues: [I062]
last_run: 2026-12-29
---

## 決策情境
決策時點 T = 任一交易日。要用「當時的公司名稱、實收資本額、董監事結構」時，取 `available_date <= T` 的最大 `version_no`。
`approval_date`（主管機關核准日）早於外界看得到的日期，不能當成可得日。

**品質目的**：歐噴是第二手資料。現在的版本對交易所名單（`company_basic_info_list`）；歷史版本對經濟部每月的「公司變更登記清冊」，
後者不在資料庫裡，結果寫在 `db/poc/README.md` 的 `openfun_company_version`。

## 決策 SQL
```sql
SELECT DISTINCT ON (stk_code) stk_code, available_date, approval_date, company_name, paid_in_capital, changed_fields,
       available_date - approval_date AS days_after_approval
FROM pop.openfun_company_version
WHERE available_date <= DATE '2020-06-30'
ORDER BY stk_code, version_no DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每家上市櫃公司都有載入；台灣沒有登記的只能是外國公司或存託憑證
```sql
SELECT l.stk_code, b.short_name, o.is_loaded, o.found
FROM pop.openfun_company_list l
LEFT JOIN pop.openfun_company o USING (stk_code)
LEFT JOIN pop.company_basic_info_list b USING (stk_code)
WHERE o.is_loaded IS NOT TRUE
   OR (NOT o.found AND COALESCE(b.short_name, '') !~* '(KY|DR)')
```

### C2 completeness — 摘要的版本數 = 攤平後的列數，版本序號連續，變更紀錄前後接得上
```sql
SELECT o.stk_code, o.version_count, count(v.stk_code) AS flattened, max(v.version_no) AS last_no, o.chain_breaks
FROM pop.openfun_company o
LEFT JOIN pop.openfun_company_version v USING (stk_code)
WHERE o.is_loaded
GROUP BY o.stk_code, o.version_count, o.chain_breaks
HAVING o.version_count <> count(v.stk_code) OR o.version_count <> COALESCE(max(v.version_no), 0) OR o.chain_breaks <> 0
```

### C3 point-in-time — 沒有任何版本在核准之前就看得到；可得日不會倒退
```sql
SELECT stk_code, version_no, available_date, approval_date FROM (
  SELECT stk_code, version_no, available_date, approval_date,
         lag(available_date) OVER (PARTITION BY stk_code ORDER BY version_no) AS previous_date
  FROM pop.openfun_company_version
) AS v
WHERE approval_date > available_date OR available_date < previous_date
```

### C4 cross-source — 現在的登記名稱和交易所名單一致的比例至少 98%（交易所會縮寫「(股)公司」，兩邊異體字不同）
```sql
WITH pair AS (
  SELECT b.stk_code, translate(b.full_name, '臺（） ', '台()') AS exchange_name, translate(v.company_name, '臺（） ', '台()') AS registry_name
  FROM pop.company_basic_info_list b
  JOIN (SELECT DISTINCT ON (stk_code) stk_code, company_name FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) v USING (stk_code)
)
SELECT count(*) AS compared, count(*) FILTER (WHERE exchange_name = registry_name) AS same
FROM pair
HAVING count(*) FILTER (WHERE replace(exchange_name, '(股)公司', '股份有限公司') = registry_name) < 0.98 * count(*)
```
可比對列數：
```sql
SELECT count(*) FROM pop.company_basic_info_list b
WHERE EXISTS (SELECT 1 FROM pop.openfun_company_version v WHERE v.stk_code = b.stk_code)
```

### C5 completeness — 董監事席次只掛在存在的版本上，本國公司的第一個版本都有名單（外國公司的台灣分公司沒有資本額與董監事）
```sql
SELECT s.stk_code, s.version_no FROM pop.openfun_company_board_seat s
LEFT JOIN pop.openfun_company_version v USING (stk_code, version_no) WHERE v.stk_code IS NULL
UNION ALL
SELECT v.stk_code, v.version_no FROM pop.openfun_company_version v
WHERE v.is_first AND v.authorized_capital IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pop.openfun_company_board_seat s WHERE s.stk_code = v.stk_code AND s.version_no = v.version_no)
```

## 已知限制
- 母體是現在的上市櫃公司，已下市的公司不在內（存活者偏誤）。
- 11 檔的第 1 版沒有 `available_date`（上游沒有核准日期），`available_date <= T` 不會選到它；清單見 `db/poc/README.md`。
- 歐噴定期讀取登記資料；兩次讀取之間核准兩次，只會看到後一次。
- 實收資本額和交易所名單的差異是登記時間差（可轉債、庫藏股、員工認股先反映在交易所），不列為斷言。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | 試跑 | — | C1–C5 皆 0 筆違規。1,995 檔、51,549 個版本；C4 可比對 1,895 檔。`company_basic_info_list` 用交易所名單的暫存表代替（拋棄式資料庫） |
| 2026-12-29 | C1 違規 1（唯讀掃描，未補爬） | [run](../runs/2026-12-29_Q143_r149.md) | C2–C5 PASS；2314 已下市仍在母體 → [I062](../issues/I062-listed-population-keeps-delisted-company.md) |
| 2026-12-29 | 5／5 PASS | [run](../runs/2026-12-29_Q143_r152.md) | 第 152 輪：PR #120 部署、刪除 2314 一列後回歸，[I062](../issues/I062-listed-population-keeps-delisted-company.md) 關閉。 |
