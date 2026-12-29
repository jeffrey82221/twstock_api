---
id: Q155
title: 臺指 VIX 試算值，能用同一列的近月、次近月數字重算出來嗎？
strategy: market              # §5.1 市場
status: passing
stocks: []
window: {}
pop_tables: [taiwan_vix_estimate, taifex_derivatives_daily]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：VIX 是兩個月份加權出來的，任何一個到期日、天數或波動率錯，最後的數字仍像正常值。既有斷言只看最後的數字。

## 決策 SQL
```sql
SELECT trade_date, vix_estimate, near_days, near_volatility_estimate, next_days, next_volatility_estimate FROM pop.taiwan_vix_estimate ORDER BY trade_date DESC LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 用近月、次近月的波動率和天數，依 Cboe 公式加權到 30 天（近月已滿 30 天只用近月，次近月不到 30 天只用次近月），等於試算值（差 0.02 以內）
```sql
SELECT trade_date, vix_estimate, near_days, near_volatility_estimate, next_days, next_volatility_estimate
FROM pop.taiwan_vix_estimate
WHERE vix_estimate IS NOT NULL AND abs(vix_estimate - CASE WHEN near_days >= 30 THEN near_volatility_estimate WHEN next_days <= 30 THEN next_volatility_estimate ELSE sqrt((near_days * near_volatility_estimate ^ 2 * (next_days - 30) + next_days * next_volatility_estimate ^ 2 * (30 - near_days)) / nullif(next_days - near_days, 0) / 30) END) > 0.02
```

### C2 consistency — internal — 剩餘天數等於到期日減交易日，近月先於次近月，到期日落在契約月份
```sql
SELECT trade_date, near_contract_month, near_final_settlement_date, near_days, next_contract_month, next_final_settlement_date, next_days
FROM pop.taiwan_vix_estimate
WHERE near_days <> near_final_settlement_date - trade_date OR next_days <> next_final_settlement_date - trade_date OR near_days >= next_days OR near_days <= 0
   OR abs(near_final_settlement_date - to_date(near_contract_month || '15', 'YYYYMMDD')) > 16 OR abs(next_final_settlement_date - to_date(next_contract_month || '15', 'YYYYMMDD')) > 16
```

### C3 temporal — 同一個契約月份，不管從哪一天看，最後結算日都相同
```sql
SELECT m, count(DISTINCT s) AS dates, min(s), max(s) FROM (
  SELECT near_contract_month AS m, near_final_settlement_date AS s FROM pop.taiwan_vix_estimate WHERE near_contract_month IS NOT NULL
  UNION ALL SELECT next_contract_month, next_final_settlement_date FROM pop.taiwan_vix_estimate WHERE next_contract_month IS NOT NULL) x
GROUP BY m HAVING count(DISTINCT s) > 1
```

### C4 consistency — internal — 「履約價不夠」的標記和兩個月份的邊緣比率一致（任一超過 0.25 就是 true）
```sql
SELECT trade_date, strikes_truncated, near_edge_ratio, next_edge_ratio, near_strikes, next_strikes FROM pop.taiwan_vix_estimate
WHERE vix_estimate IS NOT NULL AND (strikes_truncated IS DISTINCT FROM (greatest(coalesce(near_edge_ratio, 0), coalesce(next_edge_ratio, 0)) > 0.25)
   OR near_edge_ratio NOT BETWEEN 0 AND 1.5 OR next_edge_ratio NOT BETWEEN 0 AND 1.5 OR near_strikes < 2 OR next_strikes < 2)
```

### C5 reasonableness — 次近月遠期價和近月相差不超過 5%；兩個月份的波動率相差不超過 3 倍（2008-10 前後除外）
```sql
SELECT trade_date, near_forward, next_forward, near_forward_source, next_forward_source, near_volatility_estimate, next_volatility_estimate FROM pop.taiwan_vix_estimate
WHERE vix_estimate IS NOT NULL AND (abs(next_forward / near_forward - 1) > 0.05
   OR near_volatility_estimate / next_volatility_estimate NOT BETWEEN 1.0 / 3 AND 3)
```

### C6 validity — 假設與來源固定：利率 1.5%、每日結算價、來源名稱都有值；`as_of` 等於交易日
```sql
SELECT trade_date, as_of, risk_free_rate, price_basis, txo_source, tx_source, near_forward_source, next_forward_source FROM pop.taiwan_vix_estimate
WHERE as_of <> trade_date OR (vix_estimate IS NOT NULL AND (risk_free_rate <> 0.015 OR price_basis <> 'daily_settlement' OR txo_source IS NULL OR tx_source IS NULL OR risk_free_rate IS NULL OR price_basis IS NULL
   OR near_forward_source NOT IN ('tx_close', 'put_call_parity', 'put_call_parity_futures_out_of_line') OR next_forward_source NOT IN ('tx_close', 'put_call_parity', 'put_call_parity_futures_out_of_line')
   OR near_forward_source IS NULL OR next_forward_source IS NULL))
```

### C7 completeness — 2001-12-24 起每個有期貨收盤價的交易日都有一列試算，沒有收盤價的（假日）沒有試算值；沒有試算值的一定寫原因
```sql
SELECT t.trade_date, v.vix_estimate, v.not_computable_reason FROM pop.taifex_derivatives_daily t LEFT JOIN pop.taiwan_vix_estimate v USING (trade_date)
WHERE t.trade_date BETWEEN '2001-12-24' AND (SELECT max(trade_date) FROM pop.taiwan_vix_estimate) AND ((t.tx_close IS NOT NULL AND (v.trade_date IS NULL OR v.data_date IS NULL OR (v.vix_estimate IS NULL) = (v.not_computable_reason IS NULL)))
   OR (t.tx_close IS NULL AND v.vix_estimate IS NOT NULL))
```

## 已知限制
- C4：2002–2004 年成交稀少，邊緣比率可以略大於 1，這些日子都已標成履約價不夠。
- C5：名目上的上限，實際最大差距沒有接近。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 7／7 PASS | [run](../runs/2026-12-29_Q155_r155.md) | 第 155 輪：新題第一次執行。 |
