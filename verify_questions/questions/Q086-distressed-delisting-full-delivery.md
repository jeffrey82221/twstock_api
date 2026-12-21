---
id: Q086
title: 森崴能源（6806）因鉅額虧損被打入全額交割、分盤交易到 2026-06-23 終止上市，從公告前最後一個正常交易日抱到最後交易日虧多少？日 K 在全額交割期間每天都有、停在最後交易日、價量對得上證交所，估值不超過下市日嗎？
strategy: event              # §5.1 事件（下市）
status: passing
stocks: ["6806"]
window: {since: 2026-04-01, until: 2026-06-22}
pop_tables: [ohlcv_daily, company_valuation, delisted_company_list]
crawl:                       # 母體來自 delisted_company_list（終止上市 2026-06-23）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["6806"]}
    order_by: ["month_start_date"]
    since: 2026-04-01
    until: 2026-06-01
    budget: 3                # TWSE STOCK_DAY 單股單月
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["6806"]}
    order_by: ["valuation_date"]
    since: 2026-04-05
    until: 2026-06-05
    budget: 3
issues: []
last_run: 2026-12-05
---

## 決策情境
回測：持有森崴能源，在 2026-05-14（證交所公告變更交易方法前最後一個正常交易日）收盤賣出，或抱到最後交易日 2026-06-22 收盤。後者虧損 > 50% → 「下市公告當天就該出場」的規則有效。

**這是 Q075、Q078 已知限制裡說的「非併購下市」**：併購下市的股票停牌前都正常交易，財務危機下市的股票在終止上市前一個多月就打入全額交割、分盤集合競價（每 30 分鐘撮合一次），日 K 仍每天有，但價格連續跌停、量縮。日 K 若在全額交割期間斷掉，回測的出場價會錯；若下市後還有列，回測會以為還能賣。

邊界案例（經濟日報 money.udn.com/money/amp/story/5607/9501000、ETtoday finance.ettoday.net/news/3165597，2026-12-05 取得）：
- 2025 年財報認列預期成本虧損 158.65 億，新聞稱最新財報淨值為負（但 TWSE 的 PBR 一直是正的，見已知限制）；證交所公告 2026-05-15 起變更交易方法（全額交割）並採分盤集合競價，2026-06-23 終止上市。
- 05-14 收盤 17.30 一價到底（跌停鎖死，開高低收同價）；MI_INDEX 當天漲跌欄標 `X`。
- 2026-06-19 端午節休市（TWSE FMTQIK 6 月沒有 06-19）。

## 決策 SQL
```sql
SELECT a.close AS close_0514, b.close AS close_0622, round(100.0 * (b.close / a.close - 1), 1) AS ret_pct,
       CASE WHEN a.close IS NULL OR b.close IS NULL THEN '資料不足' WHEN b.close < 0.5 * a.close THEN '公告當天出場規則有效' ELSE '規則無效' END AS signal
FROM (SELECT 1) one
LEFT JOIN pop.ohlcv_daily a ON a.stk_code = '6806' AND a.trade_date = DATE '2026-05-14'
LEFT JOIN pop.ohlcv_daily b ON b.stk_code = '6806' AND b.trade_date = DATE '2026-06-22'
```
（第 79 輪執行前改成 LEFT JOIN，README §7.2「決策 SQL 也從期待集合出發」；原本的 inner join 在缺列時回 0 列。）

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 05-14（最後正常交易日）、05-15（全額交割首日）、06-22（最後交易日）的開高低收與成交股數 = 證交所每日收盤行情（MI_INDEX）
golden 取自 `twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=<日>&type=ALLBUT0999&response=json`（2026-12-05 取得）；管線的歷史日 K 走 STOCK_DAY（Q078 C1 同一做法）。全額交割股在 MI_INDEX 和一般股票同一張表。
```sql
WITH golden(d, open, high, low, close, volume) AS (VALUES
  (DATE '2026-05-14', 17.30, 17.30, 17.30, 17.30, 5129944),
  (DATE '2026-05-15', 15.60, 15.60, 15.60, 15.60, 1222792),
  (DATE '2026-06-22', 3.17, 3.56, 3.17, 3.51, 6690040)
)
SELECT g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS twse_close, g.volume AS twse_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = '6806' AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily WHERE stk_code = '6806' AND trade_date IN (DATE '2026-05-14', DATE '2026-05-15', DATE '2026-06-22')
```

### C2 completeness — 全額交割期間（05-15 ～ 06-22）每個 TWSE 交易日都有日 K，最後一筆正好是 06-22
期待集合是 TWSE 交易日（FMTQIK 2026-05、06 月，扣掉 06-19 端午）：週一到週五扣 06-19，共 26 天。
```sql
WITH e AS (
  SELECT g::date AS d FROM generate_series(DATE '2026-05-15', DATE '2026-06-22', INTERVAL '1 day') g
  WHERE extract(isodow FROM g) < 6 AND g::date <> DATE '2026-06-19'
)
SELECT 'missing' AS what, e.d FROM e
WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = '6806' AND o.trade_date = e.d)
UNION ALL
SELECT 'after_last_day', trade_date FROM pop.ohlcv_daily WHERE stk_code = '6806' AND trade_date > DATE '2026-06-22'
```

### C3 point-in-time — 估值列不晚於終止上市日、資料日不晚於取樣日也不晚於最後交易日；下市清單的終止日 = 公告的 2026-06-23
```sql
SELECT 'valuation' AS what, v.as_of::text, v.data_date::text FROM pop.company_valuation v
WHERE v.stk_code = '6806' AND (v.as_of >= DATE '2026-06-23' OR v.data_date > v.as_of OR v.data_date > DATE '2026-06-22')
UNION ALL
SELECT 'delisting_date', coalesce(d.delisting_date::text, 'missing'), '2026-06-23'
FROM (VALUES ('6806')) s(stk_code) LEFT JOIN pop.delisted_company_list d ON d.stk_code = s.stk_code
WHERE d.delisting_date IS DISTINCT FROM DATE '2026-06-23'
```

### C4 cross-source — 每個估值取樣日的收盤價 = 資料日的日 K 收盤（04-05 ～ 06-05，含全額交割期間的 06-05）
日 K 走 STOCK_DAY、估值走 BWIBBU_d；全額交割期間 BWIBBU 是否照常列出該股是本句要看的。
```sql
SELECT v.as_of, v.data_date, v.close_price, o.close
FROM pop.company_valuation v LEFT JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code = '6806' AND v.as_of BETWEEN DATE '2026-04-05' AND DATE '2026-06-05'
  AND v.close_price IS DISTINCT FROM o.close
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.company_valuation v JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code = '6806' AND v.as_of BETWEEN DATE '2026-04-05' AND DATE '2026-06-05' AND v.close_price IS NOT NULL
```

## 已知限制
- 只有一檔；暫停交易後直接下市（沒有全額交割期間）的股票，最後一筆日 K 可能早於下市日很多，C2 的期待集合要另外推。
- 端午休市與交易日寫死（FMTQIK）；換期間要重查。
- C4 只比收盤價。出題時以為淨值為負會讓 PBR 變 NULL，第 79 輪執行時 PBR 是 6.8／4.07／8.55（財報 114/4、114/4、115/1，隱含每股淨值 5.11、5.11、0.66），和 TWSE 個股月查詢 `afterTrading/BWIBBU?stockNo=6806` 原頁相同；新聞說的「淨值為負」和 TWSE 採用的淨值口徑不同，原因未查，本題不用 PBR 決策。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN §5.2；C3 0 違規（下市日已對上）；日 K、估值還沒爬，C1、C4 INCONCLUSIVE、C2 26 列 FAIL；dry-run 3＋3 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q086.md) | 第一次執行；全額交割 26 個交易日都有日 K（17 天一價到底）、停在 06-22；05-14 → 06-22 −79.7% → 公告當天出場規則有效；決策 SQL 執行前改 LEFT JOIN；PBR 是正的，卡片「淨值為負」改成新聞說法 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q086_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 6 列 |
