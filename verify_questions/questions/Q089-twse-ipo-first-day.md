---
id: Q089
title: 東擎科技（7710）2026-10-27 上市，首日收盤買進抱到 11-30 虧超過 10% 嗎？上市首日的日 K 在（上市版的 I042 對照）、價量對得上證交所、之後每個交易日都有、漲跌接得上前一日收盤、上市日對得上 ISIN、上市前沒有估值嗎？
strategy: event              # §5.1 事件（新股上市）
status: passing
stocks: ["7710"]
window: {since: 2026-10-27, until: 2026-11-30}
pop_tables: [ohlcv_daily, company_valuation, company_basic_info_list]
crawl:                       # 母體來自 company_basic_info_list（上市日 2026-10-27）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["7710"]}
    order_by: ["month_start_date"]
    since: 2026-10-01
    until: 2026-11-01
    budget: 2                # TWSE STOCK_DAY 單股單月
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["7710"]}
    order_by: ["valuation_date"]
    since: 2026-11-05
    until: 2026-11-05
    budget: 1                # 上市日 27 日 > 5 日，第一個取樣日是 11-05
issues: []
last_run: 2026-12-05
---

## 決策情境
回測：新股上市首日收盤買進（追蜜月行情），抱到 2026-11-30 收盤。報酬 < −10% → 「新股首日不追價」規則成立；否則不動作。

**為什麼挑上市新股**：第 78 輪 Q085 發現 TPEx 個股月成交把掛牌首日寫成 `115/09/03*`，adapter 丟掉首日（I042）。TWSE 的 STOCK_DAY 首日日期沒有星號，但首日漲跌寫成 `X0.00`（沒有參考價）。本題驗上市這條路徑的首日沒有同樣的問題，作為 I042 的對照組。

邊界案例：
- 首日漲跌：MI_INDEX 漲跌欄是 `X`、價差 0.00（新股沒有前一日收盤）；STOCK_DAY 是 `X0.00`，`_parse_num` 解析成 NULL（README §7.1、LEDGER 剖析：除權息日 `X` 同樣是 NULL）。
- 10 月 23、26 日 TWSE 休市（FMTQIK 2026-10 沒有這兩天）；上市日之後到 11-30 共 25 個交易日。

## 決策 SQL
```sql
SELECT a.close AS close_first_day, b.close AS close_1130, round(100.0 * (b.close / a.close - 1), 1) AS ret_pct,
       CASE WHEN a.close IS NULL OR b.close IS NULL THEN '資料不足'
            WHEN b.close < 0.9 * a.close THEN '新股首日不追價規則成立' ELSE '不動作' END AS signal
FROM (SELECT 1) one
LEFT JOIN pop.ohlcv_daily a ON a.stk_code = '7710' AND a.trade_date = DATE '2026-10-27'
LEFT JOIN pop.ohlcv_daily b ON b.stk_code = '7710' AND b.trade_date = DATE '2026-11-30'
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 首日 10-27、次日 10-28、11-30 的開高低收與成交股數 = 證交所每日收盤行情（MI_INDEX），完全相等
golden 取自 `twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=<YYYYMMDD>&type=ALLBUT0999&response=json`（2026-12-05 取得）；管線的歷史日 K 走單股單月 STOCK_DAY（Q078、Q086 同一做法）。兩邊都是精確股數。
```sql
WITH golden(d, open, high, low, close, volume) AS (VALUES
  (DATE '2026-10-27', 134.00, 135.00, 117.50, 128.50, 1496730),
  (DATE '2026-10-28', 129.50, 138.00, 129.50, 138.00, 1189036),
  (DATE '2026-11-30', 95.80, 97.20, 93.00, 96.80, 227349)
)
SELECT g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS twse_close, g.volume AS twse_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = '7710' AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily WHERE stk_code = '7710' AND trade_date IN (DATE '2026-10-27', DATE '2026-10-28', DATE '2026-11-30')
```

### C2 completeness — 上市日到 11-30 的每個 TWSE 交易日都有日 K，上市日以前沒有
期待集合是 TWSE 交易日（`afterTrading/FMTQIK?date=20261001`、`20261101`，2026-12-05 取得）：週一到週五，10 月扣掉 23、26 日休市，10-27 起共 25 天。
```sql
WITH e AS (
  SELECT g::date AS d FROM generate_series(DATE '2026-10-27', DATE '2026-11-30', INTERVAL '1 day') g
  WHERE extract(isodow FROM g) < 6
)
SELECT 'missing' AS what, e.d FROM e
WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = '7710' AND o.trade_date = e.d)
UNION ALL
SELECT 'before_listing', trade_date FROM pop.ohlcv_daily WHERE stk_code = '7710' AND trade_date < DATE '2026-10-27'
```

### C3 accuracy — 母體的上市日 = TWSE 證券編碼（ISIN）的公開發行日 2026/10/27
golden 取自 `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（2026-12-05 取得：`7710 東擎科技 TW0007710006 2026/10/27 上市 電腦及週邊設備業`）；管線的上市日來自 TWSE OpenAPI 公司基本資料（`app/sources.py`）。上市日錯，估值與日 K 的 seed 起點就錯。
```sql
SELECT s.stk_code, b.listing_date, DATE '2026-10-27' AS isin_date
FROM (VALUES ('7710')) s(stk_code) LEFT JOIN pop.company_basic_info_list b ON b.stk_code = s.stk_code
WHERE b.listing_date IS DISTINCT FROM DATE '2026-10-27'
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.company_basic_info_list WHERE stk_code = '7710' AND listing_date IS NOT NULL
```

### C4 point-in-time — 估值的取樣日與資料日都不早於上市日；資料日不晚於取樣日
上市前的估值列代表 seed 用錯上市日、或回溯取到別檔的資料。
```sql
SELECT as_of, data_date, close_price FROM pop.company_valuation
WHERE stk_code = '7710' AND (as_of < DATE '2026-10-27' OR data_date < DATE '2026-10-27' OR data_date > as_of)
```

### C5 internal — 首日以後，每天的漲跌 = 當日收盤 − 前一個交易日收盤（誤差 0.005）
STOCK_DAY 的漲跌欄是上游給的，收盤是同一列的另一欄；兩者接不上代表列錯位（日期和價格配錯）或漏了中間某一天。首日沒有參考價，漲跌是 NULL，不比。
```sql
WITH o AS (
  SELECT trade_date, close, change, lag(close) OVER (ORDER BY trade_date) AS prev_close
  FROM pop.ohlcv_daily WHERE stk_code = '7710' AND trade_date BETWEEN DATE '2026-10-27' AND DATE '2026-11-30'
)
SELECT trade_date, prev_close, close, change FROM o
WHERE prev_close IS NOT NULL AND (change IS NULL OR abs(close - prev_close - change) > 0.005)
```
可比對列數（預期 24）：
```sql
SELECT greatest(count(*) - 1, 0) FROM pop.ohlcv_daily WHERE stk_code = '7710' AND trade_date BETWEEN DATE '2026-10-27' AND DATE '2026-11-30'
```

## 已知限制
- 只有一檔上市新股；上櫃新股的首日目前缺（I042），對照組只有這一邊。
- 交易日曆寫死（FMTQIK）；換期間要重查。
- 決策沒有承銷價（首日相對承銷價的漲幅要另找公開說明書），只看上市後的報酬。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN；C3 1／1 已對上（母體已在庫）；日 K、估值還沒爬：C1、C5 INCONCLUSIVE、C2 25 列 FAIL，C4 0 列（還沒有估值列，空集合）；dry-run 2＋1 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q089.md) | 第一次執行；上市首日 10-27 有列（I042 的上市對照組正常）、三天價量對 MI_INDEX、25 個交易日都有、24 天漲跌接前日收盤；首日收盤抱到 11-30 −24.7% → 新股首日不追價規則成立 |
| 2026-12-21 | PASS 5／5 | [r145](../runs/2026-12-21_Q089_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 3 列 |
