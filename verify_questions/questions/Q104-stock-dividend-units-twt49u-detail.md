---
id: Q104
title: 華固、元大金、永豐金、華南金、皇普 2026 年除權的配股率（每千股配股）有沒有 5% 以上？股利表的股票股利（每股元）= 證交所除權息明細（TWT49UDetail）的「每千股無償配股 ÷ 100」嗎？用股利表算出的除權參考價 = TWT49U 嗎？五個除權事件都在、公告早於除權日、全表有股票股利就有除權日嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["2548", "2885", "2890", "2880", "2528"]
window: {since: 2026-06-01, until: 2026-08-31}
pop_tables: [dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_finmind_list
    filters: {stk_code: ["2548", "2885", "2890", "2880", "2528"]}
    budget: 5                # FinMind 股利歷史（raw_dividend_history）
  - seed: dividend_event_list
    filters: {stk_code: ["2548", "2885", "2890", "2880", "2528"]}
    order_by: ["reference_date"]
    since: 2026-06-01
    budget: 8                # FinMind；2548、2885 的現金與股票股利不同天（可能各一個事件），其餘一個
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-05。2026 年除權（配股）的股票，配股率 = 股票股利 ÷ 面額 10 元 ≥ 5%（每千股 ≥ 50 股）→ 「高配股」，列入明年除權前的觀察名單（配股會稀釋 EPS，要看填權）；否則不動作。

**品質目的**：[Q101](Q101-recent-ex-events-stock-dividend-reference.md) 第 107 輪發現出題時把現金增資誤認成配股，**股利表的 `stock_dividend`（每股元）從來沒有驗過**（全表 0 列有股票股利）。單位錯一個數量級（每股元 vs 每千股股數 vs 配股率 %）時，參考價、還原報酬、配股率都會錯，而且數字看起來仍然合理。
- golden 用證交所**除權息明細**（`rwd/zh/exRight/TWT49UDetail?STK_NO=<代號>&T1=<日期>`）的「每千股無償配股」：交易所的另一個介面，管線的股利走 FinMind `TaiwanStockDividend`（`app/service.py`：股票股利 = `StockEarningsDistribution + StockStatutorySurplus`），兩邊獨立。每千股 50 股 = 每股 0.5 元（面額 10 元）。
- 參考價公式同 Q101 C2：⌊(前收 − 同日現金股利) ÷ (1 + 股票股利 ÷ 10) × 100⌋ ÷ 100（捨去）。

邊界案例（TWT49U 2026-06-01 ～ 09-30、TWT49UDetail，2026-12-20 下載）：
- 2548 華固 07-22 只除權（每千股 50 股），現金 8.0 元在 06-02 另外除息：同一個股利年度、兩個日期。
- 2885 元大金 08-18 只除權（每千股 40 股），現金 1.8 元在 07-21 除息。
- 2890 永豐金 07-23、2880 華南金 08-13 **同日除權息**（現金 1.1／1.35 元，每千股 20／10 股）：參考價要同時扣現金、除以配股。
- 2528 皇普 07-28 每千股 150 股（15%），配股率最高。

## 決策 SQL
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('2548', DATE '2026-07-22'), ('2885', DATE '2026-08-18'), ('2890', DATE '2026-07-23'),
  ('2880', DATE '2026-08-13'), ('2528', DATE '2026-07-28'))
SELECT g.stk_code, g.ex_date, d.stock_dividend, round(10 * d.stock_dividend, 1) AS pct,
       CASE WHEN d.stk_code IS NULL THEN '資料不足'
            WHEN d.stock_dividend >= 0.5 THEN '高配股（列入觀察）' ELSE '不動作' END AS signal
FROM g LEFT JOIN (SELECT DISTINCT stk_code, stock_dividend, stock_ex_dividend_date FROM pop.dividend
                  WHERE announcement_date <= DATE '2026-12-05') d
  ON d.stk_code = g.stk_code AND d.stock_ex_dividend_date = g.ex_date
ORDER BY g.ex_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 五個除權事件的股票股利 = TWT49UDetail 每千股無償配股 ÷ 100（每股元）；同日除權息的兩檔現金股利 = TWT49UDetail 息值
golden：`https://www.twse.com.tw/rwd/zh/exRight/TWT49UDetail?STK_NO=<代號>&T1=<除權日>&response=json`（2026-12-20 下載）。「A. 按普通股股東持股比例每千股無償配股」2548 50 股、2885 40 股、2890 20 股、2880 10 股、2528 150 股；「(每股配發現金股利) 除息」2890 1.1、2880 1.35 元。
```sql
WITH g(stk_code, ex_date, per_thousand, cash_same_day) AS (VALUES
  ('2548', DATE '2026-07-22', 50, NULL::numeric), ('2885', DATE '2026-08-18', 40, NULL),
  ('2890', DATE '2026-07-23', 20, 1.1), ('2880', DATE '2026-08-13', 10, 1.35), ('2528', DATE '2026-07-28', 150, NULL))
SELECT g.stk_code, g.ex_date, d.stock_dividend, g.per_thousand / 100.0 AS golden_stock, d.cash_dividend, d.cash_ex_dividend_date, g.cash_same_day
FROM g JOIN (SELECT DISTINCT stk_code, stock_dividend, cash_dividend, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND d.stock_ex_dividend_date = g.ex_date
WHERE abs(d.stock_dividend - g.per_thousand / 100.0) > 0.000001
   OR (g.cash_same_day IS NOT NULL AND (d.cash_ex_dividend_date IS DISTINCT FROM g.ex_date OR abs(d.cash_dividend - g.cash_same_day) > 0.000001))
```
可比對列數（預期 5）：
```sql
SELECT count(*) FROM (VALUES ('2548', DATE '2026-07-22'), ('2885', DATE '2026-08-18'), ('2890', DATE '2026-07-23'),
                            ('2880', DATE '2026-08-13'), ('2528', DATE '2026-07-28')) g(stk_code, ex_date)
JOIN (SELECT DISTINCT stk_code, stock_ex_dividend_date FROM pop.dividend) d ON d.stk_code = g.stk_code AND d.stock_ex_dividend_date = g.ex_date
```

### C2 cross-source — ⌊(TWT49U 前收 − 同日現金股利) ÷ (1 + 股利表股票股利 ÷ 10) × 100⌋ ÷ 100 = TWT49U 除權參考價（5 個事件，含 2 個同日除權息）
golden：`https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20260601&endDate=20260930&response=json`（2026-12-20 下載）的除權息前收盤與除權息參考價。現金股利只在現金除息日也是這一天時扣（2548、2885 的現金在別天除息）。
```sql
WITH g(stk_code, ex_date, pre_close, ref_price) AS (VALUES
  ('2548', DATE '2026-07-22', 102.00, 97.14), ('2885', DATE '2026-08-18', 68.30, 65.67),
  ('2890', DATE '2026-07-23', 40.40, 38.52), ('2880', DATE '2026-08-13', 43.20, 41.43), ('2528', DATE '2026-07-28', 22.00, 19.13)
), d AS (
  SELECT DISTINCT stk_code, cash_dividend, stock_dividend, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend
), c AS (
  SELECT g.*, d.stock_dividend,
         CASE WHEN d.cash_ex_dividend_date = g.ex_date THEN coalesce(d.cash_dividend, 0) ELSE 0 END AS cash_same_day
  FROM g JOIN d ON d.stk_code = g.stk_code AND d.stock_ex_dividend_date = g.ex_date
)
SELECT stk_code, ex_date, stock_dividend, cash_same_day,
       floor(round((pre_close - cash_same_day) / (1 + stock_dividend / 10), 6) * 100) / 100 AS computed_ref, ref_price
FROM c
WHERE floor(round((pre_close - cash_same_day) / (1 + stock_dividend / 10), 6) * 100) / 100 <> ref_price
```
可比對列數（預期 5；0 列 join 會空 PASS，Q101 第 104 輪的教訓）：
```sql
SELECT count(*) FROM (VALUES ('2548', DATE '2026-07-22'), ('2885', DATE '2026-08-18'), ('2890', DATE '2026-07-23'),
                            ('2880', DATE '2026-08-13'), ('2528', DATE '2026-07-28')) g(stk_code, ex_date)
JOIN (SELECT DISTINCT stk_code, stock_ex_dividend_date FROM pop.dividend WHERE stock_dividend IS NOT NULL) d
  ON d.stk_code = g.stk_code AND d.stock_ex_dividend_date = g.ex_date
```

### C3 completeness — 五個除權事件都在股利表：`stock_ex_dividend_date` = 除權日而且 `stock_dividend` > 0
從期待集合出發（README §7.2）。
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('2548', DATE '2026-07-22'), ('2885', DATE '2026-08-18'), ('2890', DATE '2026-07-23'),
  ('2880', DATE '2026-08-13'), ('2528', DATE '2026-07-28'))
SELECT g.* FROM g
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = g.stk_code
                  AND d.stock_ex_dividend_date = g.ex_date AND d.stock_dividend > 0)
```

### C4 point-in-time — 五個除權事件的公告日不晚於除權日，也不晚於決策時點 T
配股要在除權日前公告（除權交易日前 5 個營業日以上）；公告日晚於除權日代表 FinMind 收到的是更正後的版本或日期錯置。
```sql
SELECT stk_code, announcement_date, stock_ex_dividend_date
FROM pop.dividend
WHERE stk_code IN ('2548','2885','2890','2880','2528') AND stock_dividend > 0
  AND (announcement_date IS NULL OR announcement_date > stock_ex_dividend_date OR announcement_date > DATE '2026-12-05')
```

### C5 validity — 全表：有股票股利就有除權日、沒有就沒有；股票股利在 0 ～ 10 元（配股率 ≤ 100%）
`stock_ex_dividend_date` 和 `stock_dividend` 由 adapter 從同一筆 FinMind 紀錄的不同欄位取（`StockExDividendTradingDate`、`StockEarningsDistribution + StockStatutorySurplus`）。單位錯成「每千股股數」時會 > 10。
```sql
SELECT stk_code, dividend_year, stock_dividend, stock_ex_dividend_date
FROM pop.dividend
WHERE (coalesce(stock_dividend, 0) > 0) <> (stock_ex_dividend_date IS NOT NULL)
   OR stock_dividend < 0 OR stock_dividend > 10
```

## 已知限制
- 只有 5 個上市除權事件；上櫃（TPEx 除權息明細）沒有驗。
- 員工紅利轉增資（TWT49UDetail 欄 B）不在股東的配股率裡，五檔都是 0。
- 決策用「每股元 ÷ 10」當配股率，面額不是 10 元的公司（少數 KY 股）要另外換算；五檔都是 10 元面額。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 108 輪）：SQL 都可執行、沒有 WARN §5.2；五檔股利還沒爬：C1、C2 可比對 0（INCONCLUSIVE；C2 一開始寫「同 C1」沒有自己的可比對列數，試跑空 PASS，已補）、C3 FAIL 5、C4 0 違規、C5 全表 3 列 0 違規（全表目前沒有股票股利，執行時要再數）；dry-run 母體 5，FinMind 兩個 seed 要等母體補完；golden TWT49U／TWT49UDetail 2026-12-20 下載 |
| 2026-12-20 | 5／5 PASS | [r112](../runs/2026-12-20_Q104_r112.md) | 第一次執行（第 112 輪）：補爬 12 列；C1、C2 可比對 5；C5 全表 10 列；2548、2528 高配股列入觀察 |
