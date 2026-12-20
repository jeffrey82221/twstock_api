---
id: Q116
title: 2024 年 12 月哪幾個交易日的臺指選擇權未平倉 Put/Call 比高於 110% 或低於 80%？這個月的 22 個交易日是不是都有資料、資料日就是當天，選擇權行情表（扣掉當天結算的契約）的買賣權未平倉量對得上 TAIFEX 公布的 Put/Call 比、三天的比率對得上期交所網頁，外資台指期淨未平倉 = 多方 − 空方嗎？
strategy: market             # §5.1 市場（擇時：選擇權 PCR＋期貨未平倉）
status: passing
stocks: []
window: {since: 2024-12-02, until: 2024-12-31}
pop_tables: [taifex_derivatives_daily]
crawl:
  - seed: taifex_derivatives_day_list
    filters: {}
    order_by: ["trade_date"]
    since: 2024-12-01
    until: 2024-12-31
    budget: 22               # 2024-12 的 22 個平日（當月沒有國定假日）；每列打 TAIFEX 最多 5 個月份檔，同月份共用快取
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 各交易日收盤後（TAIFEX 行情 13:45 後、三大法人約 15:00 公布）。臺指選擇權未平倉 Put/Call 比（`txo_pc_oi_ratio_pct`）> 110% → 賣權堆高、下檔有支撐，「偏多」；< 80% → 「偏空」；其餘不動作。外資台指期淨未平倉（`foreign_tx_net_oi`）當輔助：淨空單比前一日擴大 3,000 口以上時，偏多訊號降為觀察。

**品質目的**：`taifex_derivatives_daily` 是新表（PR #88），這題是第一次驗：
1. 完整性：2024-12 每個交易日都有一列，資料日就是 `trade_date`（`max_lookback_days=0`，不回填）。
2. 跨來源：Put/Call 比的公布值來自 `pcRatioDown`；`txo_quotes_*` 是 adapter 從 `optDataDown`（逐序列行情，一個月約 13MB）自己加總的，兩個檔案獨立。未平倉要扣掉「當天最後結算」的契約（月選第 3 個週三、週選 `W`n 第 n 個週三，遇假日順延），TAIFEX 的公布值不含它們；12-04、12-11（週選 W1、W2）、12-18（月選 202412）、12-25（週選 W4）都有契約在當天結算，是這條規則的測試點。
3. 準確性：三天的比率對 TAIFEX 網頁「臺指選擇權 Put/Call 比」（2026-12-20 查詢）。

golden（https://www.taifex.com.tw/cht/3/pcRatio ，2026-12-20 查詢 2024/12/01–2024/12/31，共 22 個交易日）：

| 日期 | 賣權未平倉 | 買權未平倉 | 未平倉比率% | 備註 |
| --- | ---: | ---: | ---: | --- |
| 2024-12-02 | 174,156 | 163,310 | 106.64 | |
| 2024-12-18 | 51,755 | 66,304 | 78.06 | 月選 202412 最後結算日 |
| 2024-12-31 | 134,738 | 156,945 | 85.85 | |

外資台指期（TXF）2024-12-02：多方未平倉 15,865、空方 53,374、淨額 −37,509（https://www.taifex.com.tw/cht/3/futContractsDate ，2026-12-20 查詢）。

## 決策 SQL
```sql
WITH expected AS (
  SELECT d::DATE AS trade_date
  FROM generate_series(DATE '2024-12-02', DATE '2024-12-31', INTERVAL '1 day') AS d
  WHERE EXTRACT(ISODOW FROM d) < 6
)
SELECT e.trade_date, t.data_date, t.txo_pc_oi_ratio_pct, t.foreign_tx_net_oi,
       CASE WHEN t.txo_pc_oi_ratio_pct IS NULL THEN '資料不足'
            WHEN t.txo_pc_oi_ratio_pct > 110 THEN '偏多'
            WHEN t.txo_pc_oi_ratio_pct < 80 THEN '偏空'
            ELSE '不動作' END AS signal
FROM expected e
LEFT JOIN pop.taifex_derivatives_daily t ON t.trade_date = e.trade_date
ORDER BY e.trade_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2024-12 的 22 個平日（當月沒有國定假日）每天都有一列，資料日 = 當天
從期待集合出發：沒爬、假日 404（全欄 NULL）或回溯到別天，都會回傳違規。
```sql
WITH expected AS (
  SELECT d::DATE AS trade_date
  FROM generate_series(DATE '2024-12-02', DATE '2024-12-31', INTERVAL '1 day') AS d
  WHERE EXTRACT(ISODOW FROM d) < 6
)
SELECT e.trade_date, t.data_date
FROM expected e
LEFT JOIN pop.taifex_derivatives_daily t ON t.trade_date = e.trade_date
WHERE t.data_date IS DISTINCT FROM e.trade_date
```

### C2 cross-source — 選擇權行情表（optDataDown，扣當天結算的契約）的買賣權成交量、未平倉量 = TAIFEX Put/Call 比公布值（pcRatioDown）
兩邊是不同的下載檔，adapter 沒有互算（`app/taifex_source.py` 的 `summarize_options` 只讀 optDataDown，`parse_pcr` 只讀 pcRatioDown）。
```sql
SELECT trade_date, txo_quotes_put_open_interest, txo_put_open_interest,
       txo_quotes_call_open_interest, txo_call_open_interest,
       txo_quotes_put_volume, txo_put_volume, txo_quotes_call_volume, txo_call_volume
FROM pop.taifex_derivatives_daily
WHERE trade_date BETWEEN DATE '2024-12-02' AND DATE '2024-12-31'
  AND (txo_quotes_put_open_interest IS DISTINCT FROM txo_put_open_interest
       OR txo_quotes_call_open_interest IS DISTINCT FROM txo_call_open_interest
       OR txo_quotes_put_volume IS DISTINCT FROM txo_put_volume
       OR txo_quotes_call_volume IS DISTINCT FROM txo_call_volume)
```
可比對列數（預期 22）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date BETWEEN DATE '2024-12-02' AND DATE '2024-12-31'
  AND txo_quotes_put_open_interest IS NOT NULL AND txo_put_open_interest IS NOT NULL
```

### C3 accuracy — 三天的買賣權未平倉量與比率 = TAIFEX 網頁（含月選最後結算日 12-18）
```sql
WITH g(trade_date, put_oi, call_oi, pct) AS (VALUES
  (DATE '2024-12-02', 174156, 163310, 106.64),
  (DATE '2024-12-18', 51755, 66304, 78.06),
  (DATE '2024-12-31', 134738, 156945, 85.85))
SELECT g.trade_date, t.txo_put_open_interest, g.put_oi, t.txo_call_open_interest, g.call_oi,
       t.txo_pc_oi_ratio_pct, g.pct
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.txo_put_open_interest IS DISTINCT FROM g.put_oi
   OR t.txo_call_open_interest IS DISTINCT FROM g.call_oi
   OR t.txo_pc_oi_ratio_pct IS DISTINCT FROM g.pct
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '2024-12-02', DATE '2024-12-18', DATE '2024-12-31')
  AND txo_pc_oi_ratio_pct IS NOT NULL
```

### C4 accuracy — 2024-12-02 外資台指期多方、空方、淨未平倉 = TAIFEX 網頁
```sql
WITH g(trade_date, long_oi, short_oi, net_oi) AS (VALUES (DATE '2024-12-02', 15865, 53374, -37509))
SELECT g.trade_date, t.foreign_tx_long_oi, t.foreign_tx_short_oi, t.foreign_tx_net_oi
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.foreign_tx_long_oi IS DISTINCT FROM g.long_oi
   OR t.foreign_tx_short_oi IS DISTINCT FROM g.short_oi
   OR t.foreign_tx_net_oi IS DISTINCT FROM g.net_oi
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date = DATE '2024-12-02' AND foreign_tx_net_oi IS NOT NULL
```

### C5 internal — 全表：外資台指期淨未平倉 = 多方 − 空方
三個值都是 futContractsDateDown 原樣給的欄位（「多方未平倉口數」「空方未平倉口數」「多空未平倉口數淨額」），adapter 沒有互算。
```sql
SELECT trade_date, foreign_tx_long_oi, foreign_tx_short_oi, foreign_tx_net_oi
FROM pop.taifex_derivatives_daily
WHERE foreign_tx_net_oi IS NOT NULL
  AND foreign_tx_net_oi <> foreign_tx_long_oi - foreign_tx_short_oi
```
可比對列數（窗口內預期 22）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date BETWEEN DATE '2024-12-02' AND DATE '2024-12-31' AND foreign_tx_net_oi IS NOT NULL
```

### C6 validity — 全表：近月 OHLC 次序、未平倉與比率為正、全部月份合計 ≥ 近月
```sql
SELECT trade_date, tx_open, tx_high, tx_low, tx_close, tx_open_interest, tx_total_open_interest,
       tx_volume, tx_total_volume, txo_pc_oi_ratio_pct
FROM pop.taifex_derivatives_daily
WHERE data_date IS NOT NULL
  AND (tx_low > LEAST(tx_open, tx_close) OR tx_high < GREATEST(tx_open, tx_close)
       OR tx_open_interest <= 0 OR tx_total_open_interest < tx_open_interest
       OR tx_total_volume < tx_volume
       OR txo_pc_oi_ratio_pct <= 0)
```

### C7 point-in-time — 全表：資料日不晚於 `as_of`、不晚於台北今天；近月契約不早於資料日的月份（不拿已到期的契約）
```sql
SELECT trade_date, as_of, data_date, tx_contract_month
FROM pop.taifex_derivatives_daily
WHERE data_date IS NOT NULL
  AND (data_date > as_of
       OR data_date > (now() AT TIME ZONE 'Asia/Taipei')::date
       OR tx_contract_month < to_char(data_date, 'YYYYMM'))
```

## 已知限制
- C1 的期待集合是 2024-12 的全部平日；這個月剛好沒有國定假日。換窗口時要扣掉休市日（休市日 raw 為 NULL，view 全欄 NULL）。
- 三大法人只有「交易日前三年」查得到（TAIFEX 規定）；2024-12 的法人欄位要在 2027-12 前爬進 `pop`，之後上游回 `outside_window`，C4、C5 會變 INCONCLUSIVE。
- C3 的 golden 與 `pcRatioDown` 是 TAIFEX 同一份公布資料的兩個出口（網頁 vs 下載檔），驗的是 adapter 解析與欄位對應，不是 TAIFEX 自己的計算；獨立的跨來源是 C2（逐序列行情加總）。
- `txo_pcr_oi`（= 賣權 ÷ 買權未平倉，adapter 算的）和 `txo_pc_oi_ratio_pct`（公布值）是互推，不算證據，沒有寫斷言。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（PR #88，未部署共享 DB）：本機 pgserver 試跑，`pop.raw_taifex_derivatives` 載入分支 API（port 5003）2024-12 的 22 天回應（加上 Q117 的七天與國定假日 2025-01-29 的 NULL 列，共 29 列），`taifex_derivatives_daily` 用分支的 SQL 建立；決策 SQL 22 列（偏多 12-03、12-23；偏空 12-18、12-20）；C1–C7 全部 0 違規，C2 可比對 22、C3 3、C4 1、C5 22。golden：TAIFEX pcRatio、futContractsDate 網頁，2026-12-20 查詢 |
| 2026-12-20 | PASS（7／7） | [r127](../runs/2026-12-20_Q116_r127.md) | 第一次執行（第 127 輪）：部署 PR #88 時修 I049；三大法人窗口補爬已涵蓋 2024-12（crawl_card 補 0）；C2 可比對 22；12-03、12-23 偏多，12-18、12-20 偏空 |
