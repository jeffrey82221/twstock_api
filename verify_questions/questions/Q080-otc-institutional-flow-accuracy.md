---
id: Q080
title: 環球晶、世界、穩懋、元太（上櫃）近兩個取樣日外資都賣超嗎？上櫃法人買賣超對得上櫃買中心三大法人明細、各法人加總等於合計、每個取樣日都有嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["6488", "5347", "3105", "8069"]
window: {since: 2026-09-05, until: 2026-11-05}
pop_tables: [institutional_net_buy_sell]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: institutional_monthly_list
    filters: {stk_code: ["6488", "5347", "3105", "8069"]}
    order_by: ["month_start_date"]
    since: 2026-09-05
    until: 2026-11-05
    budget: 12               # 4 檔 × 3 個取樣日（TPEx dailyTrade 日檔跨股共用，3 次）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05。四檔上櫃半導體／電子股，2026-10-05、11-05 兩個取樣日外資都賣超 → 籌碼轉弱，降低權重；兩天都買超 → 法人連買，列入觀察；其餘不判斷。

邊界案例：
- 2026-09-05 是週六，取樣回溯到 09-04（I007）。
- 上櫃的「外資自營商」幾乎都是 0；自營商分「自行買賣」與「避險」兩欄，合計另有一欄。
- 6488 11-05 外資買超、投信大賣（−2,126,810 股），三大法人合計是負的：只看合計會誤判外資方向。

## 決策 SQL
```sql
WITH r AS (
  SELECT stk_code, as_of, foreign_investors_net_buy_sell AS f FROM pop.institutional_net_buy_sell
  WHERE stk_code IN ('6488','5347','3105','8069') AND as_of IN (DATE '2026-10-05', DATE '2026-11-05')
)
SELECT stk_code, count(*) AS n_days, count(*) FILTER (WHERE f < 0) AS sell_days, count(*) FILTER (WHERE f > 0) AS buy_days,
       CASE WHEN count(*) < 2 THEN '資料不足' WHEN count(*) FILTER (WHERE f < 0) = 2 THEN '降低權重'
            WHEN count(*) FILTER (WHERE f > 0) = 2 THEN '列入觀察' ELSE '不判斷' END AS signal
FROM r GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上櫃外資（不含外資自營）、外資自營、投信、自營商自行、自營商避險、三大法人合計 = 櫃買中心三大法人買賣明細（舊版查詢介面），完全相等
golden 取自 `tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&se=EW&t=D&d=115/10/05`（與 `d=115/11/05`）的 JSON（2026-12-05 取得）；管線走新版 `www/zh-tw/insti/dailyTrade`（`app/institutional_source.py`）。同一份統計的另一個查詢介面（README §7.1 accuracy 來源第 1 項；Q040 C1 是上市版，本題第一次驗上櫃）。抓得到上櫃 adapter 的欄位錯位（TPEx 一列 24 欄，外資／外資自營／外資合計三組相鄰）、千分位、上市／上櫃混用；抓不到 TPEx 本身的錯，新舊介面若共用同一份後端資料，也抓不到後端的錯（已知限制）。
```sql
WITH golden(stk_code, trade_date, foreign_inv, foreign_dlr, trust, dealer_prop, dealer_hedge, total) AS (VALUES
  ('6488', DATE '2026-10-05',    444353, 0,   248200, -202807, -326950,   162796),
  ('5347', DATE '2026-10-05',  -2851652, 0,   350024,   64000, -108678, -2546306),
  ('3105', DATE '2026-10-05',   9741607, 0,  1023000, 1256554, -443936, 11577225),
  ('8069', DATE '2026-10-05',    -87627, 0,    -6000,   64778,   68155,    39306),
  ('6488', DATE '2026-11-05',   1544525, 0, -2126810,  108207,  -18710,  -492788),
  ('5347', DATE '2026-11-05',  -3644501, 0,  1228744,   10000,   -8948, -2414705),
  ('3105', DATE '2026-11-05',   -543505, 0,   658343, -216727,  -90748,  -192637),
  ('8069', DATE '2026-11-05',   -407797, 0,   449427,  -97626,  -30898,   -86894)
)
SELECT g.stk_code, g.trade_date, i.foreign_investors_net_buy_sell, g.foreign_inv, i.investment_trust_net_buy_sell, g.trust,
       i.dealers_proprietary_net_buy_sell, g.dealer_prop, i.dealers_hedge_net_buy_sell, g.dealer_hedge,
       i.total_institutional_net_buy_sell, g.total
FROM golden g
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = g.stk_code AND i.trade_date = g.trade_date
WHERE i.stk_code IS NULL
   OR i.foreign_investors_net_buy_sell IS DISTINCT FROM g.foreign_inv
   OR i.foreign_dealers_net_buy_sell IS DISTINCT FROM g.foreign_dlr
   OR i.investment_trust_net_buy_sell IS DISTINCT FROM g.trust
   OR i.dealers_proprietary_net_buy_sell IS DISTINCT FROM g.dealer_prop
   OR i.dealers_hedge_net_buy_sell IS DISTINCT FROM g.dealer_hedge
   OR i.total_institutional_net_buy_sell IS DISTINCT FROM g.total
```
可比對列數（預期 8）：
```sql
SELECT count(*) FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('6488','5347','3105','8069') AND trade_date IN (DATE '2026-10-05', DATE '2026-11-05')
```

### C2 internal — 外資＋外資自營＋投信＋自營商（自行＋避險）= 三大法人合計，且自營商 = 自行＋避險（四檔窗口內）
TPEx 的合計欄是上游給的，各法人欄也是上游給的，adapter 沒有互算（`app/institutional_source.py`），所以加總關係不是必定成立（README §7.2「兩邊要獨立」）。抓得到某一欄被解析成別欄（例：外資合計被當成外資）。
```sql
SELECT stk_code, trade_date, foreign_investors_net_buy_sell, foreign_dealers_net_buy_sell, investment_trust_net_buy_sell,
       dealers_net_buy_sell, dealers_proprietary_net_buy_sell, dealers_hedge_net_buy_sell, total_institutional_net_buy_sell
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('6488','5347','3105','8069') AND as_of BETWEEN DATE '2026-09-05' AND DATE '2026-11-05'
  AND (foreign_investors_net_buy_sell + foreign_dealers_net_buy_sell + investment_trust_net_buy_sell + dealers_net_buy_sell
         IS DISTINCT FROM total_institutional_net_buy_sell
       OR dealers_proprietary_net_buy_sell + dealers_hedge_net_buy_sell IS DISTINCT FROM dealers_net_buy_sell)
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('6488','5347','3105','8069') AND as_of BETWEEN DATE '2026-09-05' AND DATE '2026-11-05'
  AND total_institutional_net_buy_sell IS NOT NULL
```

### C3 completeness — 四檔 × 3 個取樣日（09-05、10-05、11-05）都有一列，交易日不晚於取樣日（期待集合 LEFT JOIN）
```sql
SELECT s.stk_code, d.as_of, i.trade_date, i.foreign_investors_net_buy_sell
FROM unnest(ARRAY['6488','5347','3105','8069']) AS s(stk_code)
CROSS JOIN (VALUES (DATE '2026-09-05'), (DATE '2026-10-05'), (DATE '2026-11-05')) AS d(as_of)
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = s.stk_code AND i.as_of = d.as_of
WHERE i.foreign_investors_net_buy_sell IS NULL OR i.trade_date > d.as_of
```

## 已知限制
- golden 和管線都是櫃買中心，只是新舊兩個查詢介面；若兩者共用同一份後端資料，C1 只驗得到 adapter，驗不到 TPEx 本身。
- 只驗兩個取樣日；09-05（回溯到 09-04）只驗存在與加總。
- 外資自營在四檔兩天都是 0，C1 對這一欄沒有鑑別力。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；還沒爬，C1、C2 可比對 0（INCONCLUSIVE）、C3 12 列 FAIL（還沒爬）；沒有 WARN §5.2；dry-run 12 |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q080.md) | 第一次執行；C1 8 列 × 7 欄全同；5347、8069 降低權重，6488 列入觀察 |
| 2026-12-21 | PASS 3／3 | [r143](../runs/2026-12-21_Q080_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 6 列 |
