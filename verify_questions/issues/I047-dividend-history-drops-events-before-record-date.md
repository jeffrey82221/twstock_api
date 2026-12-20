---
id: I047
title: FinMind 股利歷史（/dividend/history）漏掉「除息日已過、基準日還沒到」的事件：3040、8070 的 12-17 除息不在事件母體，股利表永遠缺這一筆
severity: S2                 # 完整性：真缺值。Q105 決策裡殖利率最高（3040 15.3%）的事件變成「資料不足」
dimension: 完整性
layer: L1（adapter：query_dividend_history 的取數窗口，I012 的同一個失效模式）
status: closed
pop_tables: [raw_dividend_history, dividend_event_list, raw_dividend, dividend]
seeds: [company_finmind_list, dividend_event_list]
found_by: [Q105]
---

## 症狀（附可重現的 SQL）

[Q105](../questions/Q105-recent-ex-events-history-record-date-lag.md) 第 113 輪：C1 FAIL 2、C2 FAIL 2（可比對 5）。TWT49U 2026-12-17 除息的 3040 遠見（息 3.5 元）、8070 長華*（息 0.8 元）不在 `pop.dividend`；兩家的股利歷史最新事件分別是 2025-06-27、2026-06-17。

```sql
SELECT h.stk_code, max(e->>'cash_ex_dividend_date') AS history_latest_ex
FROM pop.raw_dividend_history h
CROSS JOIN LATERAL jsonb_array_elements(coalesce(h.dividend_history->'events', '[]'::jsonb)) e
WHERE h.stk_code IN ('3040', '8070') GROUP BY 1;
-- 3040 2025-06-27、8070 2026-06-17（TWT49U：兩家 2026-12-17 除息）
```

## 證據

- 2026-12-20（週日）直接呼叫 API：
  - `/api/company/3040/dividend/history`、`/api/company/8070/dividend/history`：沒有 12-17 的事件。
  - `/api/company/3040/dividend?as_of=2026-12-19`：回 12-17、現金 3.5 元（公告日 12-02）；8070 回 12-17、0.8 元。
  - 12-08、12-10 除息的 6277、2330、6438 在歷史裡（基準日 12-14、12-16 前後，已過）。
- `app/service.py` `query_dividend_history`：`end = date.today()`，向 FinMind `TaiwanStockDividend` 要「20 年前到今天」。FinMind 以 `date` 欄（**除權息基準日**，約在除息日後 5 個營業日）過濾 start／end，所以基準日還沒到的事件不會回。
- 同一個失效模式 [I012](I012-finmind-dividend-window-drops-event.md) 已在 `query_dividend`（`/dividend?as_of=`）修掉：`end = as_of + FINMIND_DIVIDEND_RECORD_LAG_DAYS`（31 天），再由 `_pick_dividend` 只留除息日 ≤ as_of；歷史端點沒有一起改。
- `raw_dividend_history` 一家公司只抓一次（`company_finmind_list` 一列一包），抓取前約一週內除息的事件之後也不會補，`dividend_event_list` 不會產生它，`raw_dividend`、`dividend` 就一直沒有。

## 根因

L1：adapter 把「今天」直接當 FinMind 的 end_date，但上游過濾欄位（基準日）不是我們判斷事件已發生的欄位（除息日）。I012 修 `query_dividend` 時沒有掃到同檔案的 `query_dividend_history`。

## 同類掃描

1. **FinMind 股利的兩個端點**：只有 `query_dividend_history` 還用 `end = today`（`query_dividend` 已是 as_of + 31 天）。yfinance 版（`query_dividend_history_yfinance`）以除息日為索引，不受影響。
2. **目前 `pop.raw_dividend_history` 的 14 家**（2026-12-20，對每家呼叫 `/dividend?as_of=2026-12-20` 比最新除息日）：
   - 真的漏事件：**3040、8070**（12-17，本 issue）。
   - 2414（11-06）、2890（10-07）：`/dividend` 回的是現金增資除權（year「不適用」、現金與股票都是 0），歷史依 [I024](I024-dividend-rights-issue-as-event.md) 排除是對的；但 `/dividend?as_of=` 把它當成「最近一次股利」回傳，是不同根因 → 另開 [I048](I048-dividend-as-of-returns-rights-issue.md)。
   - 其餘 10 家一致。
3. **其他 FinMind 資料集**：`/revenue`、`/financials`、`/news/finmind` 的上游日期欄就是資料本身的日期（營收月、財報期、新聞日），不是「事件後的另一個日期」，沒有這個模式。

## 修復方案

**方案 A（建議）**：`app/service.py` `query_dividend_history` 的 end_date 改成 `today + FINMIND_DIVIDEND_RECORD_LAG_DAYS`，轉成 event 後只留 `reference_date <= today`（除息日還沒到的預告事件不收，下游用 `reference_date` 當 `raw_dividend` 的 as_of，未來的 as_of 會讓 PIT 稽核 K1 報警；與 I012「不前視」一致）。
- 改的檔：`app/service.py`（約 5 行）、`tests/source/test_finmind_dividend.py`（新增歷史端點的重現測試：除息日 ≤ 今天、基準日 > 今天的事件要在；除息日 > 今天的事件不在）。
- 不需要 `_v2` SQL（只改 adapter，SQL 與欄位不變）。
- 影響的既有列：`raw_dividend_history` 3040、8070 兩列（其餘 12 家沒有落在窗口內的事件）。
- 重爬：`crawl_delete_rows` 刪 `raw_dividend_history` 這 2 列（先 dry run）→ `http_cache_evict` 這 2 個 `/dividend/history` URL → `crawl_insert_filtered company_finmind_list {stk_code: [3040, 8070]}`（FinMind 2 次）→ `dividend_event_list` 會多 2 列 → `raw_dividend`／`dividend` 各 2 列（FinMind 2 次）。合計約 4 次 FinMind。
- 已知限制（不在本 issue）：`raw_dividend_history` 一家只抓一次，抓取之後才除息的事件要等重新抓歷史（pg_cron 排程 SETUP (9) 尚未設定）。本修復只保證「抓取當下已除息的事件都在」。

## db/poc 規則檢查

不動 db/poc SQL，不適用。

## 修復紀錄

修復 agent [fixes/I047.md](../fixes/I047.md)：`ae3e083` 把 `query_dividend_history` 向 FinMind 查的結束日延後 `FINMIND_DIVIDEND_RECORD_LAG_DAYS`（31 天，基準日約在除息後 5 個交易日），再以除息日 ≤ 今天過濾，不收未來事件；新增 `test_history_keeps_event_past_ex_date_before_record_date`、`test_history_drops_announced_future_event`。CI run 50522626641 8／8；2026-12-20 02:26 ～ 02:27 持 fix 鎖重啟 API（pid 43228），上線紀錄 `07777d7`。

## 重爬與驗證

- 刪除重爬：`company_finmind_list {3040, 8070}` 刪 2、pinned 2 → 重爬 2；`dividend_event_list {3040, 8070, 2026-12-17}` 補 2（FinMind 共 4 次，見 LEDGER 重爬紀錄）。
- found_by：[Q105 r115](../runs/2026-12-20_Q105_r115.md)（第 115 輪修復同步，在基準日 12-23 之前）**5／5 PASS**；C1 2 → 0、C2 2 → 0、C3 可比對 3 → 5；3040 殖利率 15.28% → 高息事件。
- 復發防線：Q105 C1、C2（上市）；[Q108](../questions/Q108-otc-recent-ex-events-exdailyq.md)（上櫃，draft）C1、C2。已知限制（`raw_dividend_history` 一家只抓一次、重抓排程未設定）寫進 Q105 卡片。

## 修復驗證失敗
