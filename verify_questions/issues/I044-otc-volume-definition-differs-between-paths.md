---
id: I044
title: 上櫃日 K 的成交量在兩條路徑定義不同：當月表（TPEx dailyQuotes）含鉅額交易、單位是股；歷史表（TPEx tradingStock）不含鉅額、是張 × 1000。5347 12-04 差 547,277 股（5%），月底重疊日兩張表的成交量對不上，UNION 不會去重
severity: S3                 # 成交量差 0.01%～5%（有鉅額交易的日子）；用成交量的決策、跨月拼接、UNION 去重會受影響，價格不受影響
dimension: 一致性
layer: L1（adapter／契約：兩條路徑取的上游報表成交量口徑不同，db/poc README 寫「月份結束後同一天兩張表的值相同」）
status: closed               # 第 100 輪發現並診斷；修復 agent 方案 A（98721ab，文件與查詢契約）；第 105 輪修復同步：Q097 4／4、Q096 4／4 後關閉
pop_tables: [ohlcv_daily_current, ohlcv_daily]
seeds: [ohlcv_current_day_list, ohlcv_monthly_list]
found_by: [Q097（第 100 輪執行，C1）, Q096 C2（全表重疊日：上櫃 3 列對不上，下次執行會 FAIL）]
---

## 症狀（附可重現的 SQL）

```sql
-- 月底重疊日（11-30）同一檔同一天在兩張表的成交量
SELECT d.stk_code, d.trade_date, d.volume AS hist_volume, c.volume AS cur_volume, c.volume - d.volume AS diff
FROM pop.ohlcv_daily d JOIN pop.ohlcv_daily_current c ON c.stk_code = d.stk_code AND c.trade_date = d.trade_date
WHERE d.volume IS DISTINCT FROM c.volume
-- 2026-12-05：3105 +3,008、5347 +23,593、6488 +11,131（上櫃 3 檔）；上市 6 檔完全相同
```

Q097 C1（當月表對管線外下載的 tradingStock，容差 500 股）：12 列有 3 列超出：

| 股票 | 日期 | 當月表（dailyQuotes） | tradingStock 張 × 1000 | 差 | TPEx 鉅額交易 |
| --- | --- | ---: | ---: | ---: | ---: |
| 5347 | 12-04 | 11,473,277 | 10,926,000 | 547,277 | 547,000 股（1 筆，配對交易） |
| 6488 | 12-03 | 8,401,774 | 8,361,000 | 40,774 | 41,000 股 |
| 6488 | 12-01 | 9,006,010 | 8,977,000 | 29,010 | 29,000 股 |

## 證據

- TPEx dailyQuotes 原始回應（2026-12-04，管線外直接下載）：5347 成交股數 11,473,277、成交金額 1,435,780,347、筆數 6,145，和當月表完全相同（adapter 沒有解析錯）。
- TPEx tradingStock（個股日成交資訊）同一天：成交張數 10,926、成交仟元 1,366,448、筆數 6,144：比 dailyQuotes 少 1 筆、547,277 股、69,332,347 元。
- TPEx OpenAPI `tpex_daily_trading_block`（上櫃個股單一證券鉅額交易日成交資訊，2026-12-05 下載）：世界 1151204 547,000 股、69,332,250 元、1 筆配對交易；環球晶 1151201 29,000、1151203 41,000；11-30 世界 24,000、環球晶 11,000、穩懋 3,000（就是重疊日的差，扣掉張數捨入）。
- 結論：**dailyQuotes 的成交股數含鉅額交易，tradingStock 的成交張數不含**；另外 tradingStock 單位是張（捨入到千股），dailyQuotes 是股。
- 上市兩條路徑（MI_INDEX、STOCK_DAY）在重疊日 6 檔完全相同（Q096 C1 12／12、C2 6／6）。

## 根因

L1（契約）：I021 把當月日 K 改走全市場日檔時，上櫃選了 dailyQuotes；歷史月份沿用 tradingStock。兩份報表的成交量口徑不同（含／不含鉅額、股／張），db/poc README 的「同一天兩張表值相同、UNION 去重」對上櫃成交量不成立。價格欄位（開高低收、漲跌）一致。

影響：
- 上櫃月底重疊日 `ohlcv_daily UNION ohlcv_daily_current` 會出現兩列（成交量不同）；按日加總成交量會重複算。
- 同一檔的成交量序列在月份交界換口徑：當月含鉅額、上月不含；量能指標（例：5 日均量突破）會在月初跳動。
- Q096 C2（全表重疊日完全相同）下次執行會 FAIL 3（上櫃）。

## 同類掃描

| 路徑對 | 成交量口徑 | 重疊日一致 |
| --- | --- | --- |
| 上市 STOCK_DAY vs MI_INDEX | 股、不含鉅額（兩邊相同） | 6／6 |
| 上櫃 tradingStock vs dailyQuotes | 張 vs 股；不含 vs 含鉅額 | 0／3 |
| 成交金額、筆數 | 同上（tradingStock 仟元） | 未比（歷史表的成交金額單位待查） |

## 修復方案

- **方案 A（建議，揭露＋查詢契約）**：不改上游；db/poc README 與 API 文件寫明上櫃兩條路徑的成交量口徑，查詢契約改成「歷史表優先，當月表只補歷史表沒有的日子」（anti-join，不用 UNION 去重）；Q096 C2 的上櫃成交量改成「差 ≤ 當天鉅額交易股數 + 500」或排除成交量。
- **方案 B（統一成不含鉅額）**：當月路徑扣掉 TPEx 鉅額交易（`tpex_daily_trading_block` 或網頁版日報）：多打一個上游，仍有張／股捨入差（≤ 500 股）。
- **方案 C（統一成含鉅額的股數）**：歷史路徑改用 dailyQuotes 逐日（每月約 20 次全市場呼叫，有磁碟快取跨股共用）：成本最高，但兩張表口徑相同、單位都是股。

## db/poc 規則檢查

方案 A 只改文件與斷言；B、C 改 adapter，已入庫的 raw 要刪列重爬（rule 18：raw 凍結）。

## 修復紀錄

修復 agent 依方案 A（揭露＋查詢契約）處理，詳見 [`fixes/I044.md`](../fixes/I044.md)。commit `98721ab`（文件）、`f65e0f2`（上線紀錄），CI 都通過：

- 不改上游、不改資料：兩條路徑的值都照上游原樣，差異是口徑而不是錯值。
- `db/poc` README 與 `/api/ohlcv` 說明寫明上櫃成交量口徑：當月表（dailyQuotes）含鉅額交易、單位股；歷史表（tradingStock）不含、張 × 1000。
- 查詢契約改成歷史表優先、當月表 anti-join 補（`UNION ALL … WHERE NOT EXISTS`），不用 `UNION`。
- 斷言改寫（驗證 agent 的檔，使用者在 `aa76659` 先改）：Q097 C1、Q096 C2 的上櫃成交量容差改成 [−500, 當天鉅額交易股數 + 500]；Q096、Q097 的決策 SQL 改用 anti-join。

## 重爬與驗證

- 修復 agent（fix 鎖 2026-12-05 20:06）：重啟 API；0 列刪除、0 次上游呼叫。found_by 用舊斷言重跑時 Q097 C1 FAIL 3、Q096 C2 FAIL 3，剛好是方案 A 要改寫的 6 列。
- 驗證 agent（第 105 輪修復同步，2026-12-06）：
  - 題卡寫死的鉅額交易股數，對 TPEx OpenAPI `tpex_daily_trading_block`（2026-12-06 下載，1,548 筆，1150102～1151204）逐筆核對，6 個值都相符：11-30 3105 3,000、5347 24,000、6488 11,000；12-01 6488 29,000；12-03 6488 41,000；12-04 5347 547,000。
  - [Q097](../questions/Q097-otc-current-month-ohlcv-vs-trading-stock.md) **4／4 PASS**（[run](../runs/2026-12-06_Q097_r105.md)，failing → passing）；[Q096](../questions/Q096-current-month-ohlcv-vs-stock-day.md) **4／4 PASS**（[run](../runs/2026-12-06_Q096_r105.md)，C2 重疊日 9 列，含上櫃 3 列）。
- 復發防線：Q096 C2（全表重疊日）。新的重疊日（12-31 起）若有上櫃鉅額交易，C2 會報差額 = 鉅額股數的列，要補 `blk` 清單再判斷（題卡已知限制已寫）。
- 已知限制（方案 A）：上櫃成交量序列在月份交界換口徑（上月不含鉅額、當月含），量能類題目要揭露。方案 B／C（統一口徑）沒做，需要時另開 issue 由使用者決定成本。
