---
id: Q118
title: 2026 年 12 月哪幾個交易日台指期近月收盤價與結算價差超過 1%（尾盤價差異常，不在收盤價建倉）？TAIFEX 日表全表每天只有一列、沒有落後股市、價格與比率的位數正確、結算價都是正數、OHLC 合理、日漲跌不超過漲跌幅限制、Put/Call 比 = 賣權 ÷ 買權，週六的交易日也都在嗎？
strategy: market             # §5.1 市場（台指期尾盤價差；TAIFEX 日表全表品質）
status: passing
stocks: []
window: {since: 1998-07-21, until: 2026-12-18}
pop_tables: [taifex_derivatives_daily]
crawl:
  - seed: taifex_derivatives_day_list
    filters: {}
    order_by: ["trade_date"]
    since: 2026-12-01
    until: 2026-12-18
    budget: 14               # 已在庫；全歷史第 128 輪補完
issues: [I052, I053]
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 2026-12-18。台指期近月合約當天 |收盤價 − 結算價| ÷ 收盤價 > 1% → 「尾盤價差異常」：收盤價不代表當天的成交重心，不在收盤價建倉、改用結算價；結算價沒有值 → 「資料不足」；否則「正常」。

**品質目的**：`taifex_derivatives_daily`（PR #88 新表）只有 Q116、Q117 的抽樣斷言，維度矩陣的唯一性、及時性、精確性、合理性四格是空的。本題全表（1998-07-21 ～ 2026-12-18，7,414 個平日列）一次補上，並找兩個出題時看到的疑點：

1. **結算價 0**：TAIFEX `futDataDown` 在最後結算日把到期契約的「結算價」寫成 `0`（2008-12 起；到期契約的最後結算價另外公布），adapter `_number("0")` 存成 0.0。出題時全表 217 天的 `tx_settlement_price = 0`；用結算價算每日損益或價差會錯成 −100%。
2. **週六交易日**：`taifex_derivatives_day_list` 只產生週一到週五。2026-12-21 用 adapter 讀 TAIFEX 期貨月檔：1998 ～ 2000 年隔週六有交易（62 天），2006 ～ 2018 年的補行上班日週六也有交易（23 天，最後一次 2018-12-22），共 85 天不在表裡。日漲跌檢查也因此在 2000-11-20 看到 −10.5%（漲跌幅限制 7%）：前一個交易日其實是週六 11-18（收盤 5,130），不是週五 11-17（5,330）。

## 決策 SQL
```sql
SELECT trade_date, tx_contract_month, tx_close, tx_settlement_price,
       CASE WHEN tx_close IS NULL OR tx_settlement_price IS NULL THEN '資料不足'
            WHEN abs(tx_close - tx_settlement_price) / tx_close > 0.01 THEN '尾盤價差異常'
            ELSE '正常' END AS signal
FROM pop.taifex_derivatives_daily
WHERE trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-18' AND tx_close IS NOT NULL
ORDER BY trade_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 uniqueness — 全表：每個交易日只有一列
```sql
SELECT trade_date, count(*) AS rows FROM pop.taifex_derivatives_daily GROUP BY trade_date HAVING count(*) > 1
```

### C2 freshness — 全表：TAIFEX 最新資料日不落後股市（上市日 K 當月表的最新交易日）
TAIFEX 與證交所的交易日相同；股市有資料而 TAIFEX 沒有，代表日表沒補。沒有排程（使用者決定先不建 pg_cron），兩邊都靠手動補爬，所以用股市當基準而不是今天。
```sql
SELECT t.latest AS taifex_latest, o.latest AS twse_latest
FROM (SELECT max(trade_date) AS latest FROM pop.taifex_derivatives_daily WHERE tx_close IS NOT NULL) t,
     (SELECT max(trade_date) AS latest FROM pop.ohlcv_daily_current) o
WHERE t.latest < o.latest
```

### C3 precision — 全表：台指期價格、量、未平倉是整數（最小跳動 1 點），兩個 Put/Call 比最多 2 位小數
```sql
SELECT trade_date, tx_open, tx_high, tx_low, tx_close, tx_settlement_price, txo_pc_oi_ratio_pct, txo_pc_volume_ratio_pct
FROM pop.taifex_derivatives_daily
WHERE tx_open <> trunc(tx_open) OR tx_high <> trunc(tx_high) OR tx_low <> trunc(tx_low) OR tx_close <> trunc(tx_close)
   OR tx_settlement_price <> trunc(tx_settlement_price) OR tx_volume <> trunc(tx_volume) OR tx_open_interest <> trunc(tx_open_interest)
   OR txo_pc_oi_ratio_pct <> round(txo_pc_oi_ratio_pct, 2) OR txo_pc_volume_ratio_pct <> round(txo_pc_volume_ratio_pct, 2)
```

### C4 validity — 全表：結算價有值時一定是正數（0 不是價格，沒有結算價要是 NULL）
```sql
SELECT trade_date, tx_contract_month, tx_close, tx_settlement_price
FROM pop.taifex_derivatives_daily WHERE tx_settlement_price <= 0
```

### C5 reasonableness — 全表：有資料的交易日開高低收都是正數、最低 ≤ 開盤與收盤 ≤ 最高、成交量 > 0、未平倉 ≥ 0
```sql
SELECT trade_date, tx_open, tx_high, tx_low, tx_close, tx_volume, tx_open_interest
FROM pop.taifex_derivatives_daily
WHERE tx_close IS NOT NULL
  AND (tx_open <= 0 OR tx_low <= 0 OR tx_low > least(tx_open, tx_close) OR tx_high < greatest(tx_open, tx_close)
       OR tx_volume <= 0 OR tx_open_interest < 0)
```

### C6 reasonableness — 全表：相鄰交易日的近月收盤漲跌不超過漲跌幅限制（2015-06-01 前 7%、之後 10%）＋ 0.6%；換月日再加 2%
漲跌幅以前一日**結算價**為基準，收盤對收盤可以略超過限制（2008-01-22 −7.05%、2026-11-24 +10.25% 都是跌停／漲停），容許 0.6%；換月日比的是兩個不同合約，加 2%（近月與次月價差）。
```sql
WITH d AS (
  SELECT trade_date, tx_contract_month, tx_close,
         lag(tx_close) OVER (ORDER BY trade_date) AS prev_close, lag(tx_contract_month) OVER (ORDER BY trade_date) AS prev_month
  FROM pop.taifex_derivatives_daily WHERE tx_close IS NOT NULL)
SELECT trade_date, prev_month, tx_contract_month, prev_close, tx_close, round(tx_close / prev_close - 1, 4) AS chg
FROM d
WHERE prev_close IS NOT NULL
  AND abs(tx_close / prev_close - 1) > CASE WHEN trade_date < DATE '2015-06-01' THEN 0.076 ELSE 0.106 END
                                      + CASE WHEN tx_contract_month <> prev_month THEN 0.02 ELSE 0 END
```

### C7 consistency — 全表：TAIFEX 公布的 Put/Call 未平倉比、成交量比 = 賣權 ÷ 買權 × 100（四捨五入 2 位）
```sql
SELECT trade_date, txo_put_open_interest, txo_call_open_interest, txo_pc_oi_ratio_pct, txo_put_volume, txo_call_volume, txo_pc_volume_ratio_pct
FROM pop.taifex_derivatives_daily
WHERE (txo_call_open_interest > 0 AND abs(txo_pc_oi_ratio_pct - round(txo_put_open_interest * 100.0 / txo_call_open_interest, 2)) > 0.005)
   OR (txo_call_volume > 0 AND abs(txo_pc_volume_ratio_pct - round(txo_put_volume * 100.0 / txo_call_volume, 2)) > 0.005)
```

### C8 completeness — 八個週六交易日（1998 ～ 2018，TAIFEX 期貨每日交易行情）都有列、近月收盤對得上
golden：TAIFEX `futDataDown`（TX、一般時段、近月），2026-12-21 讀取。1998 ～ 2000 年隔週六交易，2006 ～ 2018 年補行上班日週六交易（最後一次 2018-12-22）。
```sql
WITH g(trade_date, tx_close) AS (VALUES
  (DATE '1998-08-01', 7609::numeric), (DATE '1999-02-20', 6140), (DATE '2000-11-18', 5130), (DATE '2006-10-14', 7102),
  (DATE '2009-01-17', 4349), (DATE '2012-03-03', 8120), (DATE '2016-09-10', 8953), (DATE '2018-12-22', 9585))
SELECT g.trade_date, g.tx_close AS golden_close, t.tx_close
FROM g LEFT JOIN pop.taifex_derivatives_daily t ON t.trade_date = g.trade_date
WHERE t.tx_close IS DISTINCT FROM g.tx_close
```

## 已知限制
- C2 的基準是上市日 K 當月表；兩張表都沒有排程時，兩邊一起落後也會 PASS（時效由「最新盤點發現」的及時性行提醒）。
- C8 只抽 8 天；週六交易日共 85 天（1998 年 11、1999 年 25、2000 年 26、2006 ～ 2018 年 23）。
- 換月日的 2% 是經驗值：近月、次月價差在除息旺季（7 ～ 8 月）可以到 1.5%。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-21 | 試跑（d） | — | 出題（第 133 輪）：SQL 都可執行、沒有 WARN §5.2；全表已在庫、dry-run 0；golden TAIFEX futDataDown（adapter 月檔，2026-12-21） |
| 2026-12-21 | FAIL（C4 217、C6 2、C8 8） | [r133](../runs/2026-12-21_Q118_r133.md) | 第一次正式執行：最後結算日結算價 0（[I052](../issues/I052-taifex-settlement-price-zero.md)，S2）；85 個週六交易日沒有列（[I053](../issues/I053-taifex-day-list-skips-saturday-sessions.md)，S3）；C1 ～ C3、C5、C7 全表 PASS |
| 2026-12-21 | PASS 8／8 | [r134](../runs/2026-12-21_Q118_r134.md) | 修復同步：I052、I053 closed（`54d4315`） |
