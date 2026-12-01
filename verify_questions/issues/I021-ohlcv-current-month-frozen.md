---
id: I021
title: 日 K 當月那一列在 insert 當天就凍結，之後的交易日永遠不會進來
severity: S3
dimension: 及時性（另含完整性：該月月底前的交易日缺）
layer: L3（seed 產生未結束的月份）＋ 流程
status: closed
pop_tables: [raw_ohlcv_monthly, ohlcv_daily]
seeds: [ohlcv_monthly_list]
found_by: [Q011]
---

## 症狀（附可重現的 SQL）

台北時間 2026-11-27，所有有 11 月日 K 的股票（5 檔）最新一筆都是 2026-11-25，缺 11-26。

```sql
SELECT stk_code, max(trade_date) FROM pop.ohlcv_daily WHERE trade_date >= DATE '2026-11-01' GROUP BY 1
```

[Q011](../questions/Q011-technical-ma60-volatility.md) C6（freshness）3／3 違規。

## 證據

- `db/poc/ohlcv_monthly_list.sql` 用 `generate_series(..., CURRENT_DATE, INTERVAL '1 month')`，所以當月的 `(stk_code, 2026-11-01)` 會進母體；`raw_ohlcv_monthly` 對它打一次 `/api/ohlcv?from=月初&to=月底`，回應裡只有「當天以前」的交易日。
- seed 列 insert 後 IMMV 就固定（README §1「修復要閉環」），11 月這一列不會再更新。`job_control.http_log`：`from=2026-11-01` 的請求在 11-23 ～ 11-25 之間，之後沒有。
- 近 30 天的 http_log 裡，只有當月（2026-11）是在月底前抓的；過去的月份都是月底後才 insert，所以完整。這個問題只影響「抓的時候還沒結束的那個月」。
- 其他每月取樣的 seed（估值、法人、外資持股、月營收、借券）都是「取樣日當天的快照」，不是「一段期間」，不受影響。

## 根因

L3：母體包含尚未結束的期間，而期間型的回應在 insert 當下就凍結。流程上也沒有「當月要重爬」的步驟。

## 同類掃描

期間型（一列 = 一段期間）的 seed 只有 `ohlcv_monthly_list`。`finmind_news_monthly_list` 是單日；`sbl_history` 是「as_of 之前 31 天」，as_of 已過才 insert，不受影響。

## 修復方案（待使用者決定）

- **A（流程，不改程式）**：需要最新日 K 的題目（例：[Q011](../questions/Q011-technical-ma60-volatility.md)），在指令 3 補爬時先用 `crawl_delete_rows` 刪掉當月那一列，再 `crawl_insert_filtered` 重爬（每檔 1 次 TWSE／TPEx）。寫進 README §8.3。
- **B（L3）**：seed 只產生已結束的月份，當月改由另一個「當月日 K」seed 處理（rule 14、rule 20：不同更新節奏分 `_list`）。改 SQL 時依 §10.1 對照 db/poc/README.md 規則。
- 建議先用 A；[Q011](../questions/Q011-technical-ma60-volatility.md) C6 是回歸防線。

## 修復紀錄（2026-12-01，指令 5；使用者選方案 B）

- `db/poc/ohlcv_monthly_list.sql`（就地修改，rule 13 邊界修正）：`generate_series` 上界由 `CURRENT_DATE` 改成 `CURRENT_DATE − 1 month`，只產生已結束的月份。
- 新增 `db/poc/ohlcv_current_day_list.sql`（seed）：當月 1 號到昨天、週一到週五、掛牌日之後，每 `(stk_code, trade_date)` 一列；`raw_ohlcv_current_day.sql` 打 `/api/ohlcv?from=D&to=D`（單日 → backend `per_day_market`，同一天全市場 payload 磁碟快取、所有股票共用）；`ohlcv_daily_current.sql` 欄位同 `ohlcv_daily`。
- 查詢「歷史＋當月」用 `ohlcv_daily UNION ohlcv_daily_current`（pg_ivm 不支援 UNION，不能做成 view）。[Q011](../questions/Q011-technical-ma60-volatility.md) 全部 SQL 改讀 UNION；C2 改成兩張表各自唯一。
- `verify_questions/retry_failed.py` 加 `raw_ohlcv_current_day`；README §8.3 規則 5、`db/poc/README.md` 的 `ohlcv_monthly_list` 段改寫並新增 `ohlcv_current_day_list` 段。
- 測試：`tests/sql/test_sql_view_creation.py` 加月表上界＝上個月、日表＝當月 1 號到昨天的平日；`pytest -q` 550 passed（`tests/sql` 211）。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | `CURRENT_DATE`、`date_trunc` 只在兩個 `_list`；`raw_ohlcv_current_day` 只用 `custom.date_to_iso`（immutable） |
| 2、9、11 | `_list` 不呼叫 `http_get_content`；raw 有 `_list` 上游，一個 (stk_code, trade_date) 一個 payload |
| 6、7 | 日表 (stk_code, trade_date) 唯一（generate_series 步長 1 天）；主鍵取自 `_list` |
| 13 | 兩個上界（上個月、昨天）都寫在 generate_series；平日與掛牌日是母體定義 |
| 14、15、20、21 | 日粒度與月粒度分開兩張 `_list`（rule 14）；更新節奏不同（每月 vs 每天，rule 20） |
| 16 | 正規化只用 CROSS JOIN LATERAL；合併兩張表放在查詢端（UNION 不能進 IMMV） |
| 17 | 不是事件 seed |
| 18 | `ohlcv_monthly_list` 欄位不變、只修邊界 → 就地；新的三張是新增 |
| 22 | 沒有包在函式裡的巢狀 JSON 路徑 |

## 重爬與驗證

1. `poc_rebuild_views`（66 個 view）→ drift：`ohlcv_monthly_list` changed、新的三張 missing／invalid_sql → 依序 `replace_hidden_view`＋`create_seed_table`、`create_immv`（raw）、`create_immv`（正規化），drift 0。`hidden.ohlcv_monthly_list` 上界 2026-11-01；pop 沒有孤兒（12 月還沒有列）。
2. 11 月 15 列（2026-11-23～27 insert，最後一天 11-25 或 11-27）：`crawl_delete_rows {month_start_date: 2026-11-01}` dry run 15、pin 15 → deleted 15（0 HTTP）→ 重爬。**過程中的錯誤**：重試迴圈只用月份當條件，`crawl_insert_filtered` 依預設順序多補了 36 檔原本沒爬過的 11 月（完整、正確的資料；TWSE／TPEx 約 36 次呼叫）。最後原本 15 檔全部補回，每檔 21 個交易日、最後一天 11-30；11 月共 51 列、raw 0 NULL、0 錯誤。
3. 當月日表：今天 12-01 沒有已結束的交易日，`hidden.ohlcv_current_day_list` 0 列（設計如此）。用 `CURRENT_DATE = 2026-11-27` 代入同一段 SQL：19 個平日（11-02～11-26）× 1,047 檔；`/api/ohlcv?stk_code=2330&from=2026-11-26&to=2026-11-26` → `per_day_market`、1 列（TWSE MI_INDEX），6488 → TPEx dailyQuotes，回應格式與月表相同。
4. [Q011](../questions/Q011-technical-ma60-volatility.md) 6／6 PASS（C6 freshness：最新 11-30 = 預期；[run](../runs/2026-12-01_Q011.md)）。
5. 復發報警：Q011 C6；`tests/sql` 的上界測試。

## 未處理

- `ohlcv_current_day_list` 沒有 cron 排程（目前所有 cron 都沒啟用）。之後若要自動每日補，要 `crawl_set_schedule`（§8.3 規則 7，留給使用者決定）。

## 提交與 CI

- `342edeb`（PR #82），run 46667155370：7／8，`test-live-sql` 的 `ohlcv_current_day_list`、`raw_ohlcv_current_day`、`ohlcv_daily_current` 回 0 列——**程式造成的**：今天是 12-01，「當月 1 號到昨天」是空的，而 live view 測試要求每個 view 至少 1 列；月初的最新日 K 也會因此拿不到。
- 修正：起點改成「當月 1 號」與「7 天前」較早者（`LEAST(date_trunc('month', CURRENT_DATE), CURRENT_DATE − 7)`），至少 5 個平日；回看到上個月的日子與 `ohlcv_monthly_list` 重疊、值相同（查詢端 UNION 去重）。`tests/sql` 的測試改成這個範圍並要求 ≥ 5 天；`replace_hidden_view` 後 hidden 有 11-24～11-30 共 5 天。
- `b10a20c`：修正後 8／8 通過。
