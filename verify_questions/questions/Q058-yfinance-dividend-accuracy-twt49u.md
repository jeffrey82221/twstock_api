---
id: Q058
title: 2330、2317、2454、2882、1101 最近一次現金股利是否不低於去年同期？yfinance 的股利金額和 TWSE 除權除息計算結果表一樣嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2024-12-01, until: 2026-09-30}
pop_tables: [dividend_yfinance]
crawl:                       # 出題時（2026-11-30）5 檔窗口內 18 個事件都已爬；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: dividend_event_yfinance_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["reference_date"]
    since: 2024-12-01
    budget: 20               # yfinance；窗口內 18 個事件
issues: []
last_run: 2026-11-30
---

## 決策情境
最近一次現金股利 ≥ 去年同期那一次（相隔 300–430 天的前一個事件）→ 「配息穩定」；< → 「配息縮水」。2330 季配、2454 半年配，和上一次比會被季節性干擾，所以比去年同期。C1、C2 FAIL 時結論不可信。

邊界案例：2454 1 月與 7 月的金額不同（29 vs 24.5／25）；2330 金額尾數 .00003x 是流通股數調整。

## 決策 SQL
```sql
WITH d AS (
  SELECT DISTINCT stk_code, reference_date, cash_dividend FROM pop.dividend_yfinance
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND cash_dividend > 0
), latest AS (
  SELECT DISTINCT ON (stk_code) stk_code, reference_date, cash_dividend FROM d ORDER BY stk_code, reference_date DESC
)
SELECT l.stk_code, l.reference_date, l.cash_dividend AS latest, p.reference_date AS year_ago_date, p.cash_dividend AS year_ago,
       CASE WHEN l.cash_dividend >= p.cash_dividend - 0.000002 THEN '配息穩定' ELSE '配息縮水' END AS signal
FROM latest l
CROSS JOIN LATERAL (SELECT reference_date, cash_dividend FROM d WHERE d.stk_code = l.stk_code
                    AND d.reference_date BETWEEN l.reference_date - 430 AND l.reference_date - 300
                    ORDER BY d.reference_date DESC LIMIT 1) p
ORDER BY l.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — yfinance 現金股利 = TWSE 除權除息計算結果表的息值（誤差 0.000002：兩邊在第 6 位小數的進位不同）
golden 來自 `twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20241201&endDate=20260930`（2026-11-29 22:37 取得），管線用的是 Yahoo Finance（`app/yfinance_source.py`）。這是 yfinance 上市股利第一個能上線的 accuracy（[Q014](Q014-cash-dividend-accuracy.md) C2 被 [I024](../issues/I024-dividend-rights-issue-as-event.md) 擋住）。只比兩邊都有的事件；缺的由 C3 抓。
```sql
WITH golden(stk_code, ex_date, cash) AS (VALUES
  ('2330', DATE '2024-12-12', 3.999637), ('2330', DATE '2025-03-18', 4.500020), ('2330', DATE '2025-06-12', 4.500020),
  ('2330', DATE '2025-09-16', 5.000017), ('2330', DATE '2025-12-11', 5.000011), ('2330', DATE '2026-03-17', 6.000035),
  ('2330', DATE '2026-06-11', 6.000035), ('2330', DATE '2026-09-16', 7.000001),   -- 出處：TWT49U（同上），取得於 2026-11-29
  ('2317', DATE '2025-07-02', 5.799983), ('2317', DATE '2026-07-02', 7.171792),
  ('2454', DATE '2025-01-02', 29.000000), ('2454', DATE '2025-07-03', 25.000217),
  ('2454', DATE '2026-01-06', 29.000000), ('2454', DATE '2026-07-07', 24.500215),
  ('2882', DATE '2025-06-30', 3.500000), ('2882', DATE '2026-06-30', 3.500000),
  ('1101', DATE '2025-07-02', 1.000000), ('1101', DATE '2026-07-01', 0.800000)
)
SELECT g.stk_code, g.ex_date, g.cash AS golden, y.cash_dividend AS db
FROM golden g JOIN (SELECT DISTINCT stk_code, reference_date, cash_dividend FROM pop.dividend_yfinance) y
  ON y.stk_code = g.stk_code AND y.reference_date = g.ex_date
WHERE abs(y.cash_dividend - g.cash) > 0.000002
```
可比對列數（預期 18）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, reference_date FROM pop.dividend_yfinance
                      WHERE stk_code IN ('2330','2317','2454','2882','1101') AND reference_date BETWEEN DATE '2024-12-01' AND DATE '2026-09-30' AND cash_dividend > 0) y
```

### C2 completeness — TWT49U 上 5 檔窗口內的 18 個除息事件，yfinance 都有（同一天）
```sql
WITH golden(stk_code, ex_date) AS (VALUES
  ('2330', DATE '2024-12-12'), ('2330', DATE '2025-03-18'), ('2330', DATE '2025-06-12'), ('2330', DATE '2025-09-16'),
  ('2330', DATE '2025-12-11'), ('2330', DATE '2026-03-17'), ('2330', DATE '2026-06-11'), ('2330', DATE '2026-09-16'),
  ('2317', DATE '2025-07-02'), ('2317', DATE '2026-07-02'),
  ('2454', DATE '2025-01-02'), ('2454', DATE '2025-07-03'), ('2454', DATE '2026-01-06'), ('2454', DATE '2026-07-07'),
  ('2882', DATE '2025-06-30'), ('2882', DATE '2026-06-30'), ('1101', DATE '2025-07-02'), ('1101', DATE '2026-07-01')
)
SELECT g.stk_code, g.ex_date FROM golden g
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend_yfinance y WHERE y.stk_code = g.stk_code AND y.reference_date = g.ex_date AND y.cash_dividend > 0)
```

### C3 precision — 現金股利最多 6 位小數（全表；TWT49U 也公布到 6 位）
出題時全表 487 列、0 違規。多出的位數代表被還原或換算過（[I003](../issues/I003-yfinance-dividend-adjusted.md) 的配股還原值就是這樣）。
```sql
SELECT stk_code, reference_date, cash_dividend
FROM pop.dividend_yfinance
WHERE cash_dividend * 1000000 <> round(cash_dividend * 1000000)
```

### C4 uniqueness — 同一檔同一除息日只有一個事件（全表）
```sql
SELECT stk_code, reference_date, count(*) AS n, array_agg(DISTINCT cash_dividend) AS amounts
FROM pop.dividend_yfinance
GROUP BY stk_code, reference_date HAVING count(*) > 1
```

## 已知限制
- 只驗上市股；上櫃股的 yfinance 股利有錯值與缺事件（[I026](../issues/I026-yfinance-otc-dividend-wrong-and-missing.md)），golden 要改用櫃買中心的除權息結果。
- golden 是 TWSE 的「息值」，2330 這類有庫藏股調整的公司是每股實際配發額，不是董事會公告的整數（README §7.1）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1 18 組最大差 0.000001，C2–C4 0 違規 |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q058.md) | 4／4 PASS；2330、2317、2882 配息穩定，1101、2454 縮水 |
| 2026-12-21 | PASS 4／4 | [r147](../runs/2026-12-21_Q058_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
