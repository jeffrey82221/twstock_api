---
id: I044
title: 上櫃日 K 的成交量在兩條路徑定義不同：當月表（TPEx dailyQuotes）含鉅額交易、單位是股；歷史表（TPEx tradingStock）不含鉅額、是張 × 1000。5347 12-04 差 547,277 股（5%），月底重疊日兩張表的成交量對不上，UNION 不會去重
severity: S3                 # 成交量差 0.01%～5%（有鉅額交易的日子）；用成交量的決策、跨月拼接、UNION 去重會受影響，價格不受影響
dimension: 一致性
layer: L1（adapter／契約：兩條路徑取的上游報表成交量口徑不同，db/poc README 寫「月份結束後同一天兩張表的值相同」）
status: diagnosed            # 2026-12-05 第 100 輪指令 7 執行 Q097 時發現並診斷（指令 4）；不改程式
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
