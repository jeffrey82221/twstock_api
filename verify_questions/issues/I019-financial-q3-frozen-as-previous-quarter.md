---
id: I019
title: 金融股在 Q3 期限當天還拿不到 Q3，adapter 回上一季，被凍結成重複的季度
severity: S2
dimension: 唯一性／及時性
layer: L1（fallback 到舊季度）＋ L3（金控 Q1／Q3 期限是 60 天，不是 45 天）＋ L0（2882 2026Q3 晚於 11/14 才上 t163sb04）
status: closed
pop_tables: [raw_mops_quarterly_financials, mops_quarterly_financials]
seeds: [mops_quarterly_financials_quarter_list]
found_by: [2026-11-27 指令 1 維度剖析, Q010]
---

## 症狀（附可重現的 SQL）

```sql
SELECT stk_code, fiscal_year, quarter, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.mops_quarterly_financials WHERE fiscal_year IS NOT NULL
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

2882 2026Q2 出現兩次：as_of 2026-08-31（Q2 期限）與 2026-11-14（Q3 期限）。11-14 那列應該是 Q3。

## 證據

- 直接呼叫 API（2026-11-27）：`/api/company/2882/quarterly-financials?as_of=2026-11-14` 與 `?as_of=2026-11-27` 都回 `fiscal_year 2026、quarter 2、available_date 2026-08-31`。到今天 MOPS t163sb04 仍查不到 2882 的 2026Q3。
- `app/mops_quarterly_financials._scan_quarters`：查不到當季就往前一季找，最多 `MAX_LOOKBACK_QUARTERS` 季，所以「Q3 還沒上 MOPS」會回 Q2，而且 `found=true`。
- `app/pit.py` 對金融業只延長 Q2 期限（8/31），Q1／Q3 仍是 45 天（5/15、11/14）。2025 年的 2882 Q1／Q3 都拿得到，但那些列是事後才爬的，無法證明期限當天已公告。
- seed 每季在期限當天產生一列；這一列一旦在上游公告前被爬，就永遠凍結成上一季（與 [I016](I016-yfinance-financials-ttm-always-null.md) 同型：失敗被當成成功）。

## 根因

L1：拿不到應有的季度時，用舊季度冒充。是否還有 L3（金融業 Q1／Q3 的法定期限比 45 天長），要對照法規或 MOPS 實際公告日才能確定。

## 同類掃描

`ENTITY_KEYS` 剖析：其他股票、其他季度都沒有重複季度（1 組）。目前只有 2882 一檔金融股有季報資料。

## 修復方案

1. L1：期限已過但當季還沒上 MOPS 時，回 `found=false`、`reason=not_yet_published`，不要回舊季度。`retry_failed.py` 之後會重爬。
2. 確認金融業 Q1／Q3 的公告期限；若比 45 天長，`app/pit.py` 與 seed（`mops_quarterly_financials_quarter_list.sql`）要一起改（[I002](I002-point-in-time-look-ahead.md) 的 PIT 規則）。
3. 修好後用 `crawl_delete_rows` 刪掉 2882 as_of 2026-11-14 這一列並重爬（1 列、MOPS 約 4 次呼叫）。
4. [Q010](../questions/Q010-financial-holding-valuation.md) C3（唯一性）是回歸防線。

## 修復紀錄（2026-11-30，指令 5）

### 期限確認（方案第 2 點）

證交所的期限公告（[台灣英文新聞轉載 2021 年 Q3 期限](https://www.taiwannews.com.tw/zh/news/4334181)；2025、2026 年的 Q1／Q3 期限見 [經濟日報](https://money.udn.com/money/story/5607/9117113)、[經濟日報](https://money.udn.com/money/story/5607/9852721)、[旺得富](https://wantrich.chinatimes.com/news/20251104900734-420101)）：

| 期間 | 金控以外的上市公司 | 上市金控 |
| --- | --- | --- |
| 110 年 Q3 | 11-14（假日順延 11-15） | 11-29（14 家） |
| 114 年 Q3 | 11-14 | 11-29（13 家，假日順延 12-01） |
| 115 年 Q1 | 05-15 | 05-30（13 家，假日順延 06-01） |
| 115 年 Q3 | 11-14（假日順延 11-16） | 11-30（11-29 是週日） |

上市金控的 Q1／Q3 是季末後 60 天；銀行、保險等非金控的金融業 Q1／Q3 和一般公司一樣 45 天，Q2 都是 8/31。`公開發行公司財務報告及營運情形公告申報特殊適用範圍辦法` 第 2 條把金融業的期限交給各業別法令，沒有寫出天數，所以以證交所公告為準。假日順延沒有模型化（`app/pit.py` 只會晚、不會早）。

所以原本的 `as_of 2026-11-14` 對 2882 根本還沒到 Q3 期限：回 Q2 在新規則下是對的，但**列本身取樣錯了**（應該在 11-29 取樣）。另外 2026-11-27 MOPS t163sb04 還查不到 2882 的 2026Q3（L0，晚於 11-14；2026-11-30 已有，YTD EPS 6.94）。

### 程式

- `app/pit.py`：`FINANCIAL_HOLDING_CODES`（2880–2892、5880，含 2025 年併入台新的 2888 以保留歷史）、`is_financial_holding`；`quarterly_available_date`／`latest_available_quarter` 加 `holding`，Q1／Q3 60 天。
- `app/mops_quarterly_financials.py`：
  - 期限用 `holding`；
  - **L1**：公司有申報、但 as_of 應已公告的最新一季不在 MOPS 時，回 `found=false`、`reason=not_yet_published`（附 `latest_filed_quarter`），不再用舊季度冒充；
  - 最近 180 天內的季度，磁碟快取（`/tmp/valuation_cache/mops_quarterly`）超過 6 小時就重抓（`_cache_stale`）。否則晚申報公司出現前存下的全市場表會永遠缺這家公司。
- `db/poc/mops_quarterly_financials_quarter_list.sql`（L3，就地修改）：金控的 Q1／Q3 `as_of_date` = 季末 + 60。`db/poc/README.md` 該 seed 的段落同步更新。
- 測試：`tests/source/test_mops_quarterly_financials_source.py` 改 3 個舊測試（舊的「Q2 表空就回 Q1」正是 I019 的失效模式；2882 的期限改 05-30／11-29），新增 4 個（金控 11-14 回 Q2、11-29 回 Q3；金控 Q3 晚申報 → `not_yet_published`；非金控金融業仍 45 天；近期快取過期）；`tests/sql/test_pit_holding_codes_in_sync.py` 檢查 SQL 與 `pit.py` 的代號清單相同。`pytest tests/sql tests/source tests/endpoint`：462 passed。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | `_list` 允許 mutable（`CURRENT_DATE` 原本就有）；新增的是常數 `IN (...)` 與整數加法，沒有新的 mutable 操作 |
| 2、9、11 | 沒有呼叫 `http_get_content` |
| 6、7 | 主鍵仍是 (stk_code, quarter_end, as_of_date)；每家公司每季一列，只改 as_of_date 的值 |
| 13 | 邊界仍寫在 generate_series 與 `as_of_date <= CURRENT_DATE`；新期限也在產生器的 CASE 裡算，不是「多產生再 WHERE」 |
| 14、15、20、21 | 不新增時間維度、不分流 |
| 16 | 沒有 OUTER JOIN、window、DISTINCT、GROUP BY、CTE；`IN` 是常數清單不是 subquery |
| 17 | 不是事件 seed |
| 18 | 欄位與型別不變，修的是期限 bug → 就地修改，不需要 `_v2`。既有列中金控的 6 列 key 改變，依 §10.2 刪除後重爬 |
| 22 | 沒有 JSON 路徑 |

`pytest tests/sql/ -q`：198 passed（含 view 建立與血緣）。

## 重爬與驗證

1. 重啟 API；`poc_rebuild_views`（62 個 view）→ `pop_check_definitions`：只有 `mops_quarterly_financials_quarter_list` changed → `pop_update_mat_views(dry_run)`：`replace_hidden_view` → 執行 ok，drift 0。
2. hidden seed：2882 的 Q1／Q3 變成 05-30、11-29；2330 的 2026Q3 仍是 11-14。pop 裡 2882 的 6 列（05-15、11-14 × 2024–2026）變成孤兒。
3. 先 curl 暖 API：6 個新日期都 found=true，季度正確（2026-11-29 → 2026Q3，單季 EPS 1.99 = 6.94 − 4.95）。
4. `crawl_delete_rows {stk_code: 2882, as_of_date: [6 個舊日期]}`：dry run 6 列、pin 6、兩張 IMMV 1:1 → deleted 6（12 → 6），0 次 HTTP。`crawl_insert_filtered` 新的 6 個日期：inserted 6，0.1 秒。
5. 結果：`mops_quarterly_financials` 的 (stk_code, fiscal_year, quarter) 重複 1 組 → 0；2882 現在 12 季各一列（2023Q4–2026Q3），每列 as_of 就是該季的金控期限。
6. 斷言：用到 `mops_quarterly_financials` 的 15 題重跑，passing 題全部 PASS；[Q010](../questions/Q010-financial-holding-valuation.md)（draft）C3 唯一性 PASS（原本 FAIL），C1、C2 仍 FAIL（估值還沒補爬；[I020](I020-2882-twse-per-eps-vs-mops.md)）；Q007（draft）C1 的 4 個缺季都是 7769（還沒補爬），與本 issue 無關。
7. 復發報警：Q010 C3（唯一性）、§7.5 的 `(stk_code, fiscal_year, quarter)` 實體重複剖析；`tests/sql/test_pit_holding_codes_in_sync.py` 防止兩份代號清單分歧。

## 未處理（同類，另記）

- `app/service.py` 的 yfinance／FinMind 季度 PIT（`_is_quarter_before`、`_yf_expected_quarter`）不知道股票是不是金控，仍用 45 天：金控 Q1／Q3 在 5/16–5/29、11/15–11/28 之間會早 15 天看到。目前這兩條路徑的金控資料很少（I016 讓 yfinance TTM 全空），留待 I016 修復時一起處理。

## 提交與 CI

- `d2388ed`（PR #82），run 46472586206：7／8 通過（`test-sql` 含 `test_pit_holding_codes_in_sync`；`test-live-sql` 的 `raw_mops_quarterly_financials`、`mops_quarterly_financials` 通過）。`test-live-sql` FAIL 2 個：`raw_sbl_history`（TWSE SBL 維護頁）、`foreign_ownership`（45 秒逾時），與本 commit 無關。SBL 恢復後重跑。
- 重跑（2026-12-01，run 46472586206 第 2–4 次）：每次失敗的 view 都不同、都是 CI runner 連不到上游——GCIS 504（`company_business_items`）、`foreign_ownership` 45 秒逾時、TWSE `ConnectError`／`ConnectTimeout`（`raw_company_valuation`、`market_valuation_summary`、`raw_sbl_history`）。四次合起來 62 個 live view 每個都至少通過一次，沒有與程式相關的失敗。
