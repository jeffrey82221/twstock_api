---
id: Q153
title: 用含息報酬比較美股時，每一次配息都有算到、金額也是當時實際發的嗎？
strategy: dividend            # §5.1 股利
status: passing
stocks: []
window: {since: 2009-07-01}
pop_tables: [us_stock_daily]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I067]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日收盤後。模型用含息還原價比較各公司的長期報酬，並用近四季配息算殖利率。

**品質目的**：上游會漏列配息、把金額記成兩倍，或在分拆時只調整股價、沒調整股利。股價完全正常，但含息報酬和殖利率會錯。

## 決策 SQL
```sql
SELECT symbol, sum(dividend) AS dividends FROM pop.us_stock_daily WHERE trade_date > CURRENT_DATE - 365 AND dividend > 0 GROUP BY symbol ORDER BY symbol
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — golden — 配息的除息日和金額，和公司申報或公告一致
```sql
WITH golden(symbol, trade_date, amount) AS (VALUES
  ('T', DATE '2019-01-09', 0.51), ('T', '2020-01-09', 0.52), ('T', '2021-10-07', 0.52),
  ('AVGO', '2018-03-21', 1.75), ('AVGO', '2018-06-19', 1.75), ('MGA', '2012-08-29', 0.275), ('LOW', '1998-07-15', 0.03), ('HOG', '1994-05-18', 0.06),
  ('ETN', '2018-08-02', 0.66), ('ETN', '2018-11-01', 0.66), ('APTV', '2018-08-07', 0.22), ('APTV', '2018-11-06', 0.22),
  ('JCI', '2025-09-22', 0.40), ('JCI', '2025-12-22', 0.40), ('TEL', '2025-11-21', 0.71), ('MGA', '2025-11-14', 0.485), ('ALV', '2025-11-21', 0.87),
  ('LOGI', '2013-09-12', 0.22), ('TTC', '2002-06-14', 0.12), ('QQQ', '2020-09-21', 0.388)),
latest AS (SELECT DISTINCT ON (d.symbol, d.trade_date) d.symbol, d.trade_date, d.dividend FROM pop.us_stock_daily d JOIN golden USING (symbol, trade_date)
           ORDER BY d.symbol, d.trade_date, d.obtained_date DESC)
SELECT g.symbol, g.trade_date FROM golden g LEFT JOIN latest l USING (symbol, trade_date) WHERE l.dividend IS NULL OR abs(l.dividend - g.amount) > 0.0051
```

### C2 completeness — 2009-07 起每季配息的公司，兩次配息之間不會超過 160 天，除非公司真的停發或提前發
```sql
WITH latest AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, event_kind FROM pop.us_stock_daily
                WHERE (symbol, trade_date) IN (SELECT symbol, trade_date FROM pop.us_stock_daily WHERE dividend > 0) ORDER BY symbol, trade_date, obtained_date DESC),
paid AS (SELECT symbol, trade_date, lead(trade_date) OVER w AS next_date, trade_date - lag(trade_date, 4) OVER w AS before4
         FROM latest WHERE dividend > 0 AND coalesce(event_kind, 'corrected_dividend') = 'corrected_dividend' WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date, next_date FROM paid
WHERE trade_date >= '2009-01-01' AND next_date - trade_date > 160 AND before4 BETWEEN 330 AND 400
  AND (symbol, trade_date) NOT IN (VALUES ('ALV', DATE '2009-02-03'), ('ALV', '2020-02-19'), ('BWA', '2009-01-29'), ('COLM', '2020-03-09'), ('DAN', '2020-02-27'), ('F', '2020-01-29'),
    ('GAP', '2020-01-07'), ('GM', '2020-03-05'), ('LEA', '2020-02-27'), ('MGA', '2009-03-10'), ('ORCL', '2012-12-12'), ('PVH', '2020-03-19'), ('RL', '2020-03-26'),
    ('SIMO', '2022-08-10'), ('SNX', '2020-01-23'), ('STX', '2009-02-04'), ('UI', '2012-12-20'), ('WDC', '2020-04-02'))
```

### C3 consistency — unit — 分拆前的配息沒有被乘上分拆的股價比率
```sql
WITH spun AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, split_ratio, event_kind FROM pop.us_stock_daily WHERE event_kind = 'spin_off' ORDER BY symbol, trade_date, obtained_date DESC),
latest AS (SELECT DISTINCT ON (d.symbol, d.trade_date) d.symbol, d.trade_date, d.dividend, s.trade_date AS spun_on, s.split_ratio FROM pop.us_stock_daily d
           JOIN spun s ON s.symbol = d.symbol AND d.trade_date < s.trade_date AND d.trade_date > s.trade_date - 400 AND s.split_ratio IS NOT NULL
           WHERE d.dividend > 0 AND d.event_kind IS NULL ORDER BY d.symbol, d.trade_date, d.obtained_date DESC)
SELECT symbol, spun_on, count(*) FROM latest
WHERE abs(dividend * 400 - round(dividend * 400)) > 0.02 AND abs(dividend / split_ratio * 400 - round(dividend / split_ratio * 400)) <= 0.02
GROUP BY 1, 2 HAVING count(*) >= 3
```

### C4 uniqueness — 2009-07 起，兩次一般配息不會在 20 天內又金額相同
```sql
WITH latest AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, event_kind FROM pop.us_stock_daily
                WHERE trade_date >= '2009-07-01' AND (symbol, trade_date) IN (SELECT symbol, trade_date FROM pop.us_stock_daily WHERE dividend > 0) ORDER BY symbol, trade_date, obtained_date DESC),
paid AS (SELECT symbol, trade_date, dividend, lead(trade_date) OVER w AS next_date, lead(dividend) OVER w AS next_dividend
         FROM latest WHERE dividend > 0 AND event_kind IS NULL WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date, next_date FROM paid WHERE next_date - trade_date <= 20 AND abs(dividend - next_dividend) < 0.0005
```

### C5 point-in-time — 更正過的列，從取得日的隔天（台北）起才算已知
```sql
SELECT symbol, trade_date, obtained_date, available_date FROM pop.us_stock_daily WHERE change_type = 'revised' AND available_date < obtained_date
```

## 已知限制
- C1 的金額和日期來自 10-K、10-Q、8-K、6-K 或公司新聞稿；除息日由登記日推算（T+3 是登記日前兩個交易日，T+2 是前一個，2024-05-28 起是當天）。ETN 兩次的除息日來自 Nasdaq 的公告。
- QQQ 2020-09 的金額來自第三方整理；SEC 年報的全年合計 1.63 減去另外三次剩 0.385，相差在進位範圍內。除息日符合公開說明書的規則（第三個星期五的下一個交易日）。
- C2 排除的 18 次：停發期間在 SEC 申報的每股股利是 0（或 10-Q 寫明停發），以及 ORCL 在 2012 年底提前發三季。每年一次的公司不在範圍。
- 1998 年 LECO 四次（1998-06、09、12 與 1999-03）、KMT 2001-11 一次確定漏列，但找不到登記日，沒有補。
- 1994 年以前沒有電子申報，節奏異常（如 AVT 1983、IBM 1969、MEI 1988–1991）無法查證。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 2／5 PASS，C1、C2、C3 FAIL | [run](../runs/2026-12-29_Q153_r154.md) | 第 154 輪：新題第一次執行。C1～C3 是同一批配息錯誤 → 開 [I067](../issues/I067-us-dividends-inflated-missing-or-doubled.md)。 |
| 2026-12-30 | 5／5 PASS | 部署後回歸，I065～I073 |
