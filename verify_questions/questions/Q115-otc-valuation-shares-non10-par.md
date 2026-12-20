---
id: Q115
title: 環球晶、寶雅*、世紀*、長科*、智通*（上櫃）2026-12-05 的市值有沒有超過 100 億（中型股以上）？個股估值的估計股數、市值對得上經濟部商工登記（GCIS）與櫃買中心的發行股數嗎？股數是整數、五檔都有估值嗎？
strategy: valuation          # §5.1 估值（上櫃面額非 10 元的邊界；Q113 的上櫃版）
status: passing
stocks: ["6488", "5904", "5314", "6548", "8932"]
window: {since: 2026-12-05, until: 2026-12-05}
pop_tables: [company_valuation]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["6488", "5904", "5314", "6548", "8932"], valuation_date: ["2026-12-05"]}
    budget: 5                # TPEx 2026-12-04 日檔；6488 已在庫
issues: [I050]
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 2026-12-05。市值 ≥ 100 億元 → 「中型股以上」，可進中型股組合；否則「小型股」，部位上限減半。市值用個股估值（`company_valuation.market_cap`）。

**品質目的**：[Q113](Q113-valuation-shares-non10-par.md) 驗上市的面額問題（`estimated_shares = paid_in_capital / 10`）。上櫃走同一個公式。櫃買中心 OpenAPI `mopsfin_t187ap03_O` 有「普通股每股面額」與「發行股數」（`IssueShares`）：出題時（2026-12-20 下載）上櫃 903 家裡 17 家面額不是 10 元，含 0.5 元（5314 世紀*）、0.4 元（6548 長科*）。另一個介面：經濟部商工登記 GCIS 公司登記基本資料的「已發行股份總數」（`Equity_Amt`），用統一編號查。GCIS 的 `Share_Val`（面額）是整數（0.5、0.4 元顯示 0，2.5 元顯示 2），不能用。

出題時直接呼叫 `/api/company-valuation?date=2026-12-05`（資料日 12-04）：

| 股票 | 面額 | 實收資本額 | GCIS 已發行股數 | API 估計股數 | 倍數 | API 市值（億） | 收盤 × 發行股數（億） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 6488 | 10 | 5,281,137,250 | 528,113,725 | 528,113,725 | 1 | 3,052.5 | 3,052.5 |
| 5904 | 1 | 1,064,438,260 | 1,064,438,260 | 106,443,826 | 1/10 | 74.3 | 743.0 |
| 5314 | 0.5 | 601,730,000 | 1,203,460,000 | 60,173,000 | 1/20 | 12.3 | 245.5 |
| 6548 | 0.4 | 380,185,880 | 950,464,700 | 38,018,588 | 1/25 | 23.9 | 596.9 |
| 8932 | 2.5 | 1,065,032,880 | 426,013,152 | 106,503,288 | 1/4 | 54.3 | 217.3 |

GCIS 已發行股數與櫃買中心 `IssueShares` 五檔相同。預期：5904、5314、6548、8932 真實市值都超過 100 億（中型股以上），用 API 市值都判成「小型股」；C1、C2 FAIL 4。

## 決策 SQL
```sql
SELECT DISTINCT stk_code, data_date, close_price, estimated_shares, round(market_cap / 1e8, 1) AS market_cap_e8,
       CASE WHEN market_cap IS NULL THEN '資料不足'
            WHEN market_cap >= 1e10 THEN '中型股以上'
            ELSE '小型股' END AS signal
FROM pop.company_valuation
WHERE stk_code IN ('6488','5904','5314','6548','8932') AND as_of = DATE '2026-12-05'
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 估計股數 = GCIS 已發行股數（容許 1%：庫藏股、增減資時差）
golden：GCIS `5F64D864-61CB-4D0D-8AD9-492047CC1EA6` 的 `Equity_Amt`（2026-12-20 下載）。
```sql
WITH g(stk_code, shares) AS (VALUES
  ('6488', 528113725::numeric), ('5904', 1064438260), ('5314', 1203460000), ('6548', 950464700), ('8932', 426013152))
SELECT g.stk_code, v.estimated_shares, g.shares, round(v.estimated_shares / g.shares, 4) AS ratio
FROM g JOIN (SELECT DISTINCT stk_code, estimated_shares FROM pop.company_valuation WHERE as_of = DATE '2026-12-05') v USING (stk_code)
WHERE v.estimated_shares IS NULL OR abs(v.estimated_shares / g.shares - 1) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.company_valuation
WHERE stk_code IN ('6488','5904','5314','6548','8932') AND as_of = DATE '2026-12-05' AND close_price IS NOT NULL
```

### C2 accuracy — 市值 = 12-04 收盤 × GCIS 已發行股數（容許 1%）
```sql
WITH g(stk_code, shares) AS (VALUES
  ('6488', 528113725::numeric), ('5904', 1064438260), ('5314', 1203460000), ('6548', 950464700), ('8932', 426013152))
SELECT g.stk_code, v.close_price, v.market_cap, v.close_price * g.shares AS expected_cap
FROM g JOIN (SELECT DISTINCT stk_code, close_price, market_cap FROM pop.company_valuation WHERE as_of = DATE '2026-12-05') v USING (stk_code)
WHERE v.market_cap IS NULL OR abs(v.market_cap / (v.close_price * g.shares) - 1) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.company_valuation
WHERE stk_code IN ('6488','5904','5314','6548','8932') AND as_of = DATE '2026-12-05' AND close_price IS NOT NULL
```

### C3 precision — 五檔：估計股數是整數
```sql
SELECT DISTINCT stk_code, estimated_shares FROM pop.company_valuation
WHERE stk_code IN ('6488','5904','5314','6548','8932') AND as_of = DATE '2026-12-05'
  AND estimated_shares IS NOT NULL AND estimated_shares <> trunc(estimated_shares)
```

### C4 completeness — 五檔 2026-12-05 都有估值列、有收盤價
```sql
SELECT s.stk_code FROM unnest(ARRAY['6488','5904','5314','6548','8932']) s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.company_valuation v WHERE v.stk_code = s.stk_code AND v.as_of = DATE '2026-12-05' AND v.close_price IS NOT NULL)
```

## 已知限制
- 與 Q113 同一個根因（`app/valuation_source.py` 的面額 10 元慣例）；兩題一起開一個 issue。
- 4157 太景*-KY 面額美元 0.001、實收資本額 20,766,551 元、發行股數 711,833,575，單位不一致，不在本題。
- C3 只看五檔：這四檔的實收資本額除以 10 剛好是整數，所以不會出現半股（全表的半股見 Q113 C3）；股數錯由 C1 抓。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 126 輪）：SQL 都可執行、沒有 WARN §5.2；5904、5314、6548、8932 的 12-05 估值還沒爬：C4 FAIL 4、C1、C2 可比對 1／5 0 違規（6488 面額 10 元）、C3 0 違規；dry-run company_valuation_monthly_list 4；golden GCIS Equity_Amt（= 櫃買中心 IssueShares），2026-12-20 下載；出題時直接呼叫 API，四檔估計股數是發行股數的 1/10、1/20、1/25、1/4 |
| 2026-12-21 | FAIL（C1 4、C2 4） | [r130](../runs/2026-12-21_Q115_r130.md) | 第一次正式執行（第 130 輪，使用者指定）：補爬 4 列；股數是 GCIS 的 1/10、1/20、1/25、1/4，4 檔真實市值 217 ～ 743 億都判成「小型股」；併入 [I050](../issues/I050-company-valuation-shares-par-value-convention.md) |
| 2026-12-21 | PASS（4／4） | [r132](../runs/2026-12-21_Q115_r132.md) | 修復同步（第 132 輪）：I050 修後 C1、C2 PASS；四檔改判中型股以上；I050 closed |
