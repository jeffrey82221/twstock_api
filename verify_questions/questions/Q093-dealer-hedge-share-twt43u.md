---
id: Q093
title: 2330、2317、2454、2882 在 2026-11-05 的自營商買超是不是八成以上來自避險部位？自營商的自行買賣＋避險＝合計、三大法人合計＝各法人加總嗎？自營商三個數字對得上證交所自營商買賣超彙總表（TWT43U）嗎？
strategy: chips              # §5.1 籌碼
status: passing
stocks: ["2330", "2317", "2454", "2882"]
window: {since: 2026-09-05, until: 2026-11-05}
pop_tables: [institutional_net_buy_sell]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: institutional_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882"]}
    order_by: ["month_start_date"]
    since: 2026-09-05
    until: 2026-11-05
    budget: 12               # 3 個取樣日 × 4 檔；TWSE T86 全市場日檔跨股共用，上游約 3 次
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-05（取樣日；只用 `trade_date ≤ T` 的列）。自營商買超時，若避險部位（發行權證後的避險買進）占自營商合計 ≥ 80% → 視為「避險盤主導」，**不**把自營商買超當成看多訊號；否則（自行買賣占比高）→ 自營商看多，列入籌碼觀察。自營商賣超 → 不動作。

**品質目的**：`institutional_net_buy_sell` 的上市列來自 TWSE T86（三大法人買賣超日報，19 欄版面，adapter 依 `fields` 名稱對應欄位）。自營商拆成「自行買賣」「避險」兩欄，欄位對錯（例：把避險和自行買賣對調、把外資自營商當成自營商）在合計欄看不出來。拿 TWSE 另一張報表 TWT43U（自營商買賣超彙總表，只列自營商，三組欄位依序是自行買賣、避險、合計）逐欄比對，兩邊是不同報表、管線外直接下載。

邊界案例：
- 2026-09-05 是週六：取樣日不是交易日，`trade_date` 應回溯到 09-04（週五），as_of 仍是 09-05（rule 7，I004）。
- 2330、2317 在 11-05 的避險買超都是自營商合計的 9 成以上（4,996,387／5,295,587、3,210,587／3,122,587，鴻海自行買賣是賣超 88,000 股，避險占比 > 100%）。
- 2454 在 11-05 自行買賣賣超 165,322 股、避險買超 304,000 股，合計只買超 138,678 股；2882 在 09-04 自營商合計買超 72,374 股，但避險是賣超 60,624 股（自行買賣與避險反向）。
- 外資自營商這 4 檔兩天都是 0：如果 adapter 把外資自營商誤放到自營商欄，C1 不會因為 0 而漏掉（自營商三欄都不是 0）。

## 決策 SQL
```sql
SELECT stk_code, as_of, trade_date, dealers_net_buy_sell, dealers_proprietary_net_buy_sell, dealers_hedge_net_buy_sell,
       round(dealers_hedge_net_buy_sell / NULLIF(dealers_net_buy_sell, 0), 3) AS hedge_share,
       CASE WHEN dealers_net_buy_sell IS NULL THEN '資料不足'
            WHEN dealers_net_buy_sell <= 0 THEN '不動作'
            WHEN dealers_hedge_net_buy_sell >= 0.8 * dealers_net_buy_sell THEN '避險盤主導（不當看多訊號）'
            ELSE '自營商看多（列入觀察）' END AS signal
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','2454','2882') AND as_of = DATE '2026-11-05' AND trade_date <= DATE '2026-11-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 自營商（自行買賣）、（避險）、合計的買賣超股數 = TWSE TWT43U（4 檔 × 2 個交易日 × 3 欄，完全相等）
```sql
-- golden：TWSE 自營商買賣超彙總表 https://www.twse.com.tw/rwd/zh/fund/TWT43U?date=YYYYMMDD&response=json
-- 2026-12-05 直接下載 20261105、20260904 兩天；欄位依序：自行買賣（買、賣、買賣超）、避險（買、賣、買賣超）、合計（買、賣、買賣超），只取三個買賣超
WITH g(stk_code, trade_date, proprietary, hedge, total) AS (VALUES
  ('2330', DATE '2026-11-05',  299200, 4996387, 5295587),
  ('2317', DATE '2026-11-05',  -88000, 3210587, 3122587),
  ('2454', DATE '2026-11-05', -165322,  304000,  138678),
  ('2882', DATE '2026-11-05',  187062, 2480176, 2667238),
  ('2330', DATE '2026-09-04',  135200,  271540,  406740),
  ('2317', DATE '2026-09-04',  822970,  547211, 1370181),
  ('2454', DATE '2026-09-04',   77248,   26044,  103292),
  ('2882', DATE '2026-09-04',  132998,  -60624,   72374)
)
SELECT g.stk_code, g.trade_date, i.dealers_proprietary_net_buy_sell, g.proprietary, i.dealers_hedge_net_buy_sell, g.hedge,
       i.dealers_net_buy_sell, g.total
FROM g JOIN pop.institutional_net_buy_sell i ON i.stk_code = g.stk_code AND i.trade_date = g.trade_date
WHERE i.dealers_proprietary_net_buy_sell IS DISTINCT FROM g.proprietary
   OR i.dealers_hedge_net_buy_sell IS DISTINCT FROM g.hedge
   OR i.dealers_net_buy_sell IS DISTINCT FROM g.total
```

可比對列數：
```sql
WITH g(stk_code, trade_date) AS (VALUES
  ('2330', DATE '2026-11-05'), ('2317', DATE '2026-11-05'), ('2454', DATE '2026-11-05'), ('2882', DATE '2026-11-05'),
  ('2330', DATE '2026-09-04'), ('2317', DATE '2026-09-04'), ('2454', DATE '2026-09-04'), ('2882', DATE '2026-09-04'))
SELECT count(*) FROM g JOIN pop.institutional_net_buy_sell i ON i.stk_code = g.stk_code AND i.trade_date = g.trade_date
```

### C2 internal — 自營商合計 = 自行買賣 + 避險；三大法人合計 = 外陸資 + 外資自營商 + 投信 + 自營商（全表，各欄都有值的列）
```sql
SELECT stk_code, as_of, market, dealers_net_buy_sell, dealers_proprietary_net_buy_sell, dealers_hedge_net_buy_sell,
       total_institutional_net_buy_sell, foreign_investors_net_buy_sell, foreign_dealers_net_buy_sell, investment_trust_net_buy_sell
FROM pop.institutional_net_buy_sell
WHERE market = '上市'
  AND (   (dealers_proprietary_net_buy_sell IS NOT NULL AND dealers_hedge_net_buy_sell IS NOT NULL AND dealers_net_buy_sell IS NOT NULL
           AND dealers_net_buy_sell <> dealers_proprietary_net_buy_sell + dealers_hedge_net_buy_sell)
       OR (foreign_investors_net_buy_sell IS NOT NULL AND foreign_dealers_net_buy_sell IS NOT NULL
           AND investment_trust_net_buy_sell IS NOT NULL AND dealers_net_buy_sell IS NOT NULL AND total_institutional_net_buy_sell IS NOT NULL
           AND total_institutional_net_buy_sell <> foreign_investors_net_buy_sell + foreign_dealers_net_buy_sell
                                                 + investment_trust_net_buy_sell + dealers_net_buy_sell))
```

### C3 point-in-time — 交易日不晚於取樣日、落後不超過 12 天（全表；春節最長休市約 9 個交易日，同 Q001 C5 門檻）
```sql
SELECT stk_code, as_of, trade_date FROM pop.institutional_net_buy_sell
WHERE trade_date IS NOT NULL AND (trade_date > as_of OR as_of - trade_date > 12)
```

### C4 completeness — 4 檔 × 3 個取樣日（09-05、10-05、11-05）都有列，而且自營商三欄都有值；09-05（週六）回溯到 09-04
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS as_of
  FROM unnest(ARRAY['2330','2317','2454','2882']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-09-05', DATE '2026-11-05', INTERVAL '1 month') AS d
)
SELECT e.stk_code, e.as_of, i.trade_date
FROM e LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = e.stk_code AND i.as_of = e.as_of
WHERE i.stk_code IS NULL OR i.dealers_net_buy_sell IS NULL OR i.dealers_proprietary_net_buy_sell IS NULL
   OR i.dealers_hedge_net_buy_sell IS NULL
   OR (e.as_of = DATE '2026-09-05' AND i.trade_date IS DISTINCT FROM DATE '2026-09-04')
```

## 已知限制
- golden 只有 2 個交易日 × 4 檔；10-05 的列只驗內部一致、時點與完整。
- TWT43U 與 T86 都是 TWSE 發布，數字來自同一套申報資料；比對抓得到的是 adapter 的欄位對應、解析與單位錯，抓不到 TWSE 本身的申報錯。
- 只驗上市（T86）；上櫃的自營商欄位（TPEx dailyTrade）見 Q080。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 89 輪）：SQL 都可執行、沒有 WARN；C1 可比對 0（INCONCLUSIVE，還沒爬）、C2 0 違規（全表上市 35 列；第一版寫成 `market = 'twse'` 是空檢查，已改）、C3 0 違規、C4 FAIL 12（還沒爬）；dry-run pending 12（T86 約 3 次）；golden TWT43U 20261105、20260904 2026-12-05 下載 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q093_r94.md) | 第一次執行（第 94 輪）：補爬法人 12 列（T86 3 天）；C1 8／8 列 × 3 欄完全相等、C2 全表上市 47 列、C4 09-05 回溯到 09-04；四檔 11-05 避險占自營商合計 93%–219% → 都是「避險盤主導」 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q093_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
