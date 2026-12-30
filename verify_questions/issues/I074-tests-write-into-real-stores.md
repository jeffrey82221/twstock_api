---
id: I074
title: 測試檔單獨執行時，會把虛構的資料寫進真實的本機資料夾，之後被載入資料庫
severity: S1                 # 錯的股價與估值看起來和真的一樣
dimension: 準確性
layer: L1（各來源模組的保存位置）
status: closed
pop_tables: [us_stock_daily, us_stock_coverage, us_stock_valuation_daily]
seeds: [us_stock_update_list]
found_by: [2026-12-30 部署時人工核對列數]
---

## 症狀

2026-12-29 驗證者單獨複製 `test_us_price_source.py` 執行，10 次虛構的下載（7 個代號，1,797 筆日線）寫進本機股價檔。2026-12-30 部署時載入 `us_stock_update_list`，約 5 分鐘後從本機與共用資料庫移除，逐檔比對差異 0。目前沒有殘留（[Q171](../questions/Q171-us-prices-come-from-real-downloads.md) 6／6）。

## 根因

- 測試的隔離只寫在 `tests/*/conftest.py`；沒有帶到這個檔案時，程式用的就是真實資料夾。
- 沒有斷言檢查資料的來歷：虛構的價格格式合理、主鍵不重複。

## 修復方案（A）

- **A（採用，建議）**：程式在 pytest 裡執行時，保存位置與快取的預設值一律換成暫存資料夾，不依賴 `conftest.py`。
- 偵測：Q171。把當時的 10 列混進現在的表再執行，C1～C4 都會 FAIL。

## 重爬與驗證

修復分支見 [PR #139](https://github.com/jeffrey82221/twstock_api/pull/139)。資料不變，不必重爬；上線要更新 5002 的程式並重啟。

2026-12-30：PR #139 已合併，5002 更新到 `d250d7b` 並重啟；Q171 重跑 6／6，關閉。
