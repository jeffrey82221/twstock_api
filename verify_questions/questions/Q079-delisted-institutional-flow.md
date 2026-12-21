---
id: Q079
title: 2025-06-05 外資對新光金、京城銀、三商壽（之後併購下市）是買超還是賣超？法人買賣超對得上證交所外資／投信彙總表、下市前每月都有、下市後沒有嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["2888", "2809", "2867"]
window: {since: 2025-01-05, until: 2026-08-31}
pop_tables: [institutional_net_buy_sell]
crawl:                       # 下市股的母體來自 delisted_company_list；seed 上界 delisting_date − 1
  - seed: institutional_monthly_list
    filters: {stk_code: ["2888", "2809", "2867"]}
    order_by: ["month_start_date"]
    since: 2025-01-05
    budget: 36               # 2888 7＋2809 9＋2867 20 個月（TWSE T86 日檔跨股共用，約 20 次）
issues: []
last_run: 2026-12-05
---

## 決策情境
Q075 在 2025-06-05 把三檔列入價值股名單。籌碼確認：當天外資買超 → 買進；外資賣超 → 暫緩（等籌碼轉向）。三檔之後都併購下市，**法人表如果只有現行上市股，這個回測整個做不了**（I034 方案 A 把已下市公司補進市場資料的 5 個 seed）。

邊界案例：
- 2025-06-05 是週四；2888 的最後一個取樣日 2025-07-05 是週六，回溯到 07-04（I007）。
- TWT44U（投信）只列當天有投信交易的股票：06-05 只有 2809，2888、2867 不在表上 → 投信買賣超是 0。
- 三檔都沒有外資自營商交易（TWT38U 的第二組是 0）。

## 決策 SQL
```sql
SELECT stk_code, trade_date, foreign_investors_net_buy_sell AS foreign_inv, investment_trust_net_buy_sell AS trust,
       CASE WHEN foreign_investors_net_buy_sell > 0 THEN '買進' WHEN foreign_investors_net_buy_sell < 0 THEN '暫緩' ELSE '不判斷' END AS signal
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2888','2809','2867') AND as_of = DATE '2025-06-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2025-06-05 外資（不含外資自營）、外資自營、投信買賣超股數 = TWSE TWT38U、TWT44U，完全相等
golden 取自 `twse.com.tw/rwd/zh/fund/TWT38U?date=20250605`、`TWT44U?date=20250605`（2026-12-05 取得）；管線走 `fund/T86`（`app/institutional_source.py`），同一發布者的另一份彙總表（Q040 C1 同一做法，本題第一次用在已下市股）。
```sql
WITH golden(stk_code, trade_date, foreign_inv, foreign_dlr, trust) AS (VALUES
  ('2809', DATE '2025-06-05', 12406190, 0, -16497344),
  ('2888', DATE '2025-06-05', -5460731, 0, 0),
  ('2867', DATE '2025-06-05', -584489, 0, 0)
)
SELECT g.stk_code, g.foreign_inv, i.foreign_investors_net_buy_sell AS db_foreign_inv,
       g.foreign_dlr, i.foreign_dealers_net_buy_sell AS db_foreign_dlr, g.trust, i.investment_trust_net_buy_sell AS db_trust
FROM golden g
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = g.stk_code AND i.trade_date = g.trade_date
WHERE i.stk_code IS NULL
   OR i.foreign_investors_net_buy_sell IS DISTINCT FROM g.foreign_inv
   OR i.foreign_dealers_net_buy_sell IS DISTINCT FROM g.foreign_dlr
   OR i.investment_trust_net_buy_sell IS DISTINCT FROM g.trust
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2888','2809','2867') AND trade_date = DATE '2025-06-05'
```

### C2 completeness — 2025-01-05 起到最後交易日前的每個取樣日（每月 5 日），三檔都有外資買賣超（倖存者偏差防線）
期待集合從 golden 的最後交易日推（Q075 C2 同一寫法），扣掉個股暫停交易日：2867 2025-11-05 因「有重大訊息待公布」（玉山金併購）全天停牌，T86 不列、日 K 成交 0，raw 是 `found=true, row=null, reason=null`，是合法空值（Yahoo 股市新聞「敲定併購案細節 玉山金、三商、三商壽 11/5 暫停交易」，2026-12-05 取得）。第 72 輪第一次執行時 C2 因這一列 FAIL，查證後修改期待集合（README §7.3 分流：現實如此，改斷言）。
```sql
WITH last_trade(stk_code, d) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19')),
e AS (
  SELECT l.stk_code, g::date AS as_of FROM last_trade l
  CROSS JOIN LATERAL generate_series(DATE '2025-01-05', l.d, INTERVAL '1 month') AS g
), halt(stk_code, as_of) AS (VALUES ('2867', DATE '2025-11-05'))
SELECT e.stk_code, e.as_of FROM e
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = e.stk_code AND i.as_of = e.as_of
WHERE i.foreign_investors_net_buy_sell IS NULL
  AND NOT EXISTS (SELECT 1 FROM halt h WHERE h.stk_code = e.stk_code AND h.as_of = e.as_of)
```

### C3 point-in-time — 交易日不晚於取樣日、也不晚於最後交易日；下市日當天與之後沒有列（三檔）
```sql
WITH last_trade(stk_code, d) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19'))
SELECT i.stk_code, i.as_of, i.trade_date, d.delisting_date
FROM pop.institutional_net_buy_sell i
JOIN pop.delisted_company_list d ON d.stk_code = i.stk_code
JOIN last_trade l ON l.stk_code = i.stk_code
WHERE i.as_of >= d.delisting_date OR i.trade_date > i.as_of OR i.trade_date > l.d
```

## 已知限制
- golden 只有 2025-06-05 一天；其他取樣日只驗存在與時點。
- TWT44U 不列沒有投信交易的股票，golden 的 0 是「不在表上」推出來的，不是表上的 0。
- 最後交易日寫死（Q075、Q078 同）。
- 暫停交易日也寫死在 C2（`halt`）：個股停牌當天 T86 不列，管線存成全欄 NULL，和「上游失敗」在 pop 表上分不出來（raw 的 `reason` 才分得出：停牌是 null、失敗是 `upstream_error`）。換股票或拉長窗口要先查停牌紀錄，或用日 K 成交量 0 判斷。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；還沒爬，C1 可比對 0（INCONCLUSIVE）、C2 36 列 FAIL（還沒爬），C3 0 違規；dry-run 36 |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q079.md) | 第一次執行；C2 第一次 1 列 FAIL（2867 2025-11-05 停牌，合法空值），期待集合扣掉停牌日後 PASS；C1 3／3；2809 買進、2888／2867 暫緩 |
| 2026-12-21 | PASS 3／3 | [r140](../runs/2026-12-21_Q079_r140.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 36 列 |
