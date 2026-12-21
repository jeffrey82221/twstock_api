---
id: Q113
title: 台積電、國巨*、矽力*-KY、長華*、愛普* 2026-12-05 的市值有沒有超過 5,000 億（大型權值股）？個股估值的估計股數、市值對得上證交所 MI_QFIIS 當天的發行股數嗎？股數是整數、市值 = 收盤 × 股數、五檔都有估值嗎？
strategy: valuation          # §5.1 估值（面額非 10 元的邊界）
status: passing
stocks: ["2330", "2327", "6415", "8070", "6531"]
window: {since: 2026-12-05, until: 2026-12-05}
pop_tables: [company_valuation]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2327", "6415", "8070", "6531"], valuation_date: ["2026-12-05"]}
    budget: 5                # TWSE BWIBBU_d 2026-12-04 日檔（已快取）；2330 已在庫
issues: [I050]
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 2026-12-05。市值 ≥ 5,000 億元 → 「大型權值股」，用大型股的部位上限；否則「中小型股」。市值用個股估值（`company_valuation.market_cap`）。

**品質目的**：個股估值的 `estimated_shares` 是 `paid_in_capital / 10`（`app/valuation_source.py`「台股面額慣例」），程式註解寫了面額不是 10 元的股票會偏差，但從沒有驗過偏多少、有沒有股票踩到。證交所 OpenAPI `t187ap03_L` 的「普通股每股面額」：上市 1,102 家裡 22 家不是 10 元（例：國巨*、矽力*-KY 2.5 元，愛普* 5 元，長華*、可寧衛* 1 元，無面額 2 家，外幣 DR 3 家）。證交所 MI_QFIIS 的「發行股數」是當天實際的普通股數（大盤估值 I033 修後就用它），是另一個介面。大盤彙總已改用 MI_QFIIS，個股估值沒有。

出題時（2026-12-20）直接呼叫 `/api/company-valuation?date=2026-12-05`（資料日 12-04）：

| 股票 | 面額 | 實收資本額 | MI_QFIIS 發行股數（12-04） | API 估計股數 | 倍數 | API 市值（億） | 收盤 × 發行股數（億） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2330 | 10 | 259,323,649,700 | 25,932,364,970 | 25,932,364,970 | 1 | 586,071 | 586,071 |
| 2327 | 2.5 | 5,157,821,155 | 2,063,128,462 | 515,782,115.5 | 1/4 | 1,981 | 7,922 |
| 6415 | 2.5 | 975,907,322 | 388,948,107 | 97,590,732.2 | 1/4 | 329 | 1,311 |
| 8070 | 1 | 725,648,455 | 725,648,455 | 72,564,845.5 | 1/10 | 34 | 342 |
| 6531 | 5 | 889,956,935 | 178,012,724 | 88,995,693.5 | 1/2 | 492 | 984 |

預期：2327 國巨* 真實市值 7,922 億應為「大型權值股」，用 API 市值 1,981 億會判成「中小型股」；C1、C2 會 FAIL（I036 與 I033 之外、面額這一項還沒處理）。

## 決策 SQL
```sql
SELECT DISTINCT stk_code, data_date, close_price, estimated_shares, round(market_cap / 1e8) AS market_cap_e8,
       CASE WHEN market_cap IS NULL THEN '資料不足'
            WHEN market_cap >= 5e11 THEN '大型權值股'
            ELSE '中小型股' END AS signal
FROM pop.company_valuation
WHERE stk_code IN ('2330','2327','6415','8070','6531') AND as_of = DATE '2026-12-05'
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 估計股數 = 證交所 MI_QFIIS 2026-12-04 發行股數（容許 1%：未扣庫藏股、增減資時差）
golden：`https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS?date=20261204&selectType=ALLBUT0999&response=json`（2026-12-20 下載）。
```sql
WITH g(stk_code, shares) AS (VALUES
  ('2330', 25932364970::numeric), ('2327', 2063128462), ('6415', 388948107), ('8070', 725648455), ('6531', 178012724))
SELECT g.stk_code, v.estimated_shares, g.shares, round(v.estimated_shares / g.shares, 4) AS ratio
FROM g JOIN (SELECT DISTINCT stk_code, estimated_shares FROM pop.company_valuation WHERE as_of = DATE '2026-12-05') v USING (stk_code)
WHERE v.estimated_shares IS NULL OR abs(v.estimated_shares / g.shares - 1) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.company_valuation
WHERE stk_code IN ('2330','2327','6415','8070','6531') AND as_of = DATE '2026-12-05' AND close_price IS NOT NULL
```

### C2 accuracy — 市值 = 12-04 收盤 × MI_QFIIS 發行股數（容許 1%）
```sql
WITH g(stk_code, shares) AS (VALUES
  ('2330', 25932364970::numeric), ('2327', 2063128462), ('6415', 388948107), ('8070', 725648455), ('6531', 178012724))
SELECT g.stk_code, v.close_price, v.market_cap, v.close_price * g.shares AS expected_cap
FROM g JOIN (SELECT DISTINCT stk_code, close_price, market_cap FROM pop.company_valuation WHERE as_of = DATE '2026-12-05') v USING (stk_code)
WHERE v.market_cap IS NULL OR abs(v.market_cap / (v.close_price * g.shares) - 1) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.company_valuation
WHERE stk_code IN ('2330','2327','6415','8070','6531') AND as_of = DATE '2026-12-05' AND close_price IS NOT NULL
```

### C3 precision — 全表：估計股數是整數（沒有半股）
`paid_in_capital / 10` 在實收資本額不是 10 的倍數時會出現小數股（面額 1、2.5、5 元的公司），股數本身就錯。
```sql
SELECT DISTINCT stk_code, as_of, estimated_shares FROM pop.company_valuation
WHERE estimated_shares IS NOT NULL AND estimated_shares <> trunc(estimated_shares)
```

### C4 consistency — 全表：市值 = 收盤 × 估計股數（相對誤差 < 1e-9）
```sql
SELECT DISTINCT stk_code, as_of, close_price, estimated_shares, market_cap FROM pop.company_valuation
WHERE market_cap IS NOT NULL AND close_price > 0 AND estimated_shares > 0
  AND abs(market_cap / (close_price * estimated_shares) - 1) > 1e-9
```

### C5 completeness — 五檔 2026-12-05 都有估值列、有收盤價
```sql
SELECT s.stk_code FROM unnest(ARRAY['2330','2327','6415','8070','6531']) s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.company_valuation v WHERE v.stk_code = s.stk_code AND v.as_of = DATE '2026-12-05' AND v.close_price IS NOT NULL)
```

### C6 cross-source — 全表：估計股數 = 外資持股表同一天的發行股數（MI_QFIIS／TPEx qfii，容許 1%；I050 復發防線）
兩張表都是交易所公布的當天發行股數，但 `company_valuation` 走估值 endpoint、`foreign_ownership` 走外資持股 endpoint；修前 114 列可比對裡 60 列差 > 1%（6488 增資前多 10 ～ 21%）。
```sql
SELECT v.stk_code, v.data_date, v.estimated_shares, f.issued_shares
FROM (SELECT DISTINCT stk_code, data_date, estimated_shares FROM pop.company_valuation) v
JOIN (SELECT DISTINCT stk_code, data_date, issued_shares FROM pop.foreign_ownership WHERE issued_shares > 0) f USING (stk_code, data_date)
WHERE abs(v.estimated_shares / f.issued_shares - 1) > 0.01
```
可比對列數：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, data_date, estimated_shares FROM pop.company_valuation) v
JOIN (SELECT DISTINCT stk_code, data_date, issued_shares FROM pop.foreign_ownership WHERE issued_shares > 0) f USING (stk_code, data_date)
```

### C7 validity — 全表：股數資料起點（上市 2004-02-11、上櫃 2007-05-02）以後的估值列，股數都取自當天發行股數，沒有退回「實收資本額 ÷ 10」
```sql
SELECT DISTINCT v.stk_code, v.data_date, v.calculation_method
FROM pop.company_valuation v JOIN pop.company_basic_info_list b USING (stk_code)
WHERE v.calculation_method LIKE '%paid_in_capital / 10%'
  AND v.data_date >= CASE WHEN b.market = '上櫃' THEN DATE '2007-05-02' ELSE DATE '2004-02-11' END
```

## 已知限制
- C7：當天 MI_QFIIS／TPEx qfii 日檔真的沒有某檔時，API 會合法退回 ÷ 10；C7 出現違規時先查那天的日檔，日檔有該股才是 I050 復發。
- C6 只能比對 `foreign_ownership` 也有取樣的（股票, 資料日）。
- 容許 1%：MI_QFIIS 的發行股數含庫藏股；有增減資時 MI_QFIIS 與實收資本額可能差幾天。面額錯是 2 ～ 10 倍的差，不會被 1% 吸收。
- 只驗上市；上櫃的面額（`mopsfin_t187ap03_O`）沒有面額欄，要從別的介面查。
- 外幣面額的 DR（9103、910322、9105）與無面額股（6969、7812）不在本題。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 122 輪）：SQL 都可執行、沒有 WARN §5.2；2327、6415、8070、6531 的 12-05 估值還沒爬：C5 FAIL 4、C1、C2 可比對 1／5 0 違規（2330 面額 10 元）、C3、C4 全表 0 違規；dry-run company_valuation_monthly_list 4；golden MI_QFIIS 2026-12-04、t187ap03_L 面額，2026-12-20 下載；出題時直接呼叫 API，四檔估計股數是發行股數的 1/4、1/4、1/10、1/2（見品質目的） |
| 2026-12-21 | FAIL（C1 4、C2 4、C3 4） | [r129](../runs/2026-12-21_Q113_r129.md) | 第一次正式執行（第 129 輪，使用者指定）：補爬 4 列；股數是 MI_QFIIS 的 1/4、1/4、1/10、1/2，2327 市值 1,981 億 vs 7,922 億（應為大型權值股）；開 [I050](../issues/I050-company-valuation-shares-par-value-convention.md)（S1） |
| 2026-12-21 | PASS（7／7） | [r132](../runs/2026-12-21_Q113_r132.md) | 修復同步（第 132 輪）：I050 修後 C1 ～ C3 PASS；新增 C6（全表估計股數 = 外資持股表發行股數，114 列）、C7（股數起點後沒有退回 ÷ 10）復發防線；2327 改判大型權值股；I050 closed |
