---
id: Q101
title: 浪凡、波力-KY、精技、皇昌 2026 年 11 月除權息，除息殖利率（息值 ÷ 除息前收盤）有超過 4% 嗎？FinMind 股利表已經有這些一個月內的事件嗎？現金股利對得上 TWT49U、用股利表的現金與股票股利算出的除息參考價等於 TWT49U 嗎？精技 11-06 的現金增資除權沒有被當成股利事件嗎？公告日早於除權息日嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["6165", "8467", "2414", "2543"]
window: {since: 2026-11-01, until: 2026-11-30}
pop_tables: [dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_finmind_list
    filters: {stk_code: ["6165", "8467", "2414", "2543"]}
    budget: 4                # FinMind 股利歷史（raw_dividend_history）；四檔都還沒爬
  - seed: dividend_event_list
    filters: {stk_code: ["6165", "8467", "2414", "2543"]}
    order_by: ["reference_date"]
    since: 2026-10-01
    budget: 4                # FinMind；四檔 11 月各一個事件
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-05。近一個月（11 月）除權息的股票，除息殖利率 = 現金股利 ÷ 除息前收盤 ≥ 4% → 「高息事件」，列入明年除息前的觀察名單；否則不動作。除息前收盤取 TWT49U（決策只用股利表的現金股利）。

**品質目的**：股利表（FinMind `dividend_event_list`）的準確性驗過 Q014、Q090（TWT49U，2026 年 8 月以前）、Q031／Q091（上櫃），及時性 Q068 只看 2330、2412、2886。這題補兩件事：
1. **一個月內**的事件 FinMind 有沒有收（11-02 ～ 11-30，最晚的離今天 5 天）。
2. **除權（股票股利）**：股利表目前全表 0 列有股票股利，`stock_dividend` 的單位（每股元，面額 10 元 → 配股率 = 股票股利 ÷ 10）沒有驗過。TWT49U 參考價公式：⌊(前收 − 現金股利) ÷ (1 + 股票股利 ÷ 10) × 100⌋ ÷ 100（捨去，Q099 已確認捨去）；用股利表的兩個欄位重算，等於 TWT49U 才代表單位與金額都對。

邊界案例：
- 2414 精技 11-06 **除權**（`權`），權值 0.253115：前收 48.30、參考價 48.04。**第 107 輪更正**：這是**現金增資除權**，不是股票股利（FinMind `TaiwanStockDividend` 2026-11-14 那筆：`StockEarningsDistribution` 0、`CashEarningsDistribution` 0、`TotalNumberOfCashCapitalIncrease` 20,000,000 股、認購價 46 元，公告 10-30）。依 [I024](../issues/I024-dividend-rights-issue-as-event.md) 的規則，金額全 0 的增資除權不是股利事件，不進 `dividend`；改由 C5 守住這條規則，股票股利的單位仍待真的配股事件驗證（已知限制）。
- 6165 浪凡 11-02 除息 5.0：前收 47.90、參考價 42.90（殖利率 10.4%）。
- 8467 波力-KY 11-04 除息 2.0（KY 股，FinMind 代號相同）。
- 2543 皇昌 11-30 除息 0.5：離今天 5 天，FinMind 若還沒收這個事件，C3 會報（及時性的邊界）。

## 決策 SQL
```sql
WITH g(stk_code, ex_date, pre_close) AS (VALUES
  ('6165', DATE '2026-11-02', 47.90), ('8467', DATE '2026-11-04', 92.90), ('2543', DATE '2026-11-30', 24.95))
SELECT g.stk_code, g.ex_date, d.cash_dividend, round(100 * d.cash_dividend / g.pre_close, 2) AS ex_yield_pct,
       CASE WHEN d.stk_code IS NULL THEN '資料不足'
            WHEN coalesce(d.cash_dividend, 0) / g.pre_close >= 0.04 THEN '高息事件（列入觀察）'
            ELSE '不動作' END AS signal
FROM g LEFT JOIN (SELECT DISTINCT stk_code, cash_dividend, stock_dividend, cash_ex_dividend_date, stock_ex_dividend_date, announcement_date
                  FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND (d.cash_ex_dividend_date = g.ex_date OR d.stock_ex_dividend_date = g.ex_date)
 AND d.announcement_date <= DATE '2026-12-05'
ORDER BY g.ex_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 三個除息事件的現金股利 = TWT49U 息值（誤差 0.000001）（2414 的現金增資除權不是股利事件，join 不到，見 C5）
```sql
-- golden：https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20261101&endDate=20261204&response=json（2026-12-05 下載）
WITH g(stk_code, ex_date, cash) AS (VALUES
  ('6165', DATE '2026-11-02', 5.000000), ('8467', DATE '2026-11-04', 2.000000),
  ('2414', DATE '2026-11-06', 0.000000), ('2543', DATE '2026-11-30', 0.500000))
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash
FROM g JOIN (SELECT DISTINCT stk_code, cash_dividend, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND (d.cash_ex_dividend_date = g.ex_date OR d.stock_ex_dividend_date = g.ex_date)
WHERE abs(coalesce(d.cash_dividend, 0) - g.cash) >= 0.000001
```

可比對列數：
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('6165', DATE '2026-11-02'), ('8467', DATE '2026-11-04'), ('2414', DATE '2026-11-06'), ('2543', DATE '2026-11-30'))
SELECT count(*) FROM g JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND (d.cash_ex_dividend_date = g.ex_date OR d.stock_ex_dividend_date = g.ex_date)
```

### C2 cross-source — ⌊(TWT49U 前收 − 股利表現金股利) ÷ (1 + 股利表股票股利 ÷ 10) × 100⌋ ÷ 100 = TWT49U 除權息參考價（股利表對得上的 3 個除息事件；2414 是現金增資，第 107 輪起由 C5 守）
```sql
WITH g(stk_code, ex_date, pre_close, ref_price) AS (VALUES
  ('6165', DATE '2026-11-02', 47.90, 42.90), ('8467', DATE '2026-11-04', 92.90, 90.90),
  ('2414', DATE '2026-11-06', 48.30, 48.04), ('2543', DATE '2026-11-30', 24.95, 24.45)
), d AS (
  SELECT DISTINCT stk_code, cash_dividend, stock_dividend, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, d.stock_dividend,
       floor(round((g.pre_close - coalesce(d.cash_dividend, 0)::numeric) / (1 + coalesce(d.stock_dividend, 0)::numeric / 10), 6) * 100) / 100 AS computed_ref,
       g.ref_price
FROM g JOIN d ON d.stk_code = g.stk_code AND (d.cash_ex_dividend_date = g.ex_date OR d.stock_ex_dividend_date = g.ex_date)
WHERE floor(round((g.pre_close - coalesce(d.cash_dividend, 0)::numeric) / (1 + coalesce(d.stock_dividend, 0)::numeric / 10), 6) * 100) / 100
      <> g.ref_price
```

可比對列數（股利表對得上的事件，必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('6165', DATE '2026-11-02'), ('8467', DATE '2026-11-04'), ('2414', DATE '2026-11-06'), ('2543', DATE '2026-11-30'))
SELECT count(*) FROM g JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date, stock_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND (d.cash_ex_dividend_date = g.ex_date OR d.stock_ex_dividend_date = g.ex_date)
```

### C3 completeness — 三個除息事件都在股利表（`cash_ex_dividend_date`，最晚的 2543 11-30 離決策時點 5 天）
第 107 輪更正：原本含 2414 的「除權」，但那是現金增資除權（見邊界案例），不是股利事件，移到 C5。
```sql
WITH g(stk_code, ex_date, kind) AS (VALUES
  ('6165', DATE '2026-11-02', '息'), ('8467', DATE '2026-11-04', '息'), ('2543', DATE '2026-11-30', '息'))
SELECT g.*
FROM g
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = g.stk_code
                  AND ((g.kind = '息' AND d.cash_ex_dividend_date = g.ex_date AND d.cash_dividend > 0)
                    OR (g.kind = '權' AND d.stock_ex_dividend_date = g.ex_date AND d.stock_dividend > 0)))
```

### C4 point-in-time — 公告日不晚於除權息日（全表；除權看股票除權日）
```sql
SELECT stk_code, announcement_date, cash_ex_dividend_date, stock_ex_dividend_date
FROM pop.dividend
WHERE announcement_date IS NOT NULL
  AND (announcement_date > cash_ex_dividend_date OR announcement_date > stock_ex_dividend_date)
```

### C5 validity — 2414 精技 2026-11-06 的現金增資除權（股利金額全 0）不在股利表，也不在事件母體（I024 的防線）
FinMind 的 `TaiwanStockDividend` 把現金增資也列成一筆（2026-11-14，現增 20,000,000 股、認購價 46 元，現金與股票股利都是 0）。I024 起 SQL 與 adapter 都排除金額全 0 的事件；這筆若進了 `dividend`，殖利率、配息次數會多算一次。
```sql
SELECT 'dividend' AS t, stk_code, coalesce(cash_ex_dividend_date, stock_ex_dividend_date) AS ex_date FROM pop.dividend
WHERE stk_code = '2414' AND (cash_ex_dividend_date = DATE '2026-11-06' OR stock_ex_dividend_date = DATE '2026-11-06')
UNION ALL
SELECT 'hidden.dividend_event_list', stk_code, reference_date FROM hidden.dividend_event_list
WHERE stk_code = '2414' AND reference_date = DATE '2026-11-06'
```
可比對列數（2414 的股利歷史已爬、found，預期 1）：
```sql
SELECT count(*) FROM pop.raw_dividend_history WHERE stk_code = '2414' AND dividend_history->>'found' = 'true'
```

## 已知限制
- golden 只有 3 個除息事件；**股票股利的單位（每股元 ÷ 面額 10）仍沒有驗過**：出題時把 2414 的現金增資除權誤當成配股（第 107 輪更正），股利表全表仍 0 列有股票股利。要驗時另找 TWT49U 上 `權` 而且 FinMind `StockEarningsDistribution` > 0 的事件。參考價公式沒有涵蓋「同時除權又除息」與現金增資認購（TWT49U 另有欄位）。
- 除息前收盤取 TWT49U，不讀日 K（避免為了這題打 TWSE STOCK_DAY）；日 K 的除權息前收盤由 Q092、Q099、Q100 驗。
- FinMind 的除權息事件在除權息日後多久才收，只能看「今天有沒有」，看不到收錄時間（raw 是一次撈整包歷史）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 104 輪）：SQL 都可執行、沒有 WARN；四檔股利還沒爬：C1、C2 可比對 0（INCONCLUSIVE；C2 第一版沒有可比對列數，0 列 join 會空 PASS，已補）、C3 FAIL 4、C4 全表 19 列 0 違規；dry-run `company_finmind_list` 4（`dividend_event_list` 要等上游 seed 補完才算得出）；股利表全表目前 0 列有股票股利；golden TWT49U 2026-11～12-04 2026-12-05 下載 |
| 2026-12-20 | PASS 5／5（第一次執行 C3 FAIL 1 → 卡片更正） | [run](../runs/2026-12-20_Q101_r107.md) | 第 107 輪（重建後第一輪）第一次執行：補爬 4＋4＋3；C3 FAIL 的 2414 11-06「權」查 FinMind 原始回應是現金增資（現金、股票股利 0），依 I024 不是股利事件 → L7，C3 改成三個除息事件、新增 C5（validity：增資除權不在股利表）；6165 殖利率 10.44% 列入觀察 |
