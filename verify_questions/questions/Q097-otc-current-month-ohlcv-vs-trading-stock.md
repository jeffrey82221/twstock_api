---
id: Q097
title: 環球晶、世界、穩懋（上櫃）12 月第一週（11-30 收盤 → 12-04 收盤）漲超過 3% 嗎？上櫃當月日 K（TPEx dailyQuotes 日檔路徑）對得上櫃買中心個股日成交資訊（tradingStock）嗎？每天的漲跌接得上前一個交易日收盤（跨歷史表與當月表）嗎？價格欄位內部合理嗎？
strategy: technical          # §5.1 技術／短線動能
status: passing
stocks: ["6488", "5347", "3105"]
window: {since: 2026-11-30, until: 2026-12-04}
pop_tables: [ohlcv_daily_current, ohlcv_daily]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    order_by: ["trade_date"]
    since: 2026-11-30
    until: 2026-12-04
    budget: 15               # 5 個交易日 × 3 檔；/api/ohlcv 單日 → TPEx dailyQuotes 全市場日檔（磁碟快取跨股共用，上游約 5 次）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    order_by: ["month_start_date"]
    since: 2026-11-01
    until: 2026-11-01
    budget: 3                # TPEx tradingStock 單股單月（11-30 基準收盤）
issues: [I058]
last_run: 2026-12-06
---

## 決策情境
決策時點 T = 2026-12-04 收盤後（只用 `trade_date ≤ T`）。12-04 收盤 ÷ 11-30 收盤 − 1 > 3% → 「短線轉強」，列入觀察；< −3% → 「短線轉弱」；其餘不動作。

**品質目的**：上櫃的當月日 K 來自 TPEx dailyQuotes（全市場日檔，`/api/ohlcv` 單日路徑），歷史月份來自 tradingStock（個股月檔，I042 修過首日星號）。[Q096](Q096-current-month-ohlcv-vs-stock-day.md) 驗上市（MI_INDEX vs STOCK_DAY）；這題驗上櫃，golden 是管線外直接下載的 tradingStock（另一張報表）。C2 用「漲跌 = 收盤 − 前一交易日收盤」把當月第一天（12-01）接回歷史表的 11-30，跨兩條路徑。

邊界案例：
- 6488 12-01 收 618、漲 56（+9.96%，漲停；最高 = 收盤），12-02 跌 53（−8.58%），波動大。
- tradingStock 的成交量是「張」（千股、四捨五入），dailyQuotes 是股：C1 成交量容差 500 股（同 Q085 C1）。
- 11-30（週一）是 11 月最後一個交易日，在兩張表都有（當月表 seed 回看 7 天）；C2 的 12-01 前一日收盤從任一張表取都應相同（Q096 C2 全表守住）。

## 決策 SQL
```sql
WITH k AS (               -- 歷史表優先、當月表 anti-join 補（db/poc README 查詢契約，I044）
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily
  WHERE stk_code IN ('6488','5347','3105') AND trade_date = DATE '2026-11-30'
  UNION ALL
  SELECT c.stk_code, c.trade_date, c.close FROM pop.ohlcv_daily_current c
  WHERE c.stk_code IN ('6488','5347','3105') AND c.trade_date IN (DATE '2026-11-30', DATE '2026-12-04')
    AND NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily d WHERE d.stk_code = c.stk_code AND d.trade_date = c.trade_date)
)
SELECT s.stk_code, b.close AS close_1130, e.close AS close_1204,
       round(100 * (e.close / NULLIF(b.close, 0) - 1), 2) AS ret_pct,
       CASE WHEN b.close IS NULL OR e.close IS NULL THEN '資料不足'
            WHEN e.close / b.close - 1 > 0.03 THEN '短線轉強（列入觀察）'
            WHEN e.close / b.close - 1 < -0.03 THEN '短線轉弱'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['6488','5347','3105']) AS s(stk_code)
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-11-30') b ON b.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-12-04') e ON e.stk_code = s.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上櫃當月表 12-01～12-04 的開高低收 = TPEx tradingStock（完全相等），成交股數 − 成交張數 × 1000 介於 −500 與當天鉅額交易股數 + 500（張數四捨五入；dailyQuotes 含鉅額、tradingStock 不含，I044 方案 A 改寫）
```sql
-- golden：https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=XXXX&date=2026/12/01&id=&response=json（2026-12-05 下載）
-- block：當天鉅額交易股數，TPEx OpenAPI https://www.tpex.org.tw/openapi/v1/tpex_daily_trading_block（2026-12-05 下載）
WITH g(stk_code, trade_date, lots, block, open, high, low, close) AS (VALUES
  ('6488', DATE '2026-12-01', 8977,  29000, 618.00, 618.00, 584.00, 618.00),
  ('6488', DATE '2026-12-02', 16614,      0, 641.00, 642.00, 560.00, 565.00),
  ('6488', DATE '2026-12-03', 8361,  41000, 570.00, 608.00, 570.00, 602.00),
  ('6488', DATE '2026-12-04', 7300,      0, 629.00, 629.00, 575.00, 578.00),
  ('5347', DATE '2026-12-01', 24614,      0, 126.50, 129.00, 122.50, 126.50),
  ('5347', DATE '2026-12-02', 12827,      0, 130.50, 134.50, 123.00, 124.00),
  ('5347', DATE '2026-12-03', 10617,      0, 124.50, 127.50, 123.50, 127.00),
  ('5347', DATE '2026-12-04', 10926, 547000, 128.50, 129.00, 122.50, 123.50),
  ('3105', DATE '2026-12-01', 27123,      0, 523.00, 537.00, 508.00, 537.00),
  ('3105', DATE '2026-12-02', 51759,      0, 563.00, 590.00, 552.00, 564.00),
  ('3105', DATE '2026-12-03', 54484,      0, 569.00, 612.00, 566.00, 612.00),
  ('3105', DATE '2026-12-04', 35567,      0, 603.00, 612.00, 571.00, 584.00)
)
SELECT g.stk_code, g.trade_date, c.open, g.open, c.high, g.high, c.low, g.low, c.close, g.close, c.volume, g.lots * 1000 AS golden_shares, g.block
FROM g JOIN pop.ohlcv_daily_current c ON c.stk_code = g.stk_code AND c.trade_date = g.trade_date
WHERE c.open IS DISTINCT FROM g.open OR c.high IS DISTINCT FROM g.high OR c.low IS DISTINCT FROM g.low
   OR c.close IS DISTINCT FROM g.close OR c.volume IS NULL
   OR c.volume - g.lots * 1000 < -500 OR c.volume - g.lots * 1000 > g.block + 500
```

可比對列數：
```sql
SELECT count(*) FROM pop.ohlcv_daily_current
WHERE stk_code IN ('6488','5347','3105') AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-04'
```

### C2 temporal — 當月表每天的漲跌 = 當日收盤 − 前一個交易日收盤（前一日可以在歷史表或當月表；誤差 0.005；全表當月表，該股有「市場前一交易日」那一列的才比）
2026-12-21 改寫（[I058](../issues/I058-first-week-cards-bound-to-moving-seed-window.md)；原版用 `trade_date − prev_date ≤ 4`）：當月表不一定連續爬（2886 只從 12-04 爬起），原版把 11-30 當成 12-04 的前一日、誤報 FAIL 1。改成前一日必須等於兩張表所有股票交易日曆裡、早於該日的最大日期。
```sql
WITH allk AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily WHERE close IS NOT NULL
  UNION
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily_current WHERE close IS NOT NULL
), cal AS (SELECT DISTINCT trade_date FROM allk), prev AS (
  SELECT c.stk_code, c.trade_date, c.close, c.change,
         (SELECT max(cal.trade_date) FROM cal WHERE cal.trade_date < c.trade_date) AS mkt_prev,
         (SELECT a.close FROM allk a WHERE a.stk_code = c.stk_code AND a.trade_date < c.trade_date
          ORDER BY a.trade_date DESC LIMIT 1) AS prev_close,
         (SELECT max(a.trade_date) FROM allk a WHERE a.stk_code = c.stk_code AND a.trade_date < c.trade_date) AS prev_date
  FROM pop.ohlcv_daily_current c
  WHERE c.close IS NOT NULL AND c.change IS NOT NULL
)
SELECT stk_code, trade_date, close, change, prev_date, prev_close
FROM prev
WHERE prev_close IS NOT NULL AND prev_date = mkt_prev AND abs(change - (close - prev_close)) > 0.005
```

### C3 completeness — 3 檔在 11-30～12-04 的 5 個交易日都拿得到：12-01～12-04 在當月表、11-30 在歷史表
2026-12-21 改寫（[I058](../issues/I058-first-week-cards-bound-to-moving-seed-window.md)；原版要求 11-30 也在當月表）：`ohlcv_current_day_list` 的起點是「當月 1 號與 7 天前較早者」，12 月第二週起已不含 11-30，重建前 insert 的 11-30 當月列在 2026-12-20 清空、補不回來。原意（5 個交易日都拿得到、當月第一天接得上歷史表）改成「12-01 ～ 12-04 在當月表、11-30 在歷史表」。
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS trade_date
  FROM unnest(ARRAY['6488','5347','3105']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-11-30', DATE '2026-12-04', INTERVAL '1 day') AS d
)
SELECT e.stk_code, e.trade_date, c.close AS current_close, d.close AS monthly_close
FROM e
LEFT JOIN pop.ohlcv_daily_current c ON c.stk_code = e.stk_code AND c.trade_date = e.trade_date
LEFT JOIN pop.ohlcv_daily d ON d.stk_code = e.stk_code AND d.trade_date = e.trade_date
WHERE (e.trade_date >= DATE '2026-12-01' AND c.close IS NULL) OR (e.trade_date = DATE '2026-11-30' AND d.close IS NULL)
```

### C4 validity — 當月表價格欄位內部合理：最低 ≤ 開、收 ≤ 最高，價格 > 0，成交量 ≥ 0（全表，有成交的列）
```sql
SELECT stk_code, trade_date, open, high, low, close, volume
FROM pop.ohlcv_daily_current
WHERE close IS NOT NULL
  AND (low > least(open, close) OR high < greatest(open, close) OR low <= 0 OR volume < 0)
```

## 已知限制
- golden 只有 3 檔 × 4 天；成交量因張數捨入只能驗到 500 股。
- tradingStock 的成交張數**不含鉅額交易**，dailyQuotes 的成交股數含（[I044](../issues/I044-otc-volume-definition-differs-between-paths.md)，方案 A 揭露）：C1 的成交量容差加上當天鉅額交易股數（golden `block` 欄）。上櫃成交量序列在月份交界換口徑（上月不含鉅額、當月含），用這兩張表算量能指標（例：5 日均量）的題目要寫進已知限制。
- dailyQuotes 與 tradingStock 都是 TPEx 發布，數字同源；抓得到的是兩條 adapter 的解析、單位、欄位對應錯。
- C2 只在前一筆日 K 存在時判斷；前一筆和當天之間若缺了交易日（缺列），差距會被誤判成漲跌錯，所以只比「前一筆距今 ≤ 4 天」的列（週末＋1 天假日）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 95 輪）：SQL 都可執行、沒有 WARN；三檔當月表還沒爬：C1 可比對 0（INCONCLUSIVE）、C3 FAIL 15；C2 全表當月表 15 列有前一日（上市 3 檔＋Q096 試跑前已在庫的列）0 違規；C4 全表 0 違規；dry-run 當月 15、月檔 2（6488 11 月已在庫）；golden tradingStock 202612 2026-12-05 下載。第一版 C2 留了一個不存在的函式（`c_gap_ok`），試跑前改成 `trade_date - prev_date <= 4` |
| 2026-12-05 | FAIL（C1） | [run](../runs/2026-12-05_Q097_r100.md) | 第一次執行（第 100 輪）：補爬當月 15、月檔 2 列；C1 開高低收 12／12 相等，成交量 3 列差 = 當天 TPEx 鉅額交易股數（dailyQuotes 含、tradingStock 不含）→ 開 [I044](../issues/I044-otc-volume-definition-differs-between-paths.md)；C2–C4 PASS；3105 轉強、5347 轉弱 |
| 2026-12-06 | PASS 4／4 | [run](../runs/2026-12-06_Q097_r105.md) | 修復同步 I044（第 105 輪）：C1 依方案 A 改寫（成交量容差加當天鉅額交易股數，使用者 `aa76659`），golden `block` 對 TPEx `tpex_daily_trading_block` 核對相符；failing → passing；I044 closed |
| 2026-12-21 | FAIL 2／4 | [r142](../runs/2026-12-21_Q097_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 5 列 |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q097_r143.md) | 修復同步（§11.0 第 6 條）：I058 修後（`370c698`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
