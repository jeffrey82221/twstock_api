---
id: Q109
title: 2017、2020、2023 年 5 月 5 日的上市大盤本益比，哪一天低於 14 倍？這三天的大盤估值母體是不是當天的全部上市股票（家數對證交所 BWIBBU_d）、含之後才下市的公司（家數對 BWIBBU_d 減現行清單）、缺收盤價而排除的家數對得上、家數加總自洽、資料日不晚於估值日嗎？
strategy: market             # §5.1 大盤（時點正確性：存活者偏差）
status: passing
stocks: []
window: {since: 2017-05-05, until: 2023-05-05}
pop_tables: [market_valuation_summary]
crawl:
  - seed: market_valuation_date_list
    filters: {valuation_date: ["2017-05-05", "2020-05-05", "2023-05-05"]}
    budget: 3                # 每列打 TWSE 兩次（BWIBBU_d＋MI_QFIIS 股數），共 6 次
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 各估值日收盤後。大盤本益比 < 14 倍 → 「歷史低檔」，分批加碼；> 18 倍 → 「偏貴」；其餘不動作。回測要用的是當天的母體：只用今天還上市的股票重算，會把之後下市的（多半是虧損、低本益比的公司）排掉，歷史本益比偏高、低檔訊號變少（存活者偏差）。

**品質目的**：時點正確性是出題分數最高的維度（DATA_QUALITY_DIMENSIONS §4.3）；§4.3 建議補「歷史橫斷面含已下市公司」的斷言。[I033](../issues/I033-market-valuation-uses-current-shares.md) 修好後 [Q006](Q006-market-per-percentile.md) C6 只看股數來源（`excluded_no_shares`、`shares_from_current_basic`），沒有直接驗母體家數，也沒有對過外部來源。這題用證交所網站的 BWIBBU_d（個股日本益比、殖利率及股價淨值比，管線的上游）在三個日期的原始檔重算：
1. 全部列數 = `total_rows`（完整性：母體不是今天的清單）。
2. 當天有、今天的 OpenAPI `BWIBBU_ALL` 沒有的代號數 = `not_in_current_list`（時點正確性：之後下市的公司還在母體裡）。
3. 收盤價是「--」的列數 = `excluded_no_price`（準確性）。

golden（2026-12-20 下載）：

| 估值日 | BWIBBU_d 列數 | 不在 BWIBBU_ALL（2026-12-20，1,091 檔） | 扣掉 6141 | 收盤「--」 |
| --- | ---: | ---: | ---: | ---: |
| 2017-05-05 | 896 | 55 | 54 | 7（2348、2540、2712、2722、2910、5906、9926） |
| 2020-05-05 | 942 | 36 | 35 | 6（1213、1418、1470、2434、5538、6225） |
| 2023-05-05 | 974 | 12 | 11 | 4（1235、1521、1805、8488） |

邊界案例：6141 柏承三天都在 BWIBBU_d，2026-12-20 的 `BWIBBU_ALL` 沒有，但管線的現行清單（`company_basic_info_list`，market 上市）有，所以不算「之後下市」；golden 扣掉它。出題時直接呼叫 `/api/market-valuation-summary` 三天：`total_rows` 896／942／974、`not_in_current_list` 54／35／11、`excluded_no_price` 7／6／4，都對得上。

## 決策 SQL
```sql
SELECT valuation_date, data_date, round(market_per, 2) AS market_per, total_rows, not_in_current_list,
       CASE WHEN market_per IS NULL THEN '資料不足'
            WHEN market_per < 14 THEN '歷史低檔'
            WHEN market_per > 18 THEN '偏貴'
            ELSE '不動作' END AS signal
FROM pop.market_valuation_summary
WHERE valuation_date IN (DATE '2017-05-05', DATE '2020-05-05', DATE '2023-05-05')
ORDER BY valuation_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 三個估值日，當天有交易、不在現行上市清單（之後下市）的家數 = BWIBBU_d 減 BWIBBU_ALL（扣 6141）
存活者偏差的直接量測：數字變少代表母體被換成今天的清單（I033 之前的狀態）。
```sql
WITH g(valuation_date, n) AS (VALUES (DATE '2017-05-05', 54), (DATE '2020-05-05', 35), (DATE '2023-05-05', 11))
SELECT g.valuation_date, m.not_in_current_list, g.n
FROM g JOIN pop.market_valuation_summary m USING (valuation_date)
WHERE m.not_in_current_list IS DISTINCT FROM g.n
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.market_valuation_summary
WHERE valuation_date IN (DATE '2017-05-05', DATE '2020-05-05', DATE '2023-05-05') AND total_rows > 0
```

### C2 completeness — 三個估值日的母體列數 = BWIBBU_d 當天的全部列數
```sql
WITH g(valuation_date, n) AS (VALUES (DATE '2017-05-05', 896), (DATE '2020-05-05', 942), (DATE '2023-05-05', 974))
SELECT g.valuation_date, m.total_rows, g.n
FROM g JOIN pop.market_valuation_summary m USING (valuation_date)
WHERE m.total_rows IS DISTINCT FROM g.n
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.market_valuation_summary
WHERE valuation_date IN (DATE '2017-05-05', DATE '2020-05-05', DATE '2023-05-05') AND total_rows > 0
```

### C3 accuracy — 三個估值日因缺收盤價而排除的家數 = BWIBBU_d 收盤「--」的列數
```sql
WITH g(valuation_date, n) AS (VALUES (DATE '2017-05-05', 7), (DATE '2020-05-05', 6), (DATE '2023-05-05', 4))
SELECT g.valuation_date, m.excluded_no_price, g.n
FROM g JOIN pop.market_valuation_summary m USING (valuation_date)
WHERE m.excluded_no_price IS DISTINCT FROM g.n
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.market_valuation_summary
WHERE valuation_date IN (DATE '2017-05-05', DATE '2020-05-05', DATE '2023-05-05') AND total_rows > 0
```

### C4 consistency — 全表：成分股數 + 排除數 = 母體列數，排除數 = 缺價 + 缺股數
```sql
SELECT valuation_date, total_rows, constituent_count, excluded_count, excluded_no_price, excluded_no_shares
FROM pop.market_valuation_summary
WHERE total_rows > 0
  AND (constituent_count + excluded_count <> total_rows
       OR excluded_count <> excluded_no_price + excluded_no_shares)
```

### C5 point-in-time — 全表：資料日不晚於估值日（不拿之後的交易日回填）
```sql
SELECT valuation_date, data_date FROM pop.market_valuation_summary
WHERE data_date > valuation_date
```

## 已知限制
- C1 的「現行清單」兩邊定義不同：golden 用 2026-12-20 的 OpenAPI `BWIBBU_ALL`，管線用 `company_basic_info_list`；出題時差 1 檔（6141），已扣掉。之後有公司下市或恢復交易，C1 的期待值要重算（`BWIBBU_ALL` 換天就會變）。
- 只驗家數，不驗下市公司本身的估值；大盤本益比沒有獨立來源（Q006 已知限制），準確性只到「排除家數」。
- 範圍只有上市（TWSE BWIBBU_d），不含上櫃。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 116 輪）：SQL 都可執行、沒有 WARN §5.2；`market_valuation_summary` 重建後 0 列：C1、C2、C3 可比對 0（INCONCLUSIVE）、C4、C5 全表 0 列 0 違規；dry-run market_valuation_date_list 3；golden BWIBBU_d 三天＋BWIBBU_ALL，2026-12-20 下載；出題時直接呼叫 API 三天的家數都對得上（見品質目的） |
| 2026-12-20 | PASS（5／5） | [r121](../runs/2026-12-20_Q109_r121.md) | 第一次執行（第 121 輪）：三個估值日已由 Q006 補爬，補爬 0；之後下市 54／35／11、母體 896／942／974、缺價 7／6／4 都對得上；2023-05-05 PER 12.36 歷史低檔 |
