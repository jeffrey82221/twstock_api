---
id: Q121
title: 智通（8932）2026-03、寶雅（5904）2026-08 停止買賣那幾天的估值是否偏貴（本益比 > 30）？上市、上櫃的停牌日估值處理一致嗎：現行掛牌股在估值資料起點之後沒有空的估值列、回溯的資料日都在 14 天內？
strategy: valuation          # §5.1 估值（停牌日估值；上市 ↔ 上櫃一致性）
status: passing
stocks: ["8932", "5904"]
window: {since: 2026-03-05, until: 2026-08-05}
pop_tables: [company_valuation, raw_company_valuation, company_basic_info_list]
crawl:
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["8932", "5904"], valuation_date: ["2026-03-05", "2026-08-05"]}
    budget: 4                # 已在庫（第 136 輪 I055 重爬時寫入）
issues: [I056]
last_run: 2026-12-21
---

## 決策情境
決策時點 = 取樣日。智通（8932）2026-03-02 ～ 03-06、寶雅（5904）2026-08-03 ～ 06 整週沒有成交（停止買賣；TPEx dailyQuotes 沒有列）。取樣日的估值應該是「最近一個交易日」的值（與上市停牌日、零股日相同語意，Q082）：本益比 > 30 → 「偏貴」，否則「不貴」；沒有估值 → 「資料不足」。

**品質目的**：第 138 輪 Q010 補爬後 `retry_failed.py` 乾跑看到 `raw_company_valuation` 2 列 NULL：API 回 404 `stock_id_not_listed`。TPEx peQryDate 當天沒有列這兩檔（停止買賣不列），而 `get_company_valuation` 的假設是「BWIBBU_d 每天列出全部上市股，不在表裡就是不在涵蓋範圍」，只對上市成立。上市停牌日（2884 2025-11-05）照列、由 no_price 回溯到前一個交易日；上櫃停牌日卻變成永久的 NULL 列。

## 決策 SQL
```sql
SELECT r.stk_code, r.as_of, v.data_date, v.per,
       CASE WHEN v.per IS NULL THEN '資料不足' WHEN v.per > 30 THEN '偏貴' ELSE '不貴' END AS signal
FROM pop.raw_company_valuation r
LEFT JOIN pop.company_valuation v ON v.stk_code = r.stk_code AND v.as_of = r.as_of
WHERE (r.stk_code, r.as_of) IN (('8932', DATE '2026-03-05'), ('5904', DATE '2026-08-05'))
ORDER BY r.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 全表：現行掛牌股在估值資料起點（上市 2005-09-02、上櫃 2007-01-02）與掛牌日之後沒有空的估值列（停牌日也要回溯到最近一個交易日）
```sql
SELECT r.stk_code, b.market, r.as_of FROM pop.raw_company_valuation r
JOIN pop.company_basic_info_list b USING (stk_code)
WHERE r.company_valuation IS NULL
  AND r.as_of >= greatest(b.listing_date + 14, CASE WHEN b.market = '上櫃' THEN DATE '2007-01-16' ELSE DATE '2005-09-16' END)
```

### C2 consistency — 全表：兩個市場的估值資料日都不早於取樣日 14 天（回溯窗口相同）
```sql
SELECT DISTINCT stk_code, as_of, data_date FROM pop.company_valuation
WHERE data_date IS NOT NULL AND (as_of - data_date) > 14
```

## 已知限制
- C1 的「掛牌日 + 14 天」與起點後 14 天，避開回溯窗口跨到掛牌前或資料起點前的列。
- 回溯得到的是最近一個交易日的估值，不是停牌期間的「理論估值」。

## 歷史
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-21 | 試跑（d） | — | 出題（第 138 輪）：SQL 都可執行、沒有 WARN §5.2；C1 FAIL 2 |
| 2026-12-21 | FAIL（C1 2） | [r138](../runs/2026-12-21_Q121_r138.md) | 第一次正式執行：上櫃停牌日估值 NULL（[I056](../issues/I056-otc-halted-day-valuation-not-backtracked.md)，S3） |
| 2026-12-21 | PASS 2／2 | [r138 修復同步](../runs/2026-12-21_Q121_r138-sync.md) | 同輪修復同步：I056 closed（`7663cf4`） |
