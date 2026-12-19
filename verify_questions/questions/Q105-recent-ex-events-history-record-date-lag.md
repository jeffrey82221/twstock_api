---
id: Q105
title: 台積電、宏正、迅得、遠見、長華* 2026 年 12 月除息，除息殖利率（息值 ÷ 除息前收盤）≥ 4% 的是哪幾檔？12-08 到 12-17 的五個除息事件都進了股利表嗎？每家股利歷史的最新事件跟得上證交所 TWT49U 嗎？現金股利對得上 TWT49U、公告日早於除息日、全表每個事件只有一列嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["2330", "6277", "6438", "3040", "8070"]
window: {since: 2026-12-01, until: 2026-12-18}
pop_tables: [dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_finmind_list
    filters: {stk_code: ["2330", "6277", "6438", "3040", "8070"]}
    budget: 5                # FinMind 股利歷史（raw_dividend_history）；五檔都還沒爬
  - seed: dividend_event_list
    filters: {stk_code: ["2330", "6277", "6438", "3040", "8070"]}
    order_by: ["reference_date"]
    since: 2026-12-01
    budget: 5                # FinMind；五檔 12 月各一個事件
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-18（週五）。12 月除息的股票，除息殖利率 = 股利表現金股利 ÷ 除息前收盤 ≥ 4% → 「高息事件」，列入明年除息前的觀察名單；否則不動作。除息前收盤取 TWT49U（決策只用股利表的現金股利）。股利表沒有這個事件 → 「資料不足」。

**品質目的**：股利表的事件母體 `dividend_event_list` 不是時間格點，是從 `raw_dividend_history`（`/api/company/{id}/dividend/history`，一家公司一包 FinMind 歷史）攤平出來的。`app/service.py` `query_dividend_history` 向 FinMind 要「20 年前到今天」，但 FinMind `TaiwanStockDividend` 的 `date` 欄是**除權息基準日**（約在除息日後 5 個營業日）。[I012](../issues/I012-finmind-dividend-window-drops-event.md) 已替單一事件的 `/dividend?as_of=` 往後多抓 31 天（`FINMIND_DIVIDEND_RECORD_LAG_DAYS`），歷史端點沒有：除息日已過、基準日還沒到的事件，在抓取當下不會出現在歷史裡；`raw_dividend_history` 一家只抓一次，之後不再補，這些事件就一直不在母體。Q068 驗過股利的及時性（2330、2412、2886），Q101 驗過一個月內的事件，都是基準日已過的事件，沒有碰到這個窗口。

出題時（2026-12-20，週日）的實測（API 直接呼叫）：
- `/dividend/history`：2330 有 12-10、6277 有 12-08、6438 有 12-10（基準日 12-16 前後已過）；3040、8070 的 12-17 事件**都沒有**（最新分別是 2025-06-27、2026-06-17）。
- `/dividend?as_of=2026-12-19`：3040 回 12-17 現金 3.5 元、8070 回 0.8 元（往後多抓 31 天，抓得到）。

邊界案例：
- 3040 遠見 12-17 息值 3.5 元、除息前收盤 22.90 元，殖利率 15.3%，是這批唯一明顯的高息事件，也正好是缺的那一筆：缺事件直接讓決策漏掉最該看的一檔。
- 2330 台積電 TWT49U 息值 7.000001，FinMind 是 7.00000137（季配息每股金額的小數位不同），差 3.7 × 10⁻⁷ 小於 TWT49U 末位的一半。
- TWT49U 12 月同期的「權」：2345 智邦、2646 星宇航空、6657 華安、2236 百達-KY（權息）不在本題，股票股利單位由 Q104 驗。

## 決策 SQL
```sql
WITH g(stk_code, ex_date, pre_close) AS (VALUES
  ('2330', DATE '2026-12-10', 2120.00), ('6277', DATE '2026-12-08', 69.70), ('6438', DATE '2026-12-10', 135.50),
  ('3040', DATE '2026-12-17', 22.90), ('8070', DATE '2026-12-17', 42.55)
), d AS (
  SELECT DISTINCT stk_code, cash_dividend, cash_ex_dividend_date FROM pop.dividend
  WHERE announcement_date <= DATE '2026-12-18'
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.pre_close,
       round(100 * d.cash_dividend / g.pre_close, 2) AS yield_pct,
       CASE WHEN d.cash_dividend IS NULL THEN '資料不足'
            WHEN d.cash_dividend / g.pre_close >= 0.04 THEN '高息事件'
            ELSE '不動作' END AS signal
FROM g LEFT JOIN d ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
ORDER BY g.ex_date, g.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 五個 12 月除息事件都在股利表：`cash_ex_dividend_date` = 除息日而且現金股利 > 0
從期待集合出發（README §7.2）。golden：`https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20261201&endDate=20261219&response=json`（2026-12-20 下載）。
```sql
WITH g(stk_code, ex_date) AS (VALUES
  ('2330', DATE '2026-12-10'), ('6277', DATE '2026-12-08'), ('6438', DATE '2026-12-10'),
  ('3040', DATE '2026-12-17'), ('8070', DATE '2026-12-17'))
SELECT g.* FROM g
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = g.stk_code
                  AND d.cash_ex_dividend_date = g.ex_date AND d.cash_dividend > 0)
```

### C2 timeliness — 每家的股利歷史（`raw_dividend_history`）最新事件不早於 TWT49U 在抓取日前的最新除息日
股利歷史在 2026-12-20 抓取；12-19 以前已除息的事件都應該在裡面（除息日是交易所公告的事實，不必等基準日）。這是事件母體的新鮮度：歷史少了最新事件，`dividend_event_list` 就不會產生它。
```sql
WITH g(stk_code, latest_ex) AS (VALUES
  ('2330', DATE '2026-12-10'), ('6277', DATE '2026-12-08'), ('6438', DATE '2026-12-10'),
  ('3040', DATE '2026-12-17'), ('8070', DATE '2026-12-17'))
SELECT g.stk_code, g.latest_ex, max(custom.parse_iso_date(e->>'cash_ex_dividend_date')) AS history_latest_ex
FROM g JOIN pop.raw_dividend_history h ON h.stk_code = g.stk_code
CROSS JOIN LATERAL jsonb_array_elements(coalesce(h.dividend_history->'events', '[]'::jsonb)) e
GROUP BY g.stk_code, g.latest_ex
HAVING max(custom.parse_iso_date(e->>'cash_ex_dividend_date')) IS DISTINCT FROM g.latest_ex
```
可比對列數（預期 5；歷史還沒抓的公司 join 不到，會空 PASS）：
```sql
SELECT count(*) FROM pop.raw_dividend_history
WHERE stk_code IN ('2330','6277','6438','3040','8070') AND dividend_history->>'found' = 'true'
```

### C3 accuracy — 現金股利 = TWT49U 息值（誤差 0.0000005 元，TWT49U 末位的一半）
```sql
WITH g(stk_code, ex_date, cash) AS (VALUES
  ('2330', DATE '2026-12-10', 7.000001), ('6277', DATE '2026-12-08', 2.3), ('6438', DATE '2026-12-10', 3.0),
  ('3040', DATE '2026-12-17', 3.5), ('8070', DATE '2026-12-17', 0.8))
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash
FROM g JOIN (SELECT DISTINCT stk_code, cash_dividend, cash_ex_dividend_date FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE abs(d.cash_dividend - g.cash) > 0.0000005
```
可比對列數（預期 5）：
```sql
SELECT count(*) FROM (VALUES ('2330', DATE '2026-12-10'), ('6277', DATE '2026-12-08'), ('6438', DATE '2026-12-10'),
                            ('3040', DATE '2026-12-17'), ('8070', DATE '2026-12-17')) g(stk_code, ex_date)
JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date FROM pop.dividend WHERE cash_dividend IS NOT NULL) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
```

### C4 point-in-time — 五檔 12 月事件的公告日早於除息日，也不晚於決策時點 T
除息交易日前要先公告；公告日不早於除息日代表 FinMind 收到的是更正後的版本或日期錯置，用公告日過濾的決策會在除息當天以後才看到事件。
```sql
SELECT stk_code, announcement_date, cash_ex_dividend_date
FROM pop.dividend
WHERE stk_code IN ('2330','6277','6438','3040','8070') AND cash_ex_dividend_date >= DATE '2026-12-01'
  AND (announcement_date IS NULL OR announcement_date >= cash_ex_dividend_date OR announcement_date > DATE '2026-12-18')
```

### C5 uniqueness — 全表：同一家公司的同一個事件（`reference_date`）只有一列
股利表的取樣日 `as_of` 就是事件日（rule 7）；歷史補抓後若產生另一個 as_of 的同一事件，殖利率、年度股利加總會多算。
```sql
SELECT stk_code, reference_date, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.dividend WHERE reference_date IS NOT NULL
GROUP BY 1, 2 HAVING count(*) > 1
```

## 已知限制
- C1、C2 的缺口只在「除息日已過、基準日未到」的窗口出現：本題在 2026-12-23 以後才第一次抓 3040、8070 的歷史，會因為基準日已過而 PASS，驗不到這個問題；這時要換成抓取日前一週內除息的事件。
- TWT49U 只有實際除權息的結果，沒有預告；除權除息預告表 `TWT48U_ALL`（OpenAPI）有 2026-12-21 到 2027-01-05 的事件（例：2454 聯發科 2027-01-05 息 24.5 元），但管線的股利歷史只到今天，本來就不收未來事件，不列入斷言。
- 現金股利 FinMind 與 TWT49U 都來自公司申報；兩邊一致抓不到公司自己申報錯。
- `raw_dividend_history` 一家只抓一次（I047 修復紀錄「給驗證 agent」）：抓取之後才除息的事件不會進母體，要等重新抓歷史；定期重抓的 pg_cron 排程（db/poc SETUP (9)）尚未設定，是使用者的決定。C2 只驗「抓取時點」跟不跟得上 TWT49U，不驗之後的新事件。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 109 輪）：SQL 都可執行、沒有 WARN §5.2；股利歷史還沒爬：C1 FAIL 5、C2、C3 可比對 0（INCONCLUSIVE）、C4 0 違規（條件成立 0 列）、C5 全表 3 列 0 違規；dry-run company_finmind_list 5；golden TWT49U 2026-12-01～12-19，2026-12-20 下載；出題時 API 直接呼叫已看到 3040、8070 的 12-17 事件不在 `/dividend/history`（見品質目的），等正式執行（README §10.7 第 6 條：要在 2026-12-23 以前跑） |
| 2026-12-20 | FAIL（C1 2、C2 2） | [r113](../runs/2026-12-20_Q105_r113.md) | 第一次執行（第 113 輪）：補爬 8 列；3040、8070 的 12-17 除息不在股利歷史 → [I047](../issues/I047-dividend-history-drops-events-before-record-date.md)（S2）；C3 可比對 3、C4、C5 PASS |
| 2026-12-20 | PASS（5／5） | [r115](../runs/2026-12-20_Q105_r115.md) | 修復同步 [I047](../issues/I047-dividend-history-drops-events-before-record-date.md)（第 115 輪）：補爬 0（修復 agent 已刪除重爬 3040、8070）；C1、C2 0 違規，C3 可比對 3 → 5；3040 殖利率 15.28% → 高息事件；I047、I048 關單 |
