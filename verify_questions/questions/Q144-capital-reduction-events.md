---
id: Q144
title: 2020 年以來，哪些上市櫃公司的登記實收資本額一次減少一成以上？依公司登記，最早哪一天能用？
strategy: event              # §5.1 事件
status: passing
stocks: ["全部上市櫃"]
window: {since: 2020-01-01, until: 2026-12-27}
pop_tables: [openfun_company_list, openfun_company_version, openfun_company]
crawl:
  - seed: openfun_company_list
    filters: {}
    order_by: ["stk_code"]
    budget: 2100
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T = 這個版本的 `available_date`。登記減少一成以上，通常是減資（彌補虧損或退還股款）。
登記是流程的最後一步：股東會與董事會的公告更早。要搶事件時間請用重大訊息；公司登記適合用來**確認已經完成**，以及補齊當時的股本。

**品質目的**：確認歷史版本能重建「前一版 → 這一版」的變化，而且沒有把來源換寫法、欄位消失誤認成事件。

## 決策 SQL
```sql
WITH v AS (
  SELECT *, lag(paid_in_capital) OVER (PARTITION BY stk_code ORDER BY version_no) AS previous_capital
  FROM pop.openfun_company_version
)
SELECT stk_code, company_name, available_date, approval_date, previous_capital, paid_in_capital,
       round(100.0 * (paid_in_capital - previous_capital) / previous_capital, 1) AS change_pct
FROM v
WHERE available_date >= DATE '2020-01-01' AND paid_in_capital <= 0.9 * previous_capital
ORDER BY available_date, stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 事件所在的公司都有完整的變更紀錄
```sql
WITH v AS (SELECT *, lag(paid_in_capital) OVER (PARTITION BY stk_code ORDER BY version_no) AS previous_capital FROM pop.openfun_company_version)
SELECT v.stk_code, o.chain_breaks FROM v JOIN pop.openfun_company o USING (stk_code)
WHERE v.available_date >= DATE '2020-01-01' AND v.paid_in_capital <= 0.9 * v.previous_capital AND o.chain_breaks <> 0
```

### C2 validity — 每個事件都伴隨新的核准日期，不是來源自己改的數字
```sql
WITH v AS (SELECT *, lag(paid_in_capital) OVER (PARTITION BY stk_code ORDER BY version_no) AS previous_capital FROM pop.openfun_company_version)
SELECT stk_code, version_no, available_date FROM v
WHERE available_date >= DATE '2020-01-01' AND paid_in_capital <= 0.9 * previous_capital AND NOT approval_advanced
```

### C3 consistency — `changed_fields` 和數值的變化一致
```sql
WITH v AS (SELECT *, lag(paid_in_capital) OVER (PARTITION BY stk_code ORDER BY version_no) AS previous_capital FROM pop.openfun_company_version)
SELECT stk_code, version_no FROM v
WHERE previous_capital IS NOT NULL AND (paid_in_capital <> previous_capital) <> (changed_fields ? 'paid_in_capital')
```

### C4 validity — 實收資本額大於 0，而且不超過資本總額（無面額股的公司沒有資本總額，是空值）
```sql
SELECT stk_code, version_no, paid_in_capital, authorized_capital FROM pop.openfun_company_version
WHERE paid_in_capital <= 0 OR paid_in_capital > authorized_capital
```

## 已知限制
- 已下市的公司不在母體內，減資後下市的公司會漏掉。
- 減資和現金增資在兩次讀取之間都核准時，只看得到淨變化。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | 試跑 | — | C1–C4 皆 0 筆違規，262 個事件（拋棄式資料庫） |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q144_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-31 | 3／4 PASS，C4 FAIL | [run](../runs/2026-12-31_Q144_r161.md) | 第 161 輪：C4 拿掉 6969、7812 的例外後抓到 33 列 → [I080](../issues/I080-authorized-capital-kept-after-it-was-withdrawn.md) |
| 2026-12-31 | 4／4 PASS | [run](../runs/2026-12-31_Q144_r162.md) | 第 162 輪：I080 部署後通過 |
