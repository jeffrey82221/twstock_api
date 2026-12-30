---
id: Q147
title: 比較美股過去一年的報酬時，用的是當時看得到的價格，還是被之後的分割和配息改寫過的價格？
strategy: momentum           # §5.1 動能
status: passing
stocks: []
window: {since: 1962-01-02}
pop_tables: [us_stock_daily, us_stock_coverage]
crawl:
  - seed: us_stock_update_list
    filters: {}
    order_by: ["obtained_date", "symbol"]
    since: 2026-12-28
    budget: 231
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：台北某日。只能用 `available_date <= T` 的列，每天取 `obtained_date` 最大的版本。

**品質目的**：三種價格不可混用。`close` 是當天實際成交價；分割調整價與含息還原價都要以 T 為基準、只用 T 以前的事件。上游給的歷史價會隨之後的分割改寫，直接用會讓當時的價格水準（例如「低於 10 美元」）出錯。

**結果只留在本機**：只記通過或失敗，不寫價格（上游禁止自動擷取，資料只供自己的研究）。

## 決策 SQL
```sql
WITH known AS (
  SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily
  WHERE available_date <= DATE '2024-06-10' AND trade_date >= DATE '2023-06-01'
  ORDER BY symbol, trade_date, obtained_date DESC
), ends AS (
  SELECT symbol, min(trade_date) AS from_date, max(trade_date) AS to_date FROM known GROUP BY symbol
)
SELECT e.symbol, e.from_date, e.to_date, b.close AS close_at_t,
       b.close * b.split_factor / (a.close * a.split_factor) - 1 AS price_return,
       b.close * b.total_return_factor / (a.close * a.total_return_factor) - 1 AS total_return
FROM ends e JOIN known a ON a.symbol = e.symbol AND a.trade_date = e.from_date
JOIN known b ON b.symbol = e.symbol AND b.trade_date = e.to_date
ORDER BY total_return DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個代號從第一天到最後一天，沒有少掉 SPY 有交易的日子，也沒有多出來的日子
沒有成交而排除的區間（`excluded_ranges`）不算。只重新下載部分代號時，它們的最後一天會比 SPY 新，所以只比到 SPY 的最後一天。
```sql
-- OFFSET 0：只彙總一次。平行的兩層雜湊彙總偶爾會卡住超過 7 分鐘（第 149、152 輪）
WITH days AS (SELECT DISTINCT symbol, trade_date FROM (SELECT symbol, trade_date FROM pop.us_stock_daily OFFSET 0) d),
spy AS (SELECT trade_date FROM days WHERE symbol = 'SPY'),
span AS (SELECT symbol, greatest(min(trade_date), (SELECT min(trade_date) FROM spy)) AS a, least(max(trade_date), (SELECT max(trade_date) FROM spy)) AS b FROM days GROUP BY symbol)
SELECT 'missing' AS problem, s.symbol, spy.trade_date FROM span s JOIN spy ON spy.trade_date BETWEEN s.a AND s.b
LEFT JOIN days d ON d.symbol = s.symbol AND d.trade_date = spy.trade_date WHERE d.symbol IS NULL
  AND NOT EXISTS (SELECT 1 FROM pop.us_stock_coverage c, jsonb_array_elements(c.excluded_ranges) x
                  WHERE c.symbol = s.symbol AND spy.trade_date::text BETWEEN x->>'first_date' AND x->>'last_date')
UNION ALL
SELECT 'extra', d.symbol, d.trade_date FROM days d JOIN span s USING (symbol) LEFT JOIN spy ON spy.trade_date = d.trade_date
WHERE d.trade_date BETWEEN s.a AND s.b AND spy.trade_date IS NULL
```

### C2 completeness — 清單的代號都已下載，沒有過舊、未分類的事件或無法還原的價格
短歷史（`short_history`）是已下市、上游移除了歷史，會列在 `us_stock_coverage`，不算失敗。
```sql
WITH newest AS (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC)
SELECT symbol, status, last_date, price_check_failed_days, unclassified_events FROM newest
WHERE status = 'ok' AND (price_check_failed_days > 0 OR unclassified_events <> '[]'::jsonb
  OR last_date < (SELECT max(last_date) FROM newest) - 10)
UNION ALL
SELECT 'fewer than 231 symbols', count(*)::text, NULL, NULL, NULL FROM newest HAVING count(*) < 231
```

### C3 validity — 高低價包含開收盤價，價格為正，成交量不為負，同一天同一次取得只有一列
HUBB 2021-05-05 的開盤價在上游就低於最低價，照原樣保留，不算失敗。
```sql
SELECT symbol, trade_date, 'range' AS problem FROM pop.us_stock_daily
WHERE (high < greatest(open, close) - 0.0001 OR low > least(open, close) + 0.0001 OR low <= 0 OR volume < 0)
  AND (symbol, trade_date) <> ('HUBB', DATE '2021-05-05')
UNION ALL
SELECT symbol, trade_date, 'duplicate' FROM pop.us_stock_daily GROUP BY symbol, trade_date, obtained_date HAVING count(*) > 1
```

### C4 accuracy — 分割當天，實際價約差一個比率，調整後沒有這個跳動
同一天另有分拆的不看（價值真的減少）：`event_kind = 'spin_off'`，或分拆記成現金分派。
```sql
WITH b AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC),
p AS (SELECT *, lag(close) OVER w AS before, lag(split_factor) OVER w AS factor_before FROM b WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date, split_ratio, close, before FROM p
WHERE before IS NOT NULL AND (split_ratio >= 1.9 OR split_ratio <= 0.55) AND event_kind <> 'spin_off' AND coalesce(dividend, 0) < 0.1 * close
  AND (abs(ln((close * split_factor / (before * factor_before))::numeric)) > 0.4
       OR abs(ln((before / close / split_ratio)::numeric)) > 0.4)
```

### C5 point-in-time — 每一列最早在交易日隔天可用；更正的版本從取得日起算，而且一定有更早的版本
```sql
WITH f AS (   -- 每個交易日最早的版本；不對每個修訂列各掃一次全表
  SELECT symbol, trade_date, min(obtained_date) AS first_obtained
  FROM (SELECT symbol, trade_date, obtained_date FROM pop.us_stock_daily OFFSET 0) d GROUP BY symbol, trade_date
)
SELECT n.symbol, n.trade_date, n.change_type, n.available_date, n.obtained_date FROM pop.us_stock_daily n JOIN f USING (symbol, trade_date)
WHERE n.available_date <= n.trade_date OR n.trade_date >= n.obtained_date
   OR (n.change_type = 'first' AND n.available_date <> n.trade_date + 1)
   OR (n.change_type = 'revised' AND (n.available_date < n.obtained_date OR f.first_obtained >= n.obtained_date))
```

### C6 point-in-time — 因子只在事件當天改變，而且等於當天的比率與股利：歷史列不含之後的事件
```sql
WITH b AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC),
p AS (SELECT *, lag(close) OVER w AS before, lag(split_factor) OVER w AS sf, lag(total_return_factor) OVER w AS tf
      FROM b WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date, split_ratio, dividend, event_kind FROM p
WHERE (before IS NULL AND (split_factor <> 1 OR total_return_factor <> 1))
   OR (before IS NOT NULL AND abs(split_factor / sf / coalesce(split_ratio, 1) - 1) > 1e-6)
   OR (before IS NOT NULL AND split_ratio IS NULL
       AND abs(total_return_factor / tf * (1 - CASE WHEN return_status = 'dividend_doubtful' THEN 0 ELSE coalesce(dividend, 0) END / before) - 1) > 1e-6)
```

### C7 completeness — 大額分派都分類過：不是分拆，就是查證過的現金股利
有列代表要查公司公告，再補 `app/us_price_events.csv`。
```sql
WITH b AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC),
p AS (SELECT *, lag(close) OVER (PARTITION BY symbol ORDER BY trade_date) AS before FROM b)
SELECT symbol, trade_date, round(dividend / before, 3) AS share FROM p WHERE dividend >= 0.08 * before AND event_kind IS NULL
```

### C8 accuracy — 沒有漏列的分拆或分割：2026-12-24 以後，開盤就比大盤多跌一成的日子都查證過
真的壞消息也會列出來，所以有列是待查清單，不一定是錯。之前的日子已用公司 10-K 查過（2026-12-28）。同樣的檢查在 `python tools/us_price_update.py review`。
```sql
WITH b AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily WHERE trade_date > DATE '2026-12-14' ORDER BY symbol, trade_date, obtained_date DESC),
p AS (SELECT symbol, trade_date, event_kind, dividend, close * split_factor / lag(close * split_factor) OVER w - 1 AS move,
             open * split_factor / lag(close * split_factor) OVER w - 1 AS gap FROM b WINDOW w AS (PARTITION BY symbol ORDER BY trade_date)),
m AS (SELECT trade_date, percentile_cont(0.5) WITHIN GROUP (ORDER BY move) AS market FROM p GROUP BY trade_date)
SELECT p.symbol, p.trade_date, round(p.move::numeric, 3) AS move FROM p JOIN m USING (trade_date)
WHERE p.trade_date > DATE '2026-12-24' AND p.event_kind IS NULL AND p.dividend IS NULL AND p.move - m.market <= -0.10 AND p.gap - m.market <= -0.08
```

### C9 completeness — 沒有連續 20 天以上零成交的填充值
```sql
WITH b AS (SELECT DISTINCT ON (symbol, trade_date) * FROM pop.us_stock_daily ORDER BY symbol, trade_date, obtained_date DESC),
g AS (SELECT symbol, trade_date, volume = 0 AND high = low AS filler,
             count(*) FILTER (WHERE NOT (volume = 0 AND high = low)) OVER (PARTITION BY symbol ORDER BY trade_date) AS run FROM b)
SELECT symbol, min(trade_date), max(trade_date), count(*) FROM g WHERE filler GROUP BY symbol, run HAVING count(*) >= 20
```

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q147_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q147_r152.md) | 第 152 輪：PR #118 部署後回歸。C1 改成只彙總一次、C5 改成先算每個交易日最早的版本：判斷條件不變，只改寫法（原寫法會跑超過 5 分鐘）。 |
| 2026-12-30 | 9／9 PASS | 部署後回歸，I065～I073；修正斷言：只比到 SPY 的最後一天 |
