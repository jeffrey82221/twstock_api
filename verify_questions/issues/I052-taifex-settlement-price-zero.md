---
id: I052
title: 台指期最後結算日的結算價存成 0：TAIFEX futDataDown 把到期契約的「結算價」寫 0（2008-12 起），adapter 當成價格，全表 217 天 tx_settlement_price = 0
severity: S2                 # 假的價格：用結算價算每日損益、尾盤價差會錯成 −100%（Q118 決策把 2026-12-16 判成「尾盤價差異常」）
dimension: 有效性
layer: L1（app/taifex_source.py parse_futures 把 "0" 解析成 0.0）
status: closed
pop_tables: [taifex_derivatives_daily]
seeds: [taifex_derivatives_day_list]
found_by: [Q118（第 133 輪）]
---

## 症狀（附可重現的 SQL）

[Q118](../questions/Q118-taifex-whole-table-quality.md) 第 133 輪（2026-12-21）C4 FAIL 217。

```sql
SELECT trade_date, tx_contract_month, tx_close, tx_settlement_price
FROM pop.taifex_derivatives_daily WHERE tx_settlement_price <= 0 ORDER BY trade_date
```

217 天，2008-12-17 ～ 2026-12-16，全部是近月合約的最後結算日（例：2026-12-16 202612 收盤 36,826、結算價 0；2024-12-18 202412 收盤 23,105、結算價 0）。決策（|收盤 − 結算價| ÷ 收盤 > 1% = 尾盤價差異常）把 2026-12-16 判成「尾盤價差異常」。

## 證據

- 直接讀 TAIFEX `futDataDown`（2026-12-21）：2024-12-18 202412 `結算價` = `'0'`、同一天 202501 = `'23179'`；2008-12-17 200812 = `'0'`；2008-11-19（之前的最後結算日）200811 = `'4263'`。2008-12 以後 TAIFEX 在最後結算日不給到期契約的當日結算價（最後結算價另外公布）。
- `app/taifex_source.py` `_number`：只有 `""`、`-`、`--`、`NULL` 回 None，`"0"` 回 0.0。

## 根因

**L1**：adapter 沒有把 TAIFEX 用 0 代表「沒有結算價」的寫法轉成 NULL。

## 同類掃描

- 同一張表的其他價格欄（開高低收、盤後收盤）：0 值 0 列；`tx_change` 有 45 天是 0（收盤與前一日相同，合法）。
- 其他 adapter 的價格欄：`ohlcv_daily` 收盤 0 的列 0（Q085 等已有斷言）；估值的收盤價 `<= 0` 已排除（`no_price`）。

## 修復方案

- **方案 A（建議）**：期貨價格欄（開高低收、結算價、盤後開高低收）的 0 視為沒有值，回 NULL；修在回應組裝處，月份快取裡已解析的 0 也一併處理，不必重抓 TAIFEX。重爬 217 列。
- 方案 B（另案，不在本 issue）：最後結算日改填 TAIFEX 公布的最後結算價（另一個資料集）。欄位語意會從「當日結算價」變成「當日或最後結算價」，屬新增資料源，列為之後的提案。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

方案 A（`54d4315`，[fixes/I052.md](../fixes/I052.md)）：`_price`（期貨價格 0 → None）、`drop_zero_prices`（回應組裝處，處理已快取月檔的 0.0）。CI run 50666829770 8／8。

## 重爬與驗證

- 217 列刪除重爬（月份快取命中）；`tx_settlement_price = 0` 217 → 0，217 個最後結算日結算價 NULL。
- 第 134 輪 Q118 **8／8**（C4 修前 FAIL 217）；決策 2026-12-16 從「尾盤價差異常」改成「資料不足」。回歸 Q116、Q117 7／7。

## 修復驗證失敗
