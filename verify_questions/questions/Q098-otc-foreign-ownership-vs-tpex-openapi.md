---
id: Q098
title: 環球晶、大拓-KY、霹靂、大略-KY（上櫃）在 2026-12-05 取樣日，外資還能再買多少？外資持股的發行股數、持股、可投資股數與上限，對得上櫃買中心 OpenAPI 的僑外資持股比例排行表嗎？可投資股數＝上限股數－已持有（禁止投資的股票為 0）嗎？
strategy: chips              # §5.1 籌碼
status: passing
stocks: ["6488", "8455", "8450", "4804"]
window: {since: 2026-12-05, until: 2026-12-05}
pop_tables: [foreign_ownership]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["6488", "8455", "8450", "4804"]}
    order_by: ["month_start_date"]
    since: 2026-12-05
    until: 2026-12-05
    budget: 4                # 1 個取樣日 × 4 檔；TPEx qfii 全上櫃日檔跨股共用，上游約 1 次
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T = 2026-12-05 取樣日（週六，資料日回溯到 12-04；只用 `data_date ≤ T`）。外資尚可投資比率 < 5 個百分點（或禁止投資）→ 「外資買盤空間受限」，外資買超不當追價理由；外資持股比 ≥ 30% 且尚有空間 → 「外資主導」，列入籌碼觀察；其餘不動作。

**品質目的**：上櫃外資持股走 `app/foreign_ownership_source.py` 的 TPEx `insti/qfii` 網頁 JSON（I006），準確性只有上市的 [Q070](Q070-foreign-ownership-top20-twse.md)（TWSE 前二十名）。這題的 golden 是櫃買中心 **OpenAPI** `tpex_3insti_qfii`（上櫃僑外資及陸資持股比例排行表，901 檔，2026-12-05 下載，`Date` = 1151204），和管線打的網頁端點是不同管道。4 檔各帶一個邊界：

邊界案例：
- 8450 霹靂：法令投資上限 **49.99%**（不是 100%），可投資股數 = ⌊發行股數 × 49.99%⌋ − 已持有 = 25,500,613。
- 4804 大略-KY：備註「**禁止投資**」，可投資股數 0、可投資比率 0%，但上限仍寫 100%、已持有 5,111,222 股（7.09%）：C2 的恆等式對它不成立，要看 `change_reason`。
- 8455 大拓-KY：外資持股 87.78%（上櫃第 1 名），KY 股上限 100%。
- 6488 環球晶：Q004 第 96 輪已爬（30.17%），作為對照。
- 2026-12-05 是週六：`data_date` 應回溯到 12-04（週五）。

## 決策 SQL
```sql
SELECT s.stk_code, f.data_date, f.foreign_investment_ratio_pct, f.foreign_investment_available_ratio_pct,
       f.foreign_investment_limit_ratio_pct, f.change_reason,
       CASE WHEN f.stk_code IS NULL THEN '資料不足'
            WHEN f.change_reason LIKE '%禁止投資%' OR f.foreign_investment_available_ratio_pct < 5 THEN '外資買盤空間受限'
            WHEN f.foreign_investment_ratio_pct >= 30 THEN '外資主導（列入觀察）'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['6488','8455','8450','4804']) AS s(stk_code)
LEFT JOIN pop.foreign_ownership f ON f.stk_code = s.stk_code AND f.as_of = DATE '2026-12-05' AND f.data_date <= DATE '2026-12-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2026-12-04 的發行股數、外資尚可投資股數、外資持有股數、尚可投資比率、持股比率、法令上限 = TPEx OpenAPI 排行表（股數完全相等，比率誤差 0.005）
```sql
-- golden：https://www.tpex.org.tw/openapi/v1/tpex_3insti_qfii（2026-12-05 下載，Date = 1151204）
WITH g(stk_code, issued, avail, held, avail_pct, held_pct, limit_pct) AS (VALUES
  ('6488', 528113725::bigint, 368763435::bigint, 159350290::bigint, 69.83, 30.17, 100.00),
  ('8455',  25219056::bigint,   3081740::bigint,  22137316::bigint, 12.22, 87.78, 100.00),
  ('8450',  51309947::bigint,  25500613::bigint,    149229::bigint, 49.70,  0.29,  49.99),
  ('4804',  71991920::bigint,         0::bigint,   5111222::bigint,  0.00,  7.09, 100.00)
)
SELECT g.stk_code, f.data_date, f.issued_shares, g.issued, f.foreign_investment_available_shares, g.avail,
       f.foreign_investment_shares, g.held, f.foreign_investment_available_ratio_pct, g.avail_pct,
       f.foreign_investment_ratio_pct, g.held_pct, f.foreign_investment_limit_ratio_pct, g.limit_pct
FROM g JOIN pop.foreign_ownership f ON f.stk_code = g.stk_code AND f.data_date = DATE '2026-12-04'
WHERE f.issued_shares IS DISTINCT FROM g.issued
   OR f.foreign_investment_available_shares IS DISTINCT FROM g.avail
   OR f.foreign_investment_shares IS DISTINCT FROM g.held
   OR f.foreign_investment_available_ratio_pct IS NULL OR abs(f.foreign_investment_available_ratio_pct - g.avail_pct) > 0.005
   OR f.foreign_investment_ratio_pct IS NULL OR abs(f.foreign_investment_ratio_pct - g.held_pct) > 0.005
   OR f.foreign_investment_limit_ratio_pct IS NULL OR abs(f.foreign_investment_limit_ratio_pct - g.limit_pct) > 0.005
```

可比對列數：
```sql
SELECT count(*) FROM pop.foreign_ownership
WHERE stk_code IN ('6488','8455','8450','4804') AND data_date = DATE '2026-12-04'
```

### C2 internal — 可投資股數 + 已持有 = ⌊發行股數 × 法令上限⌋（誤差不超過發行股數的 0.5%，增減資期間三個數字更新的日子不同；停止買賣時可投資股數印 0，不比）；備註禁止投資的列，可投資股數必須是 0（全表）
```sql
SELECT stk_code, as_of, data_date, issued_shares, foreign_investment_available_shares, foreign_investment_shares,
       foreign_investment_limit_ratio_pct, change_reason
FROM pop.foreign_ownership
WHERE issued_shares IS NOT NULL AND foreign_investment_available_shares IS NOT NULL
  AND foreign_investment_shares IS NOT NULL AND foreign_investment_limit_ratio_pct IS NOT NULL
  AND CASE WHEN coalesce(change_reason, '') LIKE '%禁止投資%' THEN foreign_investment_available_shares <> 0
           ELSE foreign_investment_available_shares > 0
                AND abs(foreign_investment_available_shares + foreign_investment_shares
                        - floor(issued_shares * foreign_investment_limit_ratio_pct / 100)) > greatest(1, issued_shares * 0.005) END
```

### C3 internal — 持股比率 = 已持有 ÷ 發行股數、尚可投資比率 = 可投資股數 ÷ 發行股數（誤差 0.01 個百分點，來源到小數 2 位；全表）
```sql
SELECT stk_code, as_of, data_date, foreign_investment_shares, foreign_investment_available_shares, issued_shares,
       foreign_investment_ratio_pct, foreign_investment_available_ratio_pct
FROM pop.foreign_ownership
WHERE issued_shares > 0
  AND (abs(foreign_investment_ratio_pct - 100.0 * foreign_investment_shares / issued_shares) > 0.01
       OR abs(foreign_investment_available_ratio_pct - 100.0 * foreign_investment_available_shares / issued_shares) > 0.01)
```

### C4 completeness — 4 檔在 2026-12-05 取樣日都有列，資料日回溯到 12-04（週五）
```sql
SELECT s.stk_code, f.as_of, f.data_date, f.foreign_investment_ratio_pct
FROM unnest(ARRAY['6488','8455','8450','4804']) AS s(stk_code)
LEFT JOIN pop.foreign_ownership f ON f.stk_code = s.stk_code AND f.as_of = DATE '2026-12-05'
WHERE f.stk_code IS NULL OR f.data_date IS DISTINCT FROM DATE '2026-12-04' OR f.foreign_investment_ratio_pct IS NULL
```

## 已知限制
- golden 只有 1 個交易日 × 4 檔；OpenAPI 只給最新一天，無法回補歷史日期。
- OpenAPI 與 `insti/qfii` 網頁都是櫃買中心發布，數字同源；抓得到的是 adapter 的欄位對應（可投資與已持有對調、上限欄取錯）、解析（千分位、百分號）與禁止投資備註遺失，抓不到櫃買中心本身的錯。
- 上市的同類比對見 Q070（TWSE 前二十名）；上市 MI_QFIIS 的備註欄是「異動原因」，C2 的禁止投資分支目前只會碰到上櫃。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 97 輪）：SQL 都可執行、沒有 WARN；C1 可比對 1（6488，Q004 第 96 輪已爬）0 違規；C2、C3 全表 372 列 0 違規（目前沒有禁止投資的列，C2 的禁止投資分支要爬了 4804 才會用到）；C4 FAIL 3（還沒爬）；dry-run 3；golden TPEx OpenAPI `tpex_3insti_qfii`（Date 1151204）2026-12-05 下載 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q098_r101.md) | 第一次執行（第 101 輪）：補爬外資持股 3 列；C1 4 檔 × 6 欄完全相等；C2 全表 375 列，禁止投資分支的負對照有作用（4804）；6488、8455 外資主導 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q098_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 3 列 |
| 2026-12-31 | 3／4 PASS，C2 FAIL | [run](../runs/2026-12-31_Q098_r162.md) | 第 162 輪：擴大抽樣後 → I083；誤差放寬到發行股數的 0.5% |
| 2026-12-31 | 4／4 PASS | [run](../runs/2026-12-31_Q098_r163.md) | 第 163 輪：I083 重載後通過 |
