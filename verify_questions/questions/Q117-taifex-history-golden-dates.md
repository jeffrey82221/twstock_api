---
id: Q117
title: 1998 到 2026 年七個交易日（含 2008、2015、2020 三次大跌日），台指期近月跌幅超過 5% 時選擇權未平倉 Put/Call 比是不是都高於 100%？這七天的近月契約、OHLC、結算價、成交量、未平倉、盤後量、Put/Call 比和外資淨未平倉對得上期交所網頁，TXO 上市前沒有選擇權資料、法人資料只在三年窗口內有值，近月契約從不早於資料日的月份嗎？
strategy: market             # §5.1 市場（擇時；準確性 golden 跨 1998–2026）
status: passing
stocks: []
window: {since: 1998-07-21, until: 2026-12-18}
pop_tables: [taifex_derivatives_daily]
crawl:
  - seed: taifex_derivatives_day_list
    filters: {trade_date: ["1998-07-21", "2002-01-02", "2008-10-08", "2015-08-24", "2020-03-19", "2024-12-02", "2026-12-18"]}
    budget: 7                # 每列打 TAIFEX 最多 5 個月份檔（選擇權一個月約 13MB、7 秒）
issues: []
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 各交易日收盤後。台指期近月單日跌幅 > 5%（`tx_change / (tx_close − tx_change)`）且臺指選擇權未平倉 Put/Call 比 > 100% → 「恐慌、賣權堆高」，列入逆勢分批觀察；跌幅 > 5% 但 PCR ≤ 100% → 「下跌未見避險」，不接；其餘不動作。回測這條規則要用二十多年的歷史，所以早年資料的準確性和邊界（TX 1998-07-21 上市、TXO 2001-12-24 上市、盤後交易 2017-05-15 起、三大法人只給三年）都要對。

**品質目的**：`taifex_derivatives_daily` 是新表（PR #88）。[Q116](Q116-taifex-txo-pcr-oi-dec2024.md) 驗一個月內的完整性與跨來源；這題用七個跨年代的日期驗準確性與資料起點：
1. 近月契約與行情：對 TAIFEX「期貨每日交易行情查詢」（futDailyMarketReport，TX，一般＋盤後）。
2. Put/Call 比：對「臺指選擇權 Put/Call 比」網頁；2026-12-18 是週五週選 202612F3 的最後結算日，TAIFEX 公布的未平倉不含它（adapter 曾經算錯成 0.5612，PR #88 第二個 commit 修正）。
3. 外資淨未平倉：對「三大法人－區分各期貨契約」（futContractsDate，TXF）。

golden（全部 2026-12-20 從 https://www.taifex.com.tw/cht/3/ 查詢）：

| 日期 | 近月 | 開 / 高 / 低 / 收 | 漲跌 | 結算價 | 一般時段量 | 盤後量 | 未平倉 | PCR 未平倉% | 外資淨未平倉 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1998-07-21 | 199809 | 8131 / 8131 / 8036 / 8045 | - | 8045 | 208 | 0 | 137 | （TXO 未上市） | （窗口外） |
| 2002-01-02 | 200201 | 5559 / 5666 / 5475 / 5585 | −13 | 5585 | 17,435 | 0 | 9,262 | 68.89 | （窗口外） |
| 2008-10-08 | 200810 | 5249 / 5345 / 5065 / 5112 | −330 | 5116 | 106,404 | 0 | 58,799 | 36.59 | （窗口外） |
| 2015-08-24 | 201509 | 7609 / 7676 / 7010 / 7340 | −404 | 7345 | 364,785 | 0 | 62,046 | 50.17 | （窗口外） |
| 2020-03-19 | 202004 | 8820 / 8872 / 8268 / 8353 | −566 | 8356 | 307,231 | 164,159 | 104,495 | 138.09 | （窗口外） |
| 2024-12-02 | 202412 | 22530 / 22828 / 22498 / 22827 | +520 | 22822 | 61,921 | 55,241 | 78,718 | 106.64 | −37,509 |
| 2026-12-18 | 202701 | 39500 / 39667 / 38400 / 38757 | +220 | 38729 | 71,265 | 39,465 | 123,886 | 38.01 | −104,631 |

2026-12-18 的 PCR 網頁列：賣權未平倉 30,645、買權 80,626。2026-12-18 的近月是 202701，因為 202612 已在 12-16（第 3 個週三）結算。

## 決策 SQL
```sql
WITH expected(trade_date) AS (VALUES
  (DATE '1998-07-21'), (DATE '2002-01-02'), (DATE '2008-10-08'), (DATE '2015-08-24'),
  (DATE '2020-03-19'), (DATE '2024-12-02'), (DATE '2026-12-18'))
SELECT e.trade_date, t.tx_contract_month, t.tx_close, t.tx_change,
       round(100.0 * t.tx_change / NULLIF(t.tx_close - t.tx_change, 0), 2) AS tx_change_pct,
       t.txo_pc_oi_ratio_pct, t.foreign_tx_net_oi,
       CASE WHEN t.data_date IS NULL OR t.tx_change IS NULL THEN '資料不足'
            WHEN t.tx_change / NULLIF(t.tx_close - t.tx_change, 0) < -0.05 AND t.txo_pc_oi_ratio_pct > 100 THEN '恐慌、賣權堆高'
            WHEN t.tx_change / NULLIF(t.tx_close - t.tx_change, 0) < -0.05 THEN '下跌未見避險'
            ELSE '不動作' END AS signal
FROM expected e
LEFT JOIN pop.taifex_derivatives_daily t ON t.trade_date = e.trade_date
ORDER BY e.trade_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 七天的近月契約、OHLC、結算價、一般時段量、未平倉 = futDailyMarketReport
```sql
WITH g(trade_date, cm, o, h, l, c, settle, vol, oi) AS (VALUES
  (DATE '1998-07-21', '199809', 8131, 8131, 8036, 8045, 8045, 208, 137),
  (DATE '2002-01-02', '200201', 5559, 5666, 5475, 5585, 5585, 17435, 9262),
  (DATE '2008-10-08', '200810', 5249, 5345, 5065, 5112, 5116, 106404, 58799),
  (DATE '2015-08-24', '201509', 7609, 7676, 7010, 7340, 7345, 364785, 62046),
  (DATE '2020-03-19', '202004', 8820, 8872, 8268, 8353, 8356, 307231, 104495),
  (DATE '2024-12-02', '202412', 22530, 22828, 22498, 22827, 22822, 61921, 78718),
  (DATE '2026-12-18', '202701', 39500, 39667, 38400, 38757, 38729, 71265, 123886))
SELECT g.trade_date, t.tx_contract_month, g.cm, t.tx_open, t.tx_high, t.tx_low, t.tx_close,
       t.tx_settlement_price, g.settle, t.tx_volume, g.vol, t.tx_open_interest, g.oi
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.tx_contract_month IS DISTINCT FROM g.cm
   OR t.tx_open IS DISTINCT FROM g.o::NUMERIC OR t.tx_high IS DISTINCT FROM g.h::NUMERIC
   OR t.tx_low IS DISTINCT FROM g.l::NUMERIC OR t.tx_close IS DISTINCT FROM g.c::NUMERIC
   OR t.tx_settlement_price IS DISTINCT FROM g.settle::NUMERIC
   OR t.tx_volume IS DISTINCT FROM g.vol::NUMERIC OR t.tx_open_interest IS DISTINCT FROM g.oi::NUMERIC
```
可比對列數（預期 7）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '1998-07-21', DATE '2002-01-02', DATE '2008-10-08', DATE '2015-08-24',
                     DATE '2020-03-19', DATE '2024-12-02', DATE '2026-12-18')
  AND tx_settlement_price IS NOT NULL
```

### C2 accuracy — 盤後時段量 = futDailyMarketReport（2017-05-15 前沒有盤後，網頁為 0，管線為 NULL）
```sql
WITH g(trade_date, ah) AS (VALUES
  (DATE '1998-07-21', 0), (DATE '2002-01-02', 0), (DATE '2008-10-08', 0), (DATE '2015-08-24', 0),
  (DATE '2020-03-19', 164159), (DATE '2024-12-02', 55241), (DATE '2026-12-18', 39465))
SELECT g.trade_date, t.tx_after_hours_volume, g.ah
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.data_date IS NOT NULL AND COALESCE(t.tx_after_hours_volume, 0) <> g.ah
```
可比對列數（預期 7）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '1998-07-21', DATE '2002-01-02', DATE '2008-10-08', DATE '2015-08-24',
                     DATE '2020-03-19', DATE '2024-12-02', DATE '2026-12-18')
  AND data_date IS NOT NULL
```

### C3 accuracy — 六天的 Put/Call 未平倉比率 = pcRatio 網頁（含 2026-12-18 週五週選結算日的未平倉量）
```sql
WITH g(trade_date, pct) AS (VALUES
  (DATE '2002-01-02', 68.89), (DATE '2008-10-08', 36.59), (DATE '2015-08-24', 50.17),
  (DATE '2020-03-19', 138.09), (DATE '2024-12-02', 106.64), (DATE '2026-12-18', 38.01))
SELECT g.trade_date, t.txo_pc_oi_ratio_pct, g.pct, t.txo_put_open_interest, t.txo_call_open_interest
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.txo_pc_oi_ratio_pct IS DISTINCT FROM g.pct
   OR (g.trade_date = DATE '2026-12-18'
       AND (t.txo_put_open_interest IS DISTINCT FROM 30645 OR t.txo_call_open_interest IS DISTINCT FROM 80626))
```
可比對列數（預期 6）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '2002-01-02', DATE '2008-10-08', DATE '2015-08-24',
                     DATE '2020-03-19', DATE '2024-12-02', DATE '2026-12-18')
  AND txo_pc_oi_ratio_pct IS NOT NULL
```

### C4 cross-source — 全表：選擇權行情表（optDataDown，扣當天結算的契約）的買賣權未平倉 = Put/Call 比公布值（pcRatioDown）

**例外（第 128 輪全歷史回補後更正，L7）**：2002 ～ 2026 共 932 個結算日裡，916 天 TAIFEX 的 Put/Call 未平倉不含當天結算的契約（adapter 的規則），16 天含（2009 ～ 2011 的 12 個雙月月選結算日、2013 年 4 個第五週週選 `W5` 結算日；2014 起的 W5 都不含）。這 16 天要等於「扣掉的 + 當天結算的」，其餘每天要完全相等；兩種都不符的 0 天。
```sql
WITH incl(trade_date) AS (VALUES  -- TAIFEX 公布值含當天結算契約的 16 天（第 128 輪全歷史回補後查出，L7）
  (DATE '2009-02-18'), (DATE '2009-04-15'), (DATE '2009-06-17'), (DATE '2009-08-19'), (DATE '2009-10-21'),
  (DATE '2010-02-22'), (DATE '2010-06-17'), (DATE '2010-10-20'),
  (DATE '2011-02-16'), (DATE '2011-06-15'), (DATE '2011-08-17'), (DATE '2011-10-19'),
  (DATE '2013-01-30'), (DATE '2013-05-29'), (DATE '2013-07-31'), (DATE '2013-10-30')),
q AS (
  SELECT t.trade_date, t.txo_quotes_put_open_interest, t.txo_put_open_interest,
         t.txo_quotes_call_open_interest, t.txo_call_open_interest,
         (r.taifex_derivatives->'options'->>'quotes_expiring_put_open_interest')::NUMERIC AS exp_put,
         (r.taifex_derivatives->'options'->>'quotes_expiring_call_open_interest')::NUMERIC AS exp_call,
         t.trade_date IN (SELECT trade_date FROM incl) AS settled_included
  FROM pop.taifex_derivatives_daily t
  JOIN pop.raw_taifex_derivatives r USING (trade_date)
  WHERE t.txo_quotes_put_open_interest IS NOT NULL AND t.txo_put_open_interest IS NOT NULL)
SELECT trade_date, settled_included, txo_quotes_put_open_interest, exp_put, txo_put_open_interest,
       txo_quotes_call_open_interest, exp_call, txo_call_open_interest
FROM q
WHERE CASE WHEN settled_included
           THEN txo_quotes_put_open_interest + exp_put <> txo_put_open_interest
             OR txo_quotes_call_open_interest + exp_call <> txo_call_open_interest
           ELSE txo_quotes_put_open_interest <> txo_put_open_interest
             OR txo_quotes_call_open_interest <> txo_call_open_interest END
```
可比對列數（七天中預期 6；1998-07-21 TXO 還沒上市）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '1998-07-21', DATE '2002-01-02', DATE '2008-10-08', DATE '2015-08-24',
                     DATE '2020-03-19', DATE '2024-12-02', DATE '2026-12-18')
  AND txo_quotes_put_open_interest IS NOT NULL AND txo_put_open_interest IS NOT NULL
```

### C5 accuracy — 外資台指期淨未平倉 = futContractsDate 網頁（只有三年窗口內的兩天）
```sql
WITH g(trade_date, net_oi) AS (VALUES (DATE '2024-12-02', -37509), (DATE '2026-12-18', -104631))
SELECT g.trade_date, t.institutional_status, t.foreign_tx_net_oi, g.net_oi
FROM g JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE t.foreign_tx_net_oi IS DISTINCT FROM g.net_oi
```
可比對列數（預期 2）：
```sql
SELECT count(*) FROM pop.taifex_derivatives_daily
WHERE trade_date IN (DATE '2024-12-02', DATE '2026-12-18') AND foreign_tx_net_oi IS NOT NULL
```

### C6 completeness — 資料起點：TXO 上市（2001-12-24）前選擇權欄位全空、之後有值；法人欄位只在 `institutional_status = 'ok'` 時有值
```sql
SELECT trade_date, data_date, txo_pc_oi_ratio_pct, txo_quotes_put_open_interest,
       institutional_status, foreign_tx_net_oi
FROM pop.taifex_derivatives_daily
WHERE data_date IS NOT NULL
  AND ((data_date < DATE '2001-12-24' AND (txo_pc_oi_ratio_pct IS NOT NULL OR txo_quotes_put_open_interest IS NOT NULL))
       OR (data_date >= DATE '2001-12-24' AND (txo_pc_oi_ratio_pct IS NULL OR txo_quotes_put_open_interest IS NULL))
       OR (institutional_status = 'ok') <> (foreign_tx_net_oi IS NOT NULL))
```

### C7 point-in-time — 全表：近月契約不早於資料日的月份、資料日不晚於 `as_of`
到期當天（月選第 3 個週三）近月還是當月契約；之後就換到次月。拿已到期的契約當近月，代表混進了結算後的資料。
```sql
SELECT trade_date, as_of, data_date, tx_contract_month
FROM pop.taifex_derivatives_daily
WHERE data_date IS NOT NULL
  AND (tx_contract_month < to_char(data_date, 'YYYYMM') OR data_date > as_of)
```

## 已知限制
- TAIFEX 歷史上有 16 個結算日的公布未平倉含當天結算的契約（見 C4）；`txo_pcr_oi`（本服務算的）在這 16 天與 TAIFEX 公布的比率不同，用公布值 `txo_pc_oi_ratio_pct` 不受影響。
- golden 與管線的下載檔（futDataDown、pcRatioDown、futContractsDateDown）是 TAIFEX 同一份公布資料的不同出口（網頁 vs CSV），驗的是 adapter 的解析、近月挑選與欄位對應，不是 TAIFEX 自己的計算。獨立的跨來源是 C4（逐序列行情加總，含到期契約排除規則）。
- 三大法人只有「交易日前三年」查得到：2024-12-02 要在 2027-12-02 前爬進 `pop`；之後 C5 只剩 2026-12-18 一列（可比對 1，PASS 要追少掉的那天）。
- `institutional_status` 是爬的當下相對三年窗口的狀態，不是資料本身的屬性；C6 只驗它與法人欄位一致。
- 漲跌：1998-07-21 是 TX 上市第一天，網頁漲跌為「-」，管線為 NULL，決策 SQL 回「資料不足」是預期行為。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（PR #88，未部署共享 DB）：本機 pgserver 試跑，`pop.raw_taifex_derivatives` 載入分支 API（port 5003）七天的回應（另加國定假日 2025-01-29 的 404 → NULL 列，驗全表斷言不受全欄 NULL 影響），`taifex_derivatives_daily` 用分支的 SQL 建立；決策 SQL 7 列（2020-03-19 恐慌、賣權堆高；2008-10-08、2015-08-24 下跌未見避險；1998-07-21 資料不足）；C1–C7 全部 0 違規，可比對 C1 7、C2 7、C3 6、C4 6、C5 2。golden：TAIFEX futDailyMarketReport、pcRatio、futContractsDate 網頁，2026-12-20 查詢 |
| 2026-12-20 | PASS（7／7） | [r128](../runs/2026-12-20_Q117_r128.md) | 第一次執行（第 128 輪）：補爬 5 列（0.1 s，月份檔已快取）；C4 全表 727 個交易日 0 違規；2008-10-08、2015-08-24 下跌未見避險，2020-03-19 恐慌 |
| 2026-12-21 | PASS（7／7，卡片更正後） | [r128](../runs/2026-12-20_Q117_r128.md) | 全歷史回補後重跑：C4 全表 6,129 天第一次 FAIL 16（TAIFEX 2009 ～ 2011 雙月月選、2013 W5 的公布未平倉含當天結算契約，L7）→ C4 列出 16 天、要等於含結算的值；7／7 |
