---
id: Q103
title: 日月光（2311）股東在 2018-04-30 以 1 股換 0.5 股日月光投控（3711）、矽品（2325）股東拿現金 51.2 元，兩邊相對最後交易日（04-17）的報酬各是多少？舊代號停在最後交易日、3711 從上市日開始、3711 首日價格落在「2311 最後收盤 ÷ 0.5」的漲跌停內、價量對得上證交所 MI_INDEX 嗎？
strategy: event              # §5.1 事件（合併下市、非 1 比 1 換股）
status: passing
stocks: ["2311", "2325", "3711"]
window: {since: 2018-01-05, until: 2018-04-30}
pop_tables: [ohlcv_daily, company_valuation, delisted_company_list, company_basic_info_list]
crawl:                       # 2311、2325 的母體來自 delisted_company_list（2018-04-30 終止上市）、3711 來自 company_basic_info_list
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2311", "2325", "3711"]}
    order_by: ["month_start_date"]
    since: 2018-04-01
    until: 2018-04-01
    budget: 3                # TWSE STOCK_DAY 單股單月 × 3
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2311", "2325"]}
    order_by: ["valuation_date"]
    since: 2018-01-05
    until: 2018-05-05
    budget: 8                # 2018-01-05 ～ 04-05 × 2 檔（BWIBBU_d 日檔跨股共用，上游 4 次）
issues: []
last_run: 2026-12-20
---

## 決策情境
回測：2018-04-17（兩檔最後交易日）收盤持有日月光或矽品。日月光股東 2018-04-30 每股換 0.5 股 3711，報酬 = 0.5 × 3711 首日收盤 ÷ 2311 最後收盤 − 1；矽品股東每股拿現金 51.2 元，報酬 = 51.2 ÷ 2325 最後收盤 − 1。報酬 < −5% → 「換股事件負面」，回測時記為事件虧損；否則不動作。

**品質目的**：[Q085](Q085-otc-holding-company-code-change.md) 驗過上櫃 1 比 1 換代號（5371 → 3718），已知限制寫「換股比例不是 1 比 1 的案例 C4 要乘比例」。這題是上市、比例 0.5、而且在已下市公司母體的起點附近（I034 方案 A：市場資料的已下市公司從 2017-05 起）：
1. 3711 首日在 TWSE STOCK_DAY／MI_INDEX 的漲跌欄是 `X0.00`（沒有可比的前一日），管線存成 NULL，所以 Q085 C4 的「收盤 − 漲跌 = 參考價」用不上。改用換股比例推參考價：2311 最後收盤 44.50 ÷ 0.5 = 89.00，首日開盤與最低 80.10 = 89.00 × 0.9，正好是跌停。
2. 合併下市的兩檔要在 2018-01 ～ 04 每個取樣日都有估值（倖存者偏差），下市後沒有。

邊界案例（2026-12-20 取得）：
- 證交所 STOCK_DAY 2018-04：2311、2325 最後一筆都是 04-17；3711 第一筆 04-30，漲跌 `X0.00`。
- 證交所 ISIN（`isin.twse.com.tw/isin/C_public.jsp?strMode=2`）：3711 上市日 2018/04/30。
- 矽品是現金收購（51.2 元），不是換股：沒有新代號可以接，報酬只能用現金對價算；最後幾天 2325 收盤 50.90 ～ 51.00，貼著收購價（價差套利）。

## 決策 SQL
```sql
WITH k AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily
  WHERE (stk_code, trade_date) IN (('2311', DATE '2018-04-17'), ('2325', DATE '2018-04-17'), ('3711', DATE '2018-04-30'))
), r AS (
  SELECT '2311 → 0.5 × 3711' AS holder,
         (SELECT close FROM k WHERE stk_code = '2311') AS last_close,
         0.5 * (SELECT close FROM k WHERE stk_code = '3711') AS value_after
  UNION ALL
  SELECT '2325 → 現金 51.2', (SELECT close FROM k WHERE stk_code = '2325'), 51.2
)
SELECT holder, last_close, value_after, round(100 * (value_after / last_close - 1), 2) AS ret_pct,
       CASE WHEN last_close IS NULL OR value_after IS NULL THEN '資料不足'
            WHEN value_after < 0.95 * last_close THEN '換股事件負面' ELSE '不動作' END AS signal
FROM r
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2311、2325 最後交易日與 3711 首日的開高低收、成交股數 = 證交所 MI_INDEX（全市場每日收盤行情）
golden：`https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=20180417&type=ALLBUT0999&response=json` 與 `date=20180430`（2026-12-20 下載）。管線的歷史日 K 走單股單月 STOCK_DAY（`app/ohlcv_source.py`），MI_INDEX 是同一份統計的另一個介面（README §7.1 accuracy 第 1 類、Q078）。上市兩邊都是精確股數，成交股數要完全相等。
```sql
WITH golden(stk_code, d, open, high, low, close, volume) AS (VALUES
  ('2311', DATE '2018-04-17', 45.90, 46.10, 44.15, 44.50, 86190585::bigint),
  ('2325', DATE '2018-04-17', 50.90, 51.10, 50.90, 51.00, 28090566::bigint),
  ('3711', DATE '2018-04-30', 80.10, 84.60, 80.10, 80.30, 38764382::bigint)
)
SELECT g.stk_code, g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS twse_close, g.volume AS twse_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE (stk_code, trade_date) IN (('2311', DATE '2018-04-17'), ('2325', DATE '2018-04-17'), ('3711', DATE '2018-04-30'))
```

### C2 completeness — 2311、2325 在 2018-01-05 ～ 04-05 每個取樣日都有 PBR；日 K 最後一筆正好是最後交易日 04-17；3711 日 K 第一筆是上市日 04-30（對 ISIN）
期待集合從證交所公布的日期推（Q075 C2、Q085 C3、C6 的上市版）。3711 上市日 golden 取自 ISIN（2026-12-20）。
```sql
WITH e AS (SELECT s.stk_code, g::date AS as_of
           FROM unnest(ARRAY['2311','2325']) AS s(stk_code)
           CROSS JOIN generate_series(DATE '2018-01-05', DATE '2018-04-05', INTERVAL '1 month') g)
SELECT e.stk_code || ' 估值' AS what, e.as_of::text AS key FROM e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.pbr IS NULL
UNION ALL
SELECT s.stk_code || ' 日 K 最後一筆', coalesce(max(o.trade_date)::text, 'none')
FROM unnest(ARRAY['2311','2325']) AS s(stk_code) LEFT JOIN pop.ohlcv_daily o ON o.stk_code = s.stk_code
GROUP BY s.stk_code HAVING max(o.trade_date) IS DISTINCT FROM DATE '2018-04-17'
UNION ALL
SELECT '3711 日 K 第一筆', coalesce(min(trade_date)::text, 'none') FROM pop.ohlcv_daily WHERE stk_code = '3711'
HAVING min(trade_date) IS DISTINCT FROM DATE '2018-04-30'
```

### C3 reasonableness — 3711 首日的開高低收都落在「2311 最後收盤 ÷ 0.5」的 ±10% 漲跌停內，而且首日漲跌是 NULL（X 標記）
參考價 = 44.50 ÷ 0.5 = 89.00，漲跌停 80.10 ～ 97.90。兩個代號、兩個月份的 STOCK_DAY 頁面各自解析，價格接不上代表其中一邊錯，或比例不是 0.5（回測要調整）。漲跌是 NULL 才對：上游 `X0.00`，存成 0 就是 I043 的失效模式。
```sql
SELECT n.open, n.high, n.low, n.close, n.change, o.close / 0.5 AS ref_from_ratio
FROM pop.ohlcv_daily n
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = '2311' AND o.trade_date = DATE '2018-04-17'
WHERE n.stk_code = '3711' AND n.trade_date = DATE '2018-04-30'
  AND (o.close IS NULL OR n.change IS NOT NULL
       OR least(n.open, n.high, n.low, n.close) < round(o.close / 0.5 * 0.9, 2) - 0.001
       OR greatest(n.open, n.high, n.low, n.close) > round(o.close / 0.5 * 1.1, 2) + 0.001)
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.ohlcv_daily n JOIN pop.ohlcv_daily o ON o.stk_code = '2311' AND o.trade_date = DATE '2018-04-17'
WHERE n.stk_code = '3711' AND n.trade_date = DATE '2018-04-30'
```

### C4 point-in-time — 3711 在上市日以前沒有日 K 與估值；2311、2325 在 04-17 以後沒有日 K、終止上市日（04-30）以後沒有估值
新代號被回填舊代號的歷史、或舊代號在停止買賣期間有列，回測會在不能交易的日子交易（Q085 C5 的上市版）。
```sql
SELECT 'ohlcv' AS t, stk_code, trade_date AS d FROM pop.ohlcv_daily
WHERE (stk_code = '3711' AND trade_date < DATE '2018-04-30') OR (stk_code IN ('2311','2325') AND trade_date > DATE '2018-04-17')
UNION ALL
SELECT 'valuation', stk_code, as_of FROM pop.company_valuation
WHERE (stk_code = '3711' AND (as_of < DATE '2018-04-30' OR data_date < DATE '2018-04-30'))
   OR (stk_code IN ('2311','2325') AND (as_of >= DATE '2018-04-30' OR data_date > DATE '2018-04-17'))
```

## 已知限制
- 矽品是現金收購，報酬用收購價 51.2 元（公開收購／合併對價）計算，寫死在決策 SQL；DB 沒有收購對價的欄位。
- 只看換股首日；3711 之後的走勢、2311 停止買賣期間（04-18 ～ 04-27）的機會成本不在本題。
- 參考價由比例推得，沒有證交所公告的 3711 首日參考價可直接對照（漲跌欄 `X`），C3 只驗價格落在漲跌停內。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 107 輪）：SQL 都可執行、沒有 WARN §5.2；還沒爬：C1 可比對 0（INCONCLUSIVE）、C2 FAIL 11、C3 可比對 0、C4 0 違規；dry-run `ohlcv_monthly_list` 2（3711 要等母體）、`company_valuation_monthly_list` 8；golden STOCK_DAY／MI_INDEX／ISIN 2026-12-20 下載 |
| 2026-12-20 | 4／4 PASS | [r110](../runs/2026-12-20_Q103_r110.md) | 第一次執行（第 110 輪）：補爬 11 列；C1 可比對 3、C3 可比對 1；2311 換股報酬 −9.78%（換股事件負面）、2325 現金 +0.39% |
