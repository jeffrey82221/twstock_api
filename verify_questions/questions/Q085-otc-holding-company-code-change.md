---
id: Q085
title: 中光電（5371，上櫃）2026-09-03 以 1 比 1 股份轉換成中光電投控（3718）後，換股首日的報酬是多少？舊代號停在最後交易日、新代號從上櫃日開始、首日參考價接上舊代號的最後收盤、下市日與上櫃日對得上公告嗎？
strategy: event              # §5.1 事件（股份轉換、換代號）
status: passing
stocks: ["5371", "3718"]
window: {since: 2026-01-05, until: 2026-09-30}
pop_tables: [ohlcv_daily, company_valuation, delisted_company_list, company_basic_info_list]
crawl:                       # 5371 的母體來自 delisted_company_list、3718 來自 company_basic_info_list（上櫃日 2026-09-03）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["5371"]}
    order_by: ["month_start_date"]
    since: 2026-08-01
    until: 2026-08-01
    budget: 1                # TPEx tradingStock 單股單月
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["3718"]}
    order_by: ["month_start_date"]
    since: 2026-09-01
    until: 2026-09-01
    budget: 1
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["5371", "3718"]}
    order_by: ["valuation_date"]
    since: 2026-01-05
    until: 2026-09-05
    budget: 9                # 5371 8 個月（01-05 ～ 08-05）＋ 3718 09-05（TPEx peQryDate 日檔跨股共用）
issues: []
last_run: 2026-12-05
---

## 決策情境
回測：持有中光電（5371）的投資人在股份轉換後自動變成中光電投控（3718）股東（1 股換 1 股）。換股首日（2026-09-03）3718 收盤相對 5371 最後交易日（2026-08-21）收盤的報酬 < −5% → 換股事件負面，降低權重；否則不動作。

**換代號是倖存者偏差的另一種樣子**：公司沒有消失，但舊代號下市、新代號從零開始。回測若只看現行清單，會漏掉 2026-09 以前的歷史；若只看舊代號，會以為公司 2026-09 下市了。兩段價格要用「新代號首日參考價 = 舊代號最後收盤」接起來。

邊界案例（中時 wantrich.chinatimes.com/news/20260729900410-420101、永豐金 sinotrade 股市話題「中光電(5371)停止交易？9月3日換成中光電投控(3718)」，2026-12-05 取得）：
- 最後交易日 2026-08-21，08-24 起停止買賣，終止上櫃暨股份轉換基準日 2026-09-03，同日 3718 上櫃。
- 停止買賣 8 個交易日，這段期間兩個代號都沒有成交。
- 3718 首日漲跌 −5.20 元：參考價 83.50 就是 5371 的最後收盤。

## 決策 SQL
```sql
SELECT o.close AS close_5371_last, n.close AS close_3718_first, round(100.0 * (n.close / o.close - 1), 2) AS ret_pct,
       CASE WHEN n.close IS NULL OR o.close IS NULL THEN '資料不足' WHEN n.close < 0.95 * o.close THEN '降低權重' ELSE '不動作' END AS signal
FROM (SELECT 1) one
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = '5371' AND o.trade_date = DATE '2026-08-21'
LEFT JOIN pop.ohlcv_daily n ON n.stk_code = '3718' AND n.trade_date = DATE '2026-09-03'
```
（第 78 輪執行時改成 LEFT JOIN：原本是 inner join，3718 首日缺列時回 0 列，「資料不足」分支永遠不會出現。）

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 5371 最後交易日、3718 首日的開高低收 = 櫃買中心每日收盤行情（dailyQuotes），成交股數誤差 500 股
golden 取自 `tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=2026/08/21&type=EW&response=json`（與 `2026/09/03`），2026-12-05 取得；管線的歷史日 K 走單股單月 `afterTrading/tradingStock`（`app/ohlcv_source.py`），dailyQuotes 只在 7 天內的視窗才用（Q078 C1 的上櫃版）。成交股數容差 500 股：tradingStock 只給成交張數（千股），dailyQuotes 給精確股數（README §7.1 accuracy 第 1 類、Q060；第 78 輪執行時更正，出題時寫成完全相等）。
```sql
WITH golden(stk_code, d, open, high, low, close, volume) AS (VALUES
  ('5371', DATE '2026-08-21', 84.50, 85.00, 83.40, 83.50, 2134870),
  ('3718', DATE '2026-09-03', 85.00, 86.00, 77.20, 78.30, 3493120)
)
SELECT g.stk_code, g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS tpex_close, g.volume AS tpex_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS NULL OR abs(o.volume - g.volume) > 500
```
可比對列數（預期 2）：
```sql
SELECT count(*) FROM pop.ohlcv_daily WHERE (stk_code, trade_date) IN (('5371', DATE '2026-08-21'), ('3718', DATE '2026-09-03'))
```

### C2 accuracy — 5371 的終止上櫃日、3718 的上櫃日 = 公告的 2026-09-03
golden 同上（中時、永豐金）。母體的上下界錯了，seed 就會在停止買賣期間產生取樣日，或漏掉新代號的第一個月（README §7.1 accuracy 第 1 類：主檔）。
```sql
WITH golden(stk_code, kind, d) AS (VALUES ('5371', 'delisting', DATE '2026-09-03'), ('3718', 'listing', DATE '2026-09-03'))
SELECT g.stk_code, g.kind, coalesce(d.delisting_date, b.listing_date) AS db_date, g.d AS announced
FROM golden g
LEFT JOIN pop.delisted_company_list d ON g.kind = 'delisting' AND d.stk_code = g.stk_code
LEFT JOIN pop.company_basic_info_list b ON g.kind = 'listing' AND b.stk_code = g.stk_code
WHERE coalesce(d.delisting_date, b.listing_date) IS DISTINCT FROM g.d
```
可比對列數（預期 2）：
```sql
SELECT (SELECT count(*) FROM pop.delisted_company_list WHERE stk_code = '5371') + (SELECT count(*) FROM pop.company_basic_info_list WHERE stk_code = '3718')
```

### C3 completeness — 5371 2026-01-05 ～ 08-05 每個取樣日都有 PBR，日 K 最後一筆正好是最後交易日 08-21
期待集合從公告的最後交易日推（Q075 C2、Q078 C2 的上櫃版）。
```sql
WITH e AS (SELECT g::date AS as_of FROM generate_series(DATE '2026-01-05', DATE '2026-08-21', INTERVAL '1 month') g)
SELECT '5371 估值' AS what, e.as_of::text AS key FROM e
LEFT JOIN pop.company_valuation v ON v.stk_code = '5371' AND v.as_of = e.as_of
WHERE v.pbr IS NULL
UNION ALL
SELECT '5371 日 K 最後一筆', coalesce(max(trade_date)::text, 'none') FROM pop.ohlcv_daily WHERE stk_code = '5371'
HAVING max(trade_date) IS DISTINCT FROM DATE '2026-08-21'
```

### C4 internal — 3718 首日的參考價（收盤 − 漲跌）= 5371 最後交易日收盤（1 比 1 換股，價格接得上）
兩個代號、兩個月份的 tradingStock 頁面各自解析；`change` 是上游給的漲跌欄，不是 adapter 算的。接不上代表其中一邊的價格或漲跌欄錯，或換股比例不是 1 比 1（回測要調整）。
```sql
SELECT n.close AS close_3718, n.change AS change_3718, n.close - n.change AS ref_3718, o.close AS last_close_5371
FROM pop.ohlcv_daily n
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = '5371' AND o.trade_date = DATE '2026-08-21'
WHERE n.stk_code = '3718' AND n.trade_date = DATE '2026-09-03'
  AND (n.change IS NULL OR o.close IS NULL OR abs((n.close - n.change) - o.close) > 0.001)
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.ohlcv_daily n JOIN pop.ohlcv_daily o ON o.stk_code = '5371' AND o.trade_date = DATE '2026-08-21'
WHERE n.stk_code = '3718' AND n.trade_date = DATE '2026-09-03' AND n.change IS NOT NULL
```

### C5 point-in-time — 3718 在上櫃日以前沒有日 K 與估值；5371 在停止買賣後（08-24 起）沒有日 K、終止日以後沒有估值
新代號若被回填舊代號的歷史（或舊代號在停止買賣期間有列），回測會在不能交易的日子交易。
```sql
SELECT 'ohlcv' AS t, stk_code, trade_date AS d FROM pop.ohlcv_daily
WHERE (stk_code = '3718' AND trade_date < DATE '2026-09-03') OR (stk_code = '5371' AND trade_date > DATE '2026-08-21')
UNION ALL
SELECT 'valuation', stk_code, as_of FROM pop.company_valuation
WHERE (stk_code = '3718' AND (as_of < DATE '2026-09-03' OR data_date < DATE '2026-09-03'))
   OR (stk_code = '5371' AND (as_of >= DATE '2026-09-03' OR data_date > DATE '2026-08-21'))
```

### C6 completeness — 全表：上市／上櫃月的日 K 第一筆就是上市（櫃）日（任何新股、換代號補爬後都會被掃到；I042 的復發防線）
第 83 輪修復同步時依修復 agent 的建議（`fixes/I042.md`）補上。I042 修好前 3718 的第一筆是 09-04（上櫃日 09-03 被丟）。上市日若不是交易日，第一筆會晚於上市日，所以只在「兩者之間有任何股票的交易日」時才算違規。
```sql
WITH f AS (
  SELECT l.stk_code, l.listing_date, min(o.trade_date) AS first_k
  FROM pop.ohlcv_monthly_list l
  JOIN pop.ohlcv_daily o ON o.stk_code = l.stk_code
   AND o.trade_date >= l.month_start_date AND o.trade_date < (l.month_start_date + INTERVAL '1 month')::date
  WHERE date_trunc('month', l.listing_date) = date_trunc('month', l.month_start_date)
  GROUP BY 1, 2
)
SELECT f.stk_code, f.listing_date, f.first_k FROM f
WHERE f.first_k <> f.listing_date
  AND EXISTS (SELECT 1 FROM pop.ohlcv_daily x WHERE x.trade_date >= f.listing_date AND x.trade_date < f.first_k)
```

## 已知限制
- 只有一個換代號事件；換股比例不是 1 比 1 的案例（例：玉山金換三商壽 0.2596）C4 要乘比例。
- 決策只看首日；長期報酬要把兩段價格接起來，不在本題。
- 最後交易日、上櫃日寫死在 SQL（golden）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN §5.2；C2 2／2 已對上（母體已在庫）、C5 0 違規；日 K、估值還沒爬，C1、C4 INCONCLUSIVE、C3 FAIL；dry-run 1＋1＋9 |
| 2026-12-05 | FAIL 3／5（C4 INCONCLUSIVE） | [run](../runs/2026-12-05_Q085.md) | 第一次執行；C1 FAIL：3718 首日 09-03 整列缺（TPEx 首日日期帶 `*`，adapter 丟列，開 I042）；C1 成交量容差、決策 SQL 改 LEFT JOIN（卡片更正）；決策「資料不足」（golden 算出首日 −6.23%，會是降低權重） |
| 2026-12-05 | PASS 6／6 | [run](../runs/2026-12-05_Q085_r83.md) | 第 83 輪修復同步（I042 修好後重跑）：3718 首日 09-03 已在、C1 2／2、C4 參考價接上 83.50；新增 C6（全表首日防線，3718、7710 都對）；決策 −6.23% → 降低權重 |
| 2026-12-21 | PASS 6／6 | [r143](../runs/2026-12-21_Q085_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 11 列 |
