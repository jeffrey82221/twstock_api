---
id: I048
title: /dividend?as_of= 把現金增資除權（year「不適用」、現金與股票股利都是 0）當成「最近一次股利」回傳：2414 as_of 2026-12-20 回 11-06、2890 回 10-07
severity: S2                 # 定義上是有效性的錯值（S1），但 pop 0 列受影響（raw_dividend 只用真事件日查詢），依後果調為 S2：直接呼叫 API（MCP、外部使用者）拿到 0 元「股利」
dimension: 有效性
layer: L1（adapter：_pick_dividend 沒有套用 I024 的排除規則）
status: closed
pop_tables: [raw_dividend, dividend]
seeds: [dividend_event_list]
found_by: [I047 同類掃描（2026-12-20）]
---

## 症狀（附可重現的 SQL）

`/api/company/2414/dividend?as_of=2026-12-20` 回：

```json
{"year": "不適用", "reference_date": "2026-11-06", "cash_dividend": 0.0, "stock_dividend": 0.0,
 "cash_ex_dividend_date": "", "stock_ex_dividend_date": "2026-11-06", "announcement_date": "2026-10-30"}
```

2890 回 2026-10-07 的同類列。兩家真正的最近一次股利是 2414 2026-07-23、2890 2026-07-23。

`pop.dividend` 目前沒有受影響的列（可重跑確認）：
```sql
SELECT stk_code, reference_date, dividend_year, cash_dividend, stock_dividend
FROM pop.dividend WHERE dividend_year = '不適用' OR (coalesce(cash_dividend, 0) = 0 AND coalesce(stock_dividend, 0) = 0);
-- 2026-12-20：0 列
```

## 證據

- [I024](I024-dividend-rights-issue-as-event.md)（2026-12-01）在 `_dividend_row_to_event`（歷史端點）與 `dividend_event_list.sql` 排除了現金與股票都是 0 的列；`_pick_dividend`（`query_dividend` 用）沒有改，`ref <= as_of` 的最新一列就算是增資除權也會被選上。
- 管線影響：`raw_dividend` 的 as_of 是 `dividend_event_list` 的事件日（真股利），`_pick_dividend` 選到的是當天的真事件，所以 `pop.dividend` 0 列錯。只有在同一天既有增資除權又有股利時才會選錯（目前沒有）。
- 直接呼叫的影響：`as_of` 是任意日期（例：今天）時，增資除權之後、下一次股利之前，回的是 0 元的「股利」；用它算殖利率會是 0。
- 2414 的 11-06 是現金增資（Q101 第 107 輪：FinMind 原始回應 year「不適用」，TWT49U 標「權」）。

## 根因

L1：I024 只修了歷史端點與事件母體，單筆端點共用的 `_pick_dividend` 沒有同一條排除規則。

## 同類掃描

- yfinance 版（`/dividend/yfinance`）：Yahoo 的 dividends 只有現金股利，沒有增資除權列，不受影響。
- 其他用 `_pick_dividend` 的地方：只有 `query_dividend`。

## 修復方案

**方案 A（建議）**：`_pick_dividend` 跳過現金與股票股利都是 0 的列（與 `_dividend_row_to_event` 同一個條件，抽成共用函式）。
- 改的檔：`app/service.py`（約 5 行）、`tests/source/test_finmind_dividend.py`（增資除權之後的 as_of 回上一次真股利）。
- 不需要 `_v2` SQL；`pop` 0 列受影響，不必重爬。`/dividend?as_of=` 的 HTTP 快取在下次呼叫時重算（API 磁碟快取存的是 FinMind 原始回應，不受影響）。

## db/poc 規則檢查

不動 db/poc SQL，不適用。

## 修復紀錄

修復 agent [fixes/I048.md](../fixes/I048.md)：`2f8f187` 新增 `_is_non_dividend_row`（現金＋股票 = 0），`_dividend_row_to_event`（I024）與 `_pick_dividend` 共用，`/dividend?as_of=` 跳過現金增資除權列，回前一次真股利；新增 `test_as_of_after_rights_issue_returns_previous_real_dividend`。CI run 50522727287 第一次 7／8（`test-live-sql` 的 `poc.raw_ohlcv_current_day` 45 秒逾時，上游），rerun 8／8；與 I047 一起上線（`07777d7`）。

## 重爬與驗證

- 不需重爬：`pop.dividend` 0 元事件修前修後都是 0 列（I024 已擋事件母體）。
- 驗證：修復 agent 直接呼叫 `/api/company/2414/dividend?as_of=2026-12-20` → 2026-07-23、現金 3.0；2890 → 2026-07-23、現金 1.1、股票 0.2（修前都是 11-06／10-07 的「不適用」0 元）。第 115 輪驗證 agent 全表 0 元事件 0 列。
- 復發防線：單筆端點由 `tests/source/test_finmind_dividend.py` 擋；事件母體由 [Q108](../questions/Q108-otc-recent-ex-events-exdailyq.md) C4（draft，7715、6596 負對照）擋。沒有問題卡直接打任意 `as_of` 的單筆端點（pop 不這樣查），不另出題。

## 修復驗證失敗
