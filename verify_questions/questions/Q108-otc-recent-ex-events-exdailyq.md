---
id: Q108
title: 群聯、美好證、長科*、尚凡*、森鉅（上櫃）2026 年 12 月除息，除息殖利率 ≥ 4% 的有哪幾檔？12-10 到 12-18 的五個上櫃除息事件都進了股利表、股利歷史跟得上櫃買中心 exDailyQ、現金股利對得上嗎？同期的現金增資除權（裕山、寬宏藝術）沒有被當成股利、全表沒有 0 元股利事件、公告日早於除息日嗎？
strategy: income             # §5.1 股利（上櫃邊界）
status: passing
stocks: ["8299", "6021", "6548", "5278", "8942", "7715"]
window: {since: 2026-12-01, until: 2026-12-18}
pop_tables: [dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_finmind_list
    filters: {stk_code: ["8299", "6021", "6548", "5278", "8942", "7715"]}
    budget: 6                # FinMind 股利歷史；7715 是負對照（12-10 現金增資除權）
  - seed: dividend_event_list
    filters: {stk_code: ["8299", "6021", "6548", "5278", "8942", "7715"]}
    order_by: ["reference_date"]
    since: 2026-12-01
    budget: 5                # FinMind；五檔 12 月各一個除息事件（7715 應為 0）
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-18（週五）。12 月除息的上櫃股，除息殖利率 = 股利表現金股利 ÷ 除息前收盤 ≥ 4% → 「高息事件」，列入明年除息前的觀察名單；否則不動作。除息前收盤取 exDailyQ（決策只用股利表的現金股利）。股利表沒有這個事件 → 「資料不足」。

**品質目的**：[Q105](Q105-recent-ex-events-history-record-date-lag.md)（上市）找到 [I047](../issues/I047-dividend-history-drops-events-before-record-date.md)：股利歷史 `/dividend/history` 向 FinMind 只要到今天，除息日已過、基準日還沒到的事件不在事件母體。這題是同一個失效模式在**上櫃**的檢查與修後的復發防線，golden 換成櫃買中心除權息結果 `exDailyQ`（Q091、Q100 用過的介面），並加兩道 [I024](../issues/I024-dividend-rights-issue-as-event.md)／[I048](../issues/I048-dividend-as-of-returns-rights-issue.md) 的負對照：同期的現金增資除權不能變成股利事件，全表不能有現金與股票股利都是 0 的列。

出題時（2026-12-20，週日）API 直接呼叫 `/dividend/history`：8942 有 12-10（基準日已過）；8299 的 12-15、6021 與 6548 的 12-17、5278 的 12-18 **都沒有**（I047）；7715 最新是 2026-05-25（12-10 的現金增資除權依 I024 排除，正確）。

邊界案例（exDailyQ 2026-12-01 ～ 12-19，2026-12-20 下載）：
- 8299 群聯 12-15 息值 60.47193016 元、除息前收盤 1,495.00 元，殖利率 4.045%，剛好過 4% 門檻：金額錯 1 元就會改變結論。
- 7715 裕山 12-10「除權」權值 0、現金增資 1,000 萬股、認購價 20 元；6596 寬宏藝術 12-10「除權」權值 1.034884，是現金增資 500 萬股（認購價 89 元）造成的，不是配股（每仟股無償配股 0）。兩個都不是股利事件。
- 6548 長科* 每季配息，10-15 0.45105516、12-17 0.45：同一家兩個相近金額的事件，日期錯置會對到另一筆。

## 決策 SQL
```sql
WITH g(stk_code, ex_date, pre_close) AS (VALUES
  ('8942', DATE '2026-12-10', 37.30), ('8299', DATE '2026-12-15', 1495.00), ('6021', DATE '2026-12-17', 39.20),
  ('6548', DATE '2026-12-17', 57.10), ('5278', DATE '2026-12-18', 23.25)
), d AS (
  SELECT DISTINCT stk_code, cash_dividend, cash_ex_dividend_date FROM pop.dividend
  WHERE announcement_date <= DATE '2026-12-18'
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.pre_close,
       round(100 * d.cash_dividend / g.pre_close, 3) AS yield_pct,
       CASE WHEN d.cash_dividend IS NULL THEN '資料不足'
            WHEN d.cash_dividend / g.pre_close >= 0.04 THEN '高息事件'
            ELSE '不動作' END AS signal
FROM g LEFT JOIN d ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
ORDER BY g.ex_date, g.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 五個上櫃 12 月除息事件都在股利表：`cash_ex_dividend_date` = 除息日而且現金股利 > 0
golden：`https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate=2026/12/01&endDate=2026/12/19&response=json`（2026-12-20 下載）。從期待集合出發（README §7.2）。
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('8942', DATE '2026-12-10'), ('8299', DATE '2026-12-15'), ('6021', DATE '2026-12-17'),
  ('6548', DATE '2026-12-17'), ('5278', DATE '2026-12-18'))
SELECT g.* FROM g
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = g.stk_code
                  AND d.cash_ex_dividend_date = g.ex_date AND d.cash_dividend > 0)
```

### C2 timeliness — 每家的股利歷史最新的股利事件 = exDailyQ 在抓取日前的最新除息日（7715 的 12-10 是增資，最新股利仍是 2026-05-25）
```sql
WITH g(stk_code, latest_ex) AS (VALUES
  ('8942', DATE '2026-12-10'), ('8299', DATE '2026-12-15'), ('6021', DATE '2026-12-17'),
  ('6548', DATE '2026-12-17'), ('5278', DATE '2026-12-18'), ('7715', DATE '2026-05-25'))
SELECT g.stk_code, g.latest_ex, max(custom.parse_iso_date(e->>'reference_date')) AS history_latest
FROM g JOIN pop.raw_dividend_history h ON h.stk_code = g.stk_code
CROSS JOIN LATERAL jsonb_array_elements(coalesce(h.dividend_history->'events', '[]'::jsonb)) e
GROUP BY g.stk_code, g.latest_ex
HAVING max(custom.parse_iso_date(e->>'reference_date')) IS DISTINCT FROM g.latest_ex
```
可比對列數（預期 6）：
```sql
SELECT count(*) FROM pop.raw_dividend_history
WHERE stk_code IN ('8299','6021','6548','5278','8942','7715') AND dividend_history->>'found' = 'true'
```

### C3 accuracy — 現金股利 = exDailyQ 現金股利（誤差 0.000001 元：exDailyQ 8 位小數，FinMind 位數不一）
```sql
WITH g(stk_code, ex_date, cash) AS (VALUES
  ('8942', DATE '2026-12-10', 1.0), ('8299', DATE '2026-12-15', 60.47193016), ('6021', DATE '2026-12-17', 1.01209612),
  ('6548', DATE '2026-12-17', 0.45), ('5278', DATE '2026-12-18', 0.30810707))
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash
FROM g JOIN (SELECT DISTINCT stk_code, cash_dividend, cash_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE abs(d.cash_dividend - g.cash) > 0.000001
```
可比對列數（預期 5）：
```sql
SELECT count(*) FROM (VALUES ('8942', DATE '2026-12-10'), ('8299', DATE '2026-12-15'), ('6021', DATE '2026-12-17'),
                            ('6548', DATE '2026-12-17'), ('5278', DATE '2026-12-18')) g(stk_code, ex_date)
JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date FROM pop.dividend WHERE cash_dividend IS NOT NULL) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
```

### C4 validity — 全表：沒有現金與股票股利都是 0（或年度「不適用」）的股利事件；7715、6596 的 12-10 現金增資除權不在股利表與事件母體
I024 的防線（事件母體）與 I048（單筆端點）的負對照。
```sql
SELECT 'dividend' AS src, stk_code, reference_date, dividend_year FROM pop.dividend
WHERE dividend_year = '不適用' OR (coalesce(cash_dividend, 0) = 0 AND coalesce(stock_dividend, 0) = 0)
UNION ALL
SELECT 'event_list', stk_code, reference_date, NULL FROM pop.dividend_event_list
WHERE stk_code IN ('7715', '6596') AND reference_date = DATE '2026-12-10'
UNION ALL
SELECT 'hidden', stk_code, reference_date, NULL FROM hidden.dividend_event_list
WHERE stk_code IN ('7715', '6596') AND reference_date = DATE '2026-12-10'
```

### C5 point-in-time — 五檔 12 月事件的公告日早於除息日，也不晚於決策時點 T
```sql
SELECT stk_code, announcement_date, cash_ex_dividend_date
FROM pop.dividend
WHERE stk_code IN ('8299','6021','6548','5278','8942') AND cash_ex_dividend_date >= DATE '2026-12-01'
  AND (announcement_date IS NULL OR announcement_date >= cash_ex_dividend_date OR announcement_date > DATE '2026-12-18')
```

## 已知限制
- C1、C2 的缺口只在「除息日已過、基準日未到」的窗口出現：I047 修好以前、而且 2026-12-25 以前抓歷史才會 FAIL；之後第一次抓會因基準日已過而 PASS（不代表修好）。修後這題是復發防線。
- 6596 沒有列在 `stocks`（不補爬它的歷史），C4 對它只檢查已經在庫的列；7715 有補爬，是真正的負對照。
- exDailyQ 的現金股利與 FinMind 都來自公司申報；一致抓不到公司自己申報錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 113 輪）：SQL 都可執行、沒有 WARN §5.2；股利歷史還沒爬：C1 FAIL 5、C2、C3 可比對 0（INCONCLUSIVE）、C4 全表 13 列 0 違規、C5 條件成立 0 列；dry-run company_finmind_list 6；golden exDailyQ 2026-12-01～12-19，2026-12-20 下載；出題時 API 直接呼叫已看到 8299、6021、6548、5278 不在 `/dividend/history`（I047 在上櫃也成立） |
| 2026-12-20 | PASS（5／5） | [r119](../runs/2026-12-20_Q108_r119.md) | 第一次執行（第 119 輪，I047、I048 修後、基準日 12-23／12-25 前）：補爬 11 列；C1、C2 0 違規（出題時 8299、6021、6548、5278 不在 `/dividend/history`，I047 在上櫃也修好）、C3 可比對 5、C4 7715 負對照通過；8299 殖利率 4.05% 高息事件，抽查 60.47 元、12-15 除息同報導 |
