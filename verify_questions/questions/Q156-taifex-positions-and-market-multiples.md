---
id: Q156
title: 期貨漲跌、Put/Call 比、三大法人部位和大盤本益比，用同一列的數字重算得出來嗎？
strategy: market              # §5.1 市場
status: passing
stocks: []
window: {}
pop_tables: [taifex_derivatives_daily, market_valuation_summary]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：擇時訊號直接讀 PCR、法人淨部位、大盤本益比。這些是算出來或攤平出來的欄位，錯一個方向或分母，訊號就反過來。

## 決策 SQL
```sql
SELECT trade_date, txo_pcr_oi, foreign_txo_call_net_oi, foreign_txo_put_net_oi, trust_tx_net_oi, dealer_tx_net_oi FROM pop.taifex_derivatives_daily WHERE institutional_status = 'ok' ORDER BY trade_date DESC LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 本服務算的 Put/Call 比，等於行情表的賣權 ÷ 買權（四捨五入 4 位）
```sql
SELECT trade_date, txo_pcr_volume, txo_quotes_put_volume, txo_quotes_call_volume, txo_pcr_oi, txo_quotes_put_open_interest, txo_quotes_call_open_interest FROM pop.taifex_derivatives_daily
WHERE abs(txo_pcr_volume - txo_quotes_put_volume / nullif(txo_quotes_call_volume, 0)) > 0.0001 OR abs(txo_pcr_oi - txo_quotes_put_open_interest / nullif(txo_quotes_call_open_interest, 0)) > 0.0001
   OR (txo_pcr_volume IS NULL AND txo_quotes_call_volume > 0) OR (txo_pcr_oi IS NULL AND txo_quotes_call_open_interest > 0)
```

### C2 consistency — internal — 近月漲跌等於收盤減前一個交易日的結算價（同一契約；期交所原始資料有誤的兩天除外）
```sql
SELECT * FROM (SELECT trade_date, tx_contract_month, tx_close, tx_change, tx_settlement_price,
  lag(tx_settlement_price) OVER w AS prev_settle, lag(tx_contract_month) OVER w AS prev_month
  FROM pop.taifex_derivatives_daily WHERE tx_close IS NOT NULL WINDOW w AS (ORDER BY trade_date)) x
WHERE prev_month = tx_contract_month AND prev_settle IS NOT NULL AND abs(tx_change - (tx_close - prev_settle)) > 0.5 AND trade_date NOT IN ('2001-03-07', '2007-03-12')
```

### C3 reasonableness — 盤後收盤價和當天日盤收盤相差不超過 10%，而且有成交量時一定有價格
```sql
SELECT trade_date, tx_close, tx_after_hours_close, tx_after_hours_volume FROM pop.taifex_derivatives_daily
WHERE abs(tx_after_hours_close / nullif(tx_close, 0) - 1) > 0.1 OR (tx_after_hours_volume > 0 AND tx_after_hours_close IS NULL) OR tx_after_hours_close <= 0
```

### C4 reasonableness — 投信、自營商和外資的淨部位，都不超過市場的全部未平倉量
```sql
SELECT trade_date, foreign_tx_net_oi, trust_tx_net_oi, dealer_tx_net_oi, tx_total_open_interest, foreign_txo_call_net_oi, dealer_txo_call_net_oi, txo_call_open_interest, foreign_txo_put_net_oi, dealer_txo_put_net_oi, txo_put_open_interest
FROM pop.taifex_derivatives_daily
WHERE institutional_status = 'ok' AND (greatest(abs(foreign_tx_net_oi), abs(trust_tx_net_oi), abs(dealer_tx_net_oi)) > 1.5 * tx_total_open_interest
   OR greatest(abs(foreign_txo_call_net_oi), abs(dealer_txo_call_net_oi)) > txo_call_open_interest OR greatest(abs(foreign_txo_put_net_oi), abs(dealer_txo_put_net_oi)) > txo_put_open_interest)
```

### C5 completeness — 法人資料狀態是 ok 的日子，每個身份別的期貨、買權、賣權淨部位都有值
```sql
SELECT trade_date, trust_tx_net_oi, dealer_tx_net_oi, foreign_txo_call_net_oi, foreign_txo_put_net_oi, dealer_txo_call_net_oi, dealer_txo_put_net_oi FROM pop.taifex_derivatives_daily
WHERE institutional_status = 'ok' AND num_nulls(foreign_tx_net_oi, trust_tx_net_oi, dealer_tx_net_oi, foreign_txo_call_net_oi, foreign_txo_put_net_oi, dealer_txo_call_net_oi, dealer_txo_put_net_oi) > 0
```

### C6 accuracy — 大盤本益比、P/B、殖利率，等於各自的市值合計除以淨利、淨值合計，以及股利合計除以市值
```sql
SELECT valuation_date, market_per, total_market_cap_per_basis, total_net_income, market_pbr, total_market_cap_pbr_basis, total_book_value, market_dividend_yield_pct, total_cash_dividend, total_market_cap_yield_basis
FROM pop.market_valuation_summary
WHERE total_market_cap IS NOT NULL AND (abs(market_per / (total_market_cap_per_basis / total_net_income) - 1) > 0.0001 OR abs(market_pbr / (total_market_cap_pbr_basis / total_book_value) - 1) > 0.0001
   OR abs(market_dividend_yield_pct / (100 * total_cash_dividend / total_market_cap_yield_basis) - 1) > 0.0001 OR num_nulls(total_net_income, total_book_value, total_cash_dividend) > 0)
```

### C7 consistency — internal — 各倍數用的市值不超過大盤市值；股數來源的家數加起來等於成分股數；範圍固定是上市
```sql
SELECT valuation_date, total_market_cap, total_market_cap_per_basis, total_market_cap_pbr_basis, total_market_cap_yield_basis, shares_from_date, shares_from_current_basic, constituent_count, market_scope, calculation_method
FROM pop.market_valuation_summary
WHERE total_market_cap IS NOT NULL AND (greatest(total_market_cap_per_basis, total_market_cap_pbr_basis, total_market_cap_yield_basis) > total_market_cap * 1.000001
   OR shares_from_date + shares_from_current_basic <> constituent_count OR market_scope <> 'TWSE (上市)' OR calculation_method NOT LIKE 'estimated_market_cap_weighted%'
   OR (per_included = constituent_count) <> (total_market_cap_per_basis >= total_market_cap * 0.999999))
```

### C8 reasonableness — 大盤合計的淨利和淨值，一個月內變動不超過三成五
```sql
SELECT * FROM (SELECT valuation_date, total_net_income, lag(total_net_income) OVER w AS p1, total_book_value, lag(total_book_value) OVER w AS p2, valuation_date - lag(valuation_date) OVER w AS days
  FROM pop.market_valuation_summary WHERE total_market_cap IS NOT NULL WINDOW w AS (ORDER BY valuation_date)) x
WHERE days <= 40 AND (abs(total_net_income / p1 - 1) > 0.35 OR abs(total_book_value / p2 - 1) > 0.35)
```

## 已知限制
- C2：2001-03-07、2007-03-12 期交所官網的漲跌就是 23 和 0（2026-12-29 查 futDailyMarketReport），和同一頁的收盤、前一日結算價不合，是官方原始資料的錯，不修改。
- C4：法人可同時持有多空，淨部位上限用全部未平倉的 1.5 倍（期貨）與 1 倍（選擇權）。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q156_r155.md) | 第 155 輪：新題第一次執行。 |
