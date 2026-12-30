---
id: Q082
title: 玉山金、三商、三商壽 2025-11-05 停牌（併購重大訊息）前後股價怎麼走？日 K、估值、法人三張表對停牌日的處理一致嗎：日 K 成交 0 且沒有價格、估值回溯到前一個交易日、法人買賣超是 NULL 不是 0？
strategy: event              # §5.1 事件（併購公告）
status: passing
stocks: ["2884", "2905", "2867"]
window: {since: 2025-11-04, until: 2025-11-06}
pop_tables: [ohlcv_daily, company_valuation, institutional_net_buy_sell]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）；2867 的日 K、估值 Q075、Q078 已補
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2884", "2905", "2867"]}
    order_by: ["month_start_date"]
    since: 2025-11-01
    until: 2025-11-01
    budget: 3                # TWSE STOCK_DAY 單股單月
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2884", "2905", "2867"]}
    order_by: ["valuation_date"]
    since: 2025-11-05
    until: 2025-11-05
    budget: 3
  - seed: institutional_monthly_list
    filters: {stk_code: ["2884", "2905", "2867"]}
    order_by: ["month_start_date"]
    since: 2025-11-05
    until: 2025-11-05
    budget: 3                # TWSE T86 日檔 1 次
issues: []
last_run: 2026-12-31
---

## 決策情境
事件研究：證交所 2025-11-04 晚間公告玉山金（2884，收購方）、三商（2905，三商壽母公司）、三商壽（2867，被收購方）「有重大訊息待公布」，11-05 全天停牌，當天董事會通過玉山金以股份轉換併購三商壽，11-06 復牌（Yahoo 股市「敲定併購案細節 玉山金、三商、三商壽 11/5 暫停交易」，2026-12-05 取得）。停牌前收盤（11-04）到復牌收盤（11-06）的報酬：上漲 → 市場正面解讀，下跌 → 負面解讀。

**回測時停牌日最容易出錯**：日 K 若把停牌日填成前一天的價格，報酬與波動會被稀釋；法人表若把停牌填成 0，「外資連續賣超天數」會被打斷；估值若用停牌日當資料日，會以為當天有成交價。

邊界案例：
- 三檔同一天停牌；2884 是金控（收購方），2905 是一般公司（賣方母公司）。
- 停牌日 MI_INDEX 仍列出三檔，成交 0、價格是 `--`。
- 估值表（BWIBBU）在停牌日的行為由 adapter 回溯到最近有資料的日子（2867 已知是 11-04，Q079 分流時看到）。

## 決策 SQL
```sql
SELECT b.stk_code, b.close AS close_1104, a.close AS close_1106, round(100.0 * (a.close / b.close - 1), 2) AS ret_pct,
       CASE WHEN a.close IS NULL OR b.close IS NULL THEN '資料不足' WHEN a.close > b.close THEN '正面解讀' ELSE '負面解讀' END AS signal
FROM pop.ohlcv_daily b JOIN pop.ohlcv_daily a ON a.stk_code = b.stk_code AND a.trade_date = DATE '2025-11-06'
WHERE b.stk_code IN ('2884','2905','2867') AND b.trade_date = DATE '2025-11-04'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 11-04、11-05、11-06 三天的收盤價與成交股數 = 證交所每日收盤行情（MI_INDEX）；停牌日成交 0、收盤是 NULL
golden 取自 `twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=<日>&type=ALLBUT0999&response=json`（2026-12-05 取得）；管線的歷史日 K 走 STOCK_DAY（Q078 C1 同一做法）。停牌日 MI_INDEX 的價格是 `--`，golden 用 NULL。
```sql
WITH golden(stk_code, d, close, volume) AS (VALUES
  ('2884', DATE '2025-11-04', 30.30, 53657172), ('2884', DATE '2025-11-05', NULL, 0), ('2884', DATE '2025-11-06', 29.95, 80792243),
  ('2905', DATE '2025-11-04', 14.15, 1230878),  ('2905', DATE '2025-11-05', NULL, 0), ('2905', DATE '2025-11-06', 14.90, 9122613),
  ('2867', DATE '2025-11-04', 7.13, 15970089),  ('2867', DATE '2025-11-05', NULL, 0), ('2867', DATE '2025-11-06', 7.21, 76900219)
)
SELECT g.stk_code, g.d, o.close, g.close AS twse_close, o.volume, g.volume AS twse_volume
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 9）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE stk_code IN ('2884','2905','2867') AND trade_date BETWEEN DATE '2025-11-04' AND DATE '2025-11-06'
```

### C2 validity — 成交 0 的日 K 沒有開高低收；成交超過 2 張的日 K 一定有收盤價（全表；只有零股或盤後交易的日子官方不給收盤價，上櫃成交股數以千股計）
停牌或無成交日的價格欄若被填成前一天的值，報酬、波動、均線都會被稀釋。出題時全表 527 列、成交 0 的 1 列（2867 2025-11-05）、0 違規。
```sql
SELECT stk_code, trade_date, open, high, low, close, volume, transaction_count FROM pop.ohlcv_daily
WHERE (volume = 0 AND (open IS NOT NULL OR high IS NOT NULL OR low IS NOT NULL OR close IS NOT NULL))
   OR (volume > 2000 AND close IS NULL)
```

### C3 point-in-time — 停牌日的估值列：資料日 = 停牌前最後一個交易日 11-04、收盤價 = 當天日 K 收盤（三檔）
as_of 2025-11-05 那天沒有成交價；估值若標成 11-05 的資料日，回測會以為停牌日有成交。收盤價對日 K（STOCK_DAY vs BWIBBU_d，兩個 endpoint）。
```sql
SELECT s.stk_code, v.data_date, v.close_price, o.close AS ohlcv_close_1104
FROM unnest(ARRAY['2884','2905','2867']) AS s(stk_code)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = DATE '2025-11-05'
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = s.stk_code AND o.trade_date = DATE '2025-11-04'
WHERE v.data_date IS DISTINCT FROM DATE '2025-11-04' OR v.close_price IS DISTINCT FROM o.close
```

### C4 internal — 停牌日三張表一致：日 K 成交 0 ⇔ 法人列存在但全欄 NULL（不是 0），而且 raw 的 reason 不是上游失敗（三檔）
T86 不列停牌股（Q079 分流），法人表應該是「有列、沒值」；填成 0 會讓「連續賣超天數」被打斷，標成 `upstream_error` 會被 `retry_failed.py` 一直重打。
```sql
SELECT s.stk_code, o.volume, i.as_of AS inst_as_of, i.foreign_investors_net_buy_sell, i.total_institutional_net_buy_sell,
       r.institutional_net_buy_sell->>'reason' AS raw_reason
FROM unnest(ARRAY['2884','2905','2867']) AS s(stk_code)
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = s.stk_code AND o.trade_date = DATE '2025-11-05'
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = s.stk_code AND i.as_of = DATE '2025-11-05'
LEFT JOIN pop.raw_institutional_net_buy_sell r ON r.stk_code = s.stk_code AND r.as_of = DATE '2025-11-05'
WHERE o.volume IS DISTINCT FROM 0 OR i.as_of IS NULL
   OR i.foreign_investors_net_buy_sell IS NOT NULL OR i.total_institutional_net_buy_sell IS NOT NULL
   OR r.institutional_net_buy_sell->>'reason' IS NOT NULL
```

### C5 completeness — 三檔 2025-11 的日 K 日期集合相同，停牌日是「有列、成交 0」不是缺列
三檔在同一個交易所、同一天停牌與復牌，每個交易日都該各有一列；停牌日缺列的話，C2、C4 都看不到它（缺列和成交 0 對回測的意義不同：前者看起來像假日）。
```sql
WITH d AS (SELECT DISTINCT trade_date FROM pop.ohlcv_daily
           WHERE stk_code IN ('2884','2905','2867') AND trade_date BETWEEN DATE '2025-11-01' AND DATE '2025-11-30'
           UNION SELECT DATE '2025-11-05')
SELECT s.stk_code, d.trade_date FROM unnest(ARRAY['2884','2905','2867']) AS s(stk_code) CROSS JOIN d
WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = s.stk_code AND o.trade_date = d.trade_date)
```

## 已知限制
- 只有一次停牌事件、三檔；處置股（分盤交易）與全額交割股不在本題。
- 報酬只看 11-04 → 11-06 收盤，沒有扣大盤。
- 停牌日是新聞查到的，寫死在 SQL。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：試跑抓到 `WARN §5.2`，補 C5；2867 的日 K 與估值已在庫（C1 3／3 對上），2884、2905 還沒爬，C1、C3、C4 FAIL；C2 全表 0 違規 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q082.md) | 第一次執行；C1 9／9；三表停牌處理一致；2867 +1.12%、2905 +5.30% 正面，2884 −1.16% 負面 |
| 2026-12-21 | PASS 5／5 | [r143](../runs/2026-12-21_Q082_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 5 列 |
| 2026-12-31 | 5／5 PASS | [run](../runs/2026-12-31_Q082_r162.md) | 第 162 輪：C2 改成接受只有零股或盤後交易、官方不給收盤價的日子 |
