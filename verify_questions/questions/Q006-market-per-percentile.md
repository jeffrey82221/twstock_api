---
id: Q006
title: 上市大盤本益比目前在近 5 年第幾百分位？該不該降低持股？
strategy: market
status: passing
stocks: []
window: {since: 2021-11-05, until: 2026-11-26}
pop_tables: [market_valuation_summary, company_valuation, company_basic_info_list]
crawl:                       # 2026-12-05 清空後自足（§10.7 第 6 條）；C4 只要求可比對 > 0，2330 估值不另補
  - seed: market_valuation_date_list
    filters: {}
    order_by: ["valuation_date"]
    since: 2017-05-05
    until: yesterday         # 今天的取樣日不補（同 Q062：當天還沒定案，I037 同類）
    budget: 120              # 每列打 TWSE 兩次（BWIBBU_d＋MI_QFIIS 股數）；第 99 輪一次 102 列被 TWSE 428 擋了 39 列，§8.3：一題 ≤ 60 列；第 120 輪 2017-05 ～ 2026-12 共 116 列 > 110，改 120
issues: []
last_run: 2026-12-20
---

## 決策情境
大盤本益比高於自身近 5 年第 80 百分位、且大盤殖利率低於近 5 年第 20 百分位 → 不加碼、逐步降低持股；
本益比低於第 20 百分位 → 分批加碼。

## 決策 SQL
```sql
WITH m AS (
  SELECT valuation_date, market_per, market_dividend_yield_pct
  FROM pop.market_valuation_summary
  WHERE valuation_date >= (SELECT max(valuation_date) FROM pop.market_valuation_summary) - INTERVAL '5 years'
), l AS (
  SELECT * FROM m ORDER BY valuation_date DESC LIMIT 1
)
SELECT l.valuation_date, round(l.market_per, 2) AS market_per,
       round(100.0 * (SELECT count(*) FROM m WHERE m.market_per <= l.market_per)
             / NULLIF((SELECT count(market_per) FROM m), 0), 1) AS per_pctile,
       round(l.market_dividend_yield_pct, 2) AS yield_pct,
       round(100.0 * (SELECT count(*) FROM m WHERE m.market_dividend_yield_pct <= l.market_dividend_yield_pct)
             / NULLIF((SELECT count(market_dividend_yield_pct) FROM m), 0), 1) AS yield_pctile,
       (SELECT count(*) FROM m) AS n_months
FROM l
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2017-05 起每月 5 日都有一筆大盤估值
```sql
SELECT g::date AS missing_valuation_date
FROM generate_series(DATE '2017-05-05', CURRENT_DATE - 1, INTERVAL '1 month') AS g   -- 上限 −1：今天的取樣日不補（crawl until: yesterday）
WHERE NOT EXISTS (SELECT 1 FROM pop.market_valuation_summary m WHERE m.valuation_date = g::date)
```

### C2 field — 每個取樣日的大盤 PER、PBR、殖利率都有值
原本的 C2 比對 `market_per` 與 `Σ市值 ÷ Σ純益`，但 `market_per` 就是 adapter 用同一組加總算出來的（`app/valuation_source.py`），必定成立（README §7.2）。2026-11-27 改成只檢查欄位有值。
```sql
SELECT valuation_date, market_per, market_pbr, market_dividend_yield_pct
FROM pop.market_valuation_summary
WHERE market_per IS NULL OR market_pbr IS NULL OR market_dividend_yield_pct IS NULL
```

### C3 validity — 成分股計數自洽、指標在合理範圍
```sql
SELECT valuation_date, total_rows, constituent_count, excluded_count, excluded_no_price, excluded_no_shares,
       per_included, pbr_included, yield_included, market_per, market_pbr, market_dividend_yield_pct
FROM pop.market_valuation_summary
WHERE constituent_count + excluded_count <> total_rows
   OR excluded_no_price + excluded_no_shares <> excluded_count
   OR per_included > constituent_count OR pbr_included > constituent_count OR yield_included > constituent_count
   OR constituent_count NOT BETWEEN 800 AND 1300
   OR market_per NOT BETWEEN 5 AND 60 OR market_pbr NOT BETWEEN 0.5 AND 10
   OR market_dividend_yield_pct NOT BETWEEN 0.3 AND 10
```

### C4 unit — 2330 市值占大盤 15%–60%（收盤價取自 `company_valuation`，股本取自 `company_basic_info_list`）
2330 在 2021–2026 的大盤權重約 25%–45%。比值偏離一個數量級代表市值單位或股數估算錯。
```sql
SELECT m.valuation_date, v.close_price, b.paid_in_capital, m.total_market_cap,
       round(v.close_price * b.paid_in_capital / 10 / m.total_market_cap, 4) AS weight_2330
FROM pop.market_valuation_summary m
JOIN pop.company_valuation v ON v.stk_code = '2330' AND v.as_of = m.valuation_date
JOIN pop.company_basic_info_list b ON b.stk_code = '2330'
WHERE v.close_price * b.paid_in_capital / 10 / m.total_market_cap NOT BETWEEN 0.15 AND 0.60
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.market_valuation_summary m
JOIN pop.company_valuation v ON v.stk_code = '2330' AND v.as_of = m.valuation_date
```

### C5 timeliness — 實際資料日不晚於取樣日、落後不超過 12 天
```sql
SELECT valuation_date, as_of, data_date, as_of - data_date AS lag_days
FROM pop.market_valuation_summary
WHERE data_date > as_of OR data_date < as_of - 12 OR data_date IS NULL
```

### C6 point-in-time — 全表：大盤估值用當天的股數：退回現行股數的家數、缺股數而被排除的家數都 < 1%（I033 復發報警）
[I033](../issues/I033-market-valuation-uses-current-shares.md) 修好前用現行上市清單的實收資本額：之後下市的股票沒有股數而被排除（2017-05 54／896＝6.0%），其餘以今天的股數加權。修好後股數取自當天的 TWSE MI_QFIIS（含之後下市的股票）。
2026-12-05（PR #85 自查）：只看 `excluded_no_shares` 抓不到「MI_QFIIS 有缺、改用現行股數」的部分復發（那些股票仍被納入、權重是今天的股數）；直接看 adapter 回報的 `shares_from_current_basic`（退回現行股數的家數），沒有這個欄位（I033 修好前的回應）也算違規。2026-12-05 抽 4 個取樣日（2019-08、2022-03、2024-07、2026-11）都是 0。
```sql
SELECT as_of, data_date, total_rows, constituent_count, excluded_no_shares, shares_from_date, shares_from_current_basic
FROM pop.market_valuation_summary
WHERE total_rows > 0
  AND (excluded_no_shares > 0.01 * total_rows
       OR shares_from_current_basic IS NULL
       OR shares_from_current_basic > 0.01 * constituent_count)
```

## 已知限制
- 大盤估值的股數取自當天的 TWSE MI_QFIIS（[I033](../issues/I033-market-valuation-uses-current-shares.md)，2026-12-02 修）；MI_QFIIS 的「發行股數」是普通股，有特別股的公司（金控）以 TWSE 隱含 EPS × 普通股估淨利，會略低（I020 的口徑）。
- 大盤的股數是當天的 MI_QFIIS 發行股數；當天日檔缺某檔時才退回**今天**的 `paid_in_capital / 10`（`shares_from_current_basic` 家數，C6 監控）。C4 的 2330 權重分子仍用今天的實收資本額（`company_basic_info_list`）：2330 股本多年未變，比值仍可用來抓單位錯，換成其他股本有變動的股票前要改用當天股數。
- 範圍只有上市（TWSE BWIBBU_d），不含上櫃。
- C5 容忍 12 天：春節最長休市。
- **沒有錯值防線**（README §5.2）：大盤 PER、PBR、殖利率都由 adapter 從同一份 BWIBBU 個股資料加總算出，資料庫裡沒有獨立來源可以互證。候選：TWSE 發行量加權股價指數（TAIEX）。本系統的歷史市值用固定股本估算，月與月之間的變化只反映股價，應該跟 TAIEX 的漲跌一致；但要先新增指數 endpoint 與 seed（程式改動，不在指令 7 範圍）。在那之前，run 的維度結論中準確性一律寫「未驗證」。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-27 | PASS 5／5 | [run](../runs/2026-11-27_Q006.md) | 無需補爬；C2 改寫成 field（原本的互推必定成立）；準確性未驗證 |
| 2026-12-02 | passing（6／6） | [run](../runs/2026-12-02_Q006.md) | 指令 5 修 I033：股數改用當天 MI_QFIIS，115 列重爬；新增 C6；PER 百分位 73.8 → 75.4、殖利率 9.8 → 11.5，結論不變 |
| 2026-12-05 | INCONCLUSIVE（C2、C5） | [run](../runs/2026-12-05_Q006_r99.md) | 清空前重跑（第 99 輪）：crawl 補 since／until；補爬 102 列，2017-05 ～ 2020-07 的 39 列 MI_QFIIS 被 TWSE 428（Anti-DDoS）擋、raw 凍結 NULL → C2、C5 各 39 列記 INCONCLUSIVE；C1、C3、C4、C6 PASS；PER 百分位 75.4 不變。`last_run` 不更新，TWSE 恢復後 retry_failed 再重跑 |
| 2026-12-05 | PASS 6／6 | [run](../runs/2026-12-05_Q006_r100.md) | 第 100 輪補完：TWSE 恢復後 retry_failed 39 列全部成功；C2、C5 PASS；PER 百分位 75.4 不變 |
| 2026-12-20 | INCONCLUSIVE（C2、C5） | [r120](../runs/2026-12-20_Q006_r120.md) | 重建後重跑（第 120 輪）：budget 110 → 120（取樣日到 2026-12 共 116 列）；補爬 116 列，34 列（2017-05 ～ 2020-07）被 TWSE 428 擋、`retry_failed` 也失敗 → C2、C5 各 34 列記 INCONCLUSIVE；C1、C3、C4、C6 PASS；PER 百分位 57.4（2026-12-05）。`last_run` 不更新，TWSE 恢復後 retry 再重跑 |
| 2026-12-20 | PASS 6／6 | [r121](../runs/2026-12-20_Q006_r121.md) | 第 121 輪補完：TWSE 恢復後 retry_failed 34 列全部成功；C2、C5 PASS；PER 百分位 57.4 不變 |
