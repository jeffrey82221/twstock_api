---
id: Q078
title: 2025-06-05 買進新光金、京城銀、三商壽（之後併購下市）抱到最後交易日，報酬是正的嗎？日 K 停在最後交易日、最後一天的價量對得上證交所每日收盤行情、和估值表的收盤價一致嗎？
strategy: valuation          # §5.1 估值（Q075 價值股名單的持有報酬）
status: passing
stocks: ["2888", "2809", "2867"]
window: {since: 2025-06-01, until: 2026-08-31}
pop_tables: [ohlcv_daily, company_valuation]
crawl:                       # 下市股的母體來自 delisted_company_list（SETUP 根節點已補）；月取樣 seed 的上界是 delisting_date − 1
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2888"]}
    order_by: ["month_start_date"]
    since: 2025-06-01
    until: 2025-07-01
    budget: 2                # TWSE STOCK_DAY 單股單月
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2809"]}
    order_by: ["month_start_date"]
    since: 2025-06-01
    until: 2025-09-01
    budget: 4
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2867"]}
    order_by: ["month_start_date"]
    since: 2025-06-01
    until: 2026-08-01
    budget: 15
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2888", "2809", "2867"]}
    order_by: ["valuation_date"]
    since: 2025-06-05
    until: 2025-06-05
    budget: 3                # C3 用的 2025-06-05 估值（Q075 已補就是 0）
issues: []
last_run: 2026-12-05
---

## 決策情境
回測：Q075 在 2025-06-05 把三檔列入價值股名單（PBR < 1）。用 2025-06-05 收盤買進、抱到最後交易日收盤（之後換股或收現金，不再有市價），持有報酬 > 0 → 併購題材的價值股策略有效；≤ 0 → 無效。**日 K 如果在下市前就斷掉，回測會用錯的出場價；如果下市後還有列，回測會以為還能交易**。

邊界案例：
- 最後交易日（golden，見 Q075）：2888 2025-07-11、2809 2025-09-17、2867 2026-08-19。最後交易日到下市日之間停止買賣，沒有日 K。
- 2888 最後交易日成交 11.5 億股（換股前的套利賣壓），量是平常的十倍以上。
- 新聞寫三商壽最後交易日「平盤價 9.83 元」，證交所收盤是 9.70：新聞的盤中數字不能當收盤 golden。

## 決策 SQL
```sql
WITH lt(stk_code, last_day) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19')),
px AS (
  SELECT lt.stk_code,
         (SELECT close FROM pop.ohlcv_daily o WHERE o.stk_code = lt.stk_code AND o.trade_date = DATE '2025-06-05') AS buy,
         (SELECT close FROM pop.ohlcv_daily o WHERE o.stk_code = lt.stk_code AND o.trade_date = lt.last_day) AS sell
  FROM lt
)
SELECT stk_code, buy, sell, round(100.0 * (sell / buy - 1), 1) AS return_pct,
       CASE WHEN buy IS NULL OR sell IS NULL THEN '資料不足' WHEN sell > buy THEN '策略有效' ELSE '策略無效' END AS signal
FROM px ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 最後交易日的開高低收、成交股數 = 證交所每日收盤行情（MI_INDEX），完全相等
golden 取自 `twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=<日>&type=ALLBUT0999&response=json`（2026-12-05 取得）。管線的歷史日 K 走單股單月 `exchangeReport/STOCK_DAY`（`app/ohlcv_source.py` per_stock_month），MI_INDEX 只在 7 天內的視窗才用，所以是同一發布者的另一個介面（README §7.1 accuracy 來源第 1 項）。抓得到 adapter 欄位錯位、千分位、最後一個月被截斷（下市月只有半個月）；抓不到 TWSE 本身的錯。
```sql
WITH golden(stk_code, d, open, high, low, close, volume) AS (VALUES
  ('2888', DATE '2025-07-11', 11.40, 11.85, 11.30, 11.80, 1150009120),
  ('2809', DATE '2025-09-17', 57.20, 57.40, 56.50, 56.60, 20309872),
  ('2867', DATE '2026-08-19', 9.82, 9.86, 9.70, 9.70, 76212030)
)
SELECT g.stk_code, g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS twse_close, g.volume AS twse_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE (stk_code, trade_date) IN (('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19'))
```

### C2 completeness — 每檔最後一筆日 K 正好是最後交易日（不早：下市月沒被截斷；不晚：停止買賣後沒有列）
期待值從 golden 的最後交易日來，不從 DB 的下市日推（Q075 C2 同一寫法）。
```sql
WITH lt(stk_code, last_day) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19'))
SELECT lt.stk_code, lt.last_day, max(o.trade_date) AS db_last_day, count(o.trade_date) AS n_days
FROM lt LEFT JOIN pop.ohlcv_daily o ON o.stk_code = lt.stk_code
GROUP BY lt.stk_code, lt.last_day
HAVING max(o.trade_date) IS DISTINCT FROM lt.last_day
```

### C3 cross-source — 2025-06-05 的日 K 收盤 = 估值表的收盤價（三檔）
日 K 走 STOCK_DAY，估值表走 `BWIBBU_d`（`app/valuation_source.py`），兩個 endpoint、兩個 adapter。決策的買進價就是這個值。
```sql
SELECT v.stk_code, v.close_price, o.close
FROM pop.company_valuation v JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2888','2809','2867') AND v.as_of = DATE '2025-06-05'
  AND v.close_price IS DISTINCT FROM o.close
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.company_valuation v JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2888','2809','2867') AND v.as_of = DATE '2025-06-05'
```

## 已知限制
- 報酬只算價差，沒算持有期間的現金股利，也沒算換股後的價值（換股比例、收購價見各公司公告）。
- 最後交易日寫死在 SQL；換股票要重查（Q075 同）。
- 只驗併購下市；全額交割、暫停交易後下市的股票，最後一筆日 K 可能遠早於下市日，C2 的期待值要另外推。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；日 K 還沒爬，C1、C3 可比對 0（INCONCLUSIVE）、C2 FAIL（還沒爬）；dry-run 21 個月＋估值 0（Q075 已補） |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q078.md) | 第一次執行；最後交易日 3／3 對 MI_INDEX；2809 +13.8%、2867 +85.5% 策略有效，2888 −0.8% 無效 |
| 2026-12-21 | PASS 3／3 | [r141](../runs/2026-12-21_Q078_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 21 列 |
