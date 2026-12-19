---
id: I016
title: yfinance 季／年財報的 TTM 欄位全部是 NULL——Yahoo 只保留最近約 5 季，歷史 as_of 的列被凍結成「found=true 但全空」
severity: S2
layer: L0 + L3（seed 設計）+ L1（found 語意）
status: closed
pop_tables: [raw_quarterly_financials_yfinance, financial_quarterly_yfinance, raw_yearly_financials_yfinance, financial_yearly_yfinance]
seeds: [financial_year_yfinance_list, financial_quarter_yfinance_list]
found_by: [Q007]
---

## 症狀（附可重現的 SQL）

兩張 yfinance 財報表合計 1,331 列，TTM 相關欄位**全部**是 NULL；季表有一半的列連最新一季都沒有。`pop_raw_quality` 卻把這些列算成 100% 可用（回應是 `found=true`）。

```sql
SELECT t, count(*) AS n, count(eps_ttm) AS eps_ttm_nn, count(revenue_ttm) AS rev_ttm_nn,
       count(net_income_ttm) AS ni_ttm_nn, count(operating_margin_pct) AS opm_nn, count(latest_quarter_eps) AS lq_eps_nn
FROM (SELECT 'q' AS t, * FROM pop.financial_quarterly_yfinance
      UNION ALL SELECT 'y', * FROM pop.financial_yearly_yfinance) x
GROUP BY t
```

| 表 | 列數 | eps_ttm | revenue_ttm | net_income_ttm | operating_margin_pct | latest_quarter_eps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 季（as_of 2025-03-31 ～ 2025-09-30） | 562 | 0 | 0 | 0 | 0 | 275 |
| 年（as_of 全部 2026-01-01） | 769 | 0 | 0 | 0 | 0 | 767 |

[Q007](../questions/Q007-quarterly-eps-yfinance-vs-mops.md) C2 對 5 檔的 8 列全部違規。

## 證據

直接呼叫 API（2026-11-26）：

| 請求 | 回應 |
| --- | --- |
| `/api/company/2330/financials/yfinance?as_of=2025-09-30` | `found: true`，`ttm_quarters: []`，所有數值 null |
| `…?as_of=2026-01-01` | `found: true`，`ttm_quarters: ["2025-09-30"]`，`latest_quarter_value: 17.44`，`ttm: null` |
| `…?as_of=2026-11-26` | `ttm_quarters: [2026-09-30, 06-30, 03-31, 2025-12-31]`，`ttm: 98.26`，營益率、營收 TTM 都有值 |

- Yahoo 的 `Ticker.quarterly_financials` 目前只有 2025-09-30 ～ 2026-09-30 共 5 季。TTM 需要 as_of 之前連續 4 季，所以只有 as_of 落在最近約兩季的公告期限之後，才算得出來。
- MOPS 對同一季的 EPS 和 yfinance 一致（[Q007](../questions/Q007-quarterly-eps-yfinance-vs-mops.md) C3：4 組可比對，0 違規），所以有值的部分是對的，問題只在「沒有值」。

seed 設計（`db/poc/`）：

- `financial_year_yfinance_list`：每家公司從 `trunc_year(CURRENT_DATE)` 起一年一列，所以 as_of 是當年 1 月 1 日（2026-01-01）。那天往前只有 1 季在 Yahoo 窗口內。
- `financial_quarter_yfinance_list`：由年表回應的 `ttm_quarters` 攤出季末日，as_of = 季末日。爬的當時 Yahoo 窗口較早，產生了 2025-03-31 ～ 2025-09-30；季末日當天該季本身尚未公告，TTM 又需要更早的 4 季。
- seed 列一旦寫入，IMMV 不會重抓。Yahoo 窗口往前移以後，這些 as_of 再也拿不到資料，但列已凍結成 `found=true` 的空結果。

API 語意（`app/yfinance_source.py`）：Yahoo 沒有 as_of 之前的季度時，仍回 `found: true`，也不記 source error。所以品質盤點把它算成可用，`retry_failed.py` 也不會挑它重試。

## 根因

- **L0**：Yahoo 只保留最近約 5 季的季報，無法回答歷史 as_of。
- **L3**：兩個 seed 產生的 as_of（當年 1/1、季末日）不是「Yahoo 窗口內、且 4 季都已公告」的日期；列寫入後凍結，窗口移動後無法補救。
- **L1**：沒有任何季度可用時回 `found: true`，把「拿不到」偽裝成「拿到了空資料」（和 [I010](I010-t86-failed-day-cached-as-empty.md)、[I014](I014-empty-answers-treated-as-failures.md) 同一類語意問題）。

## 修復方案（待使用者決定）

| 方案 | 做法 | 影響 | 成本 |
| --- | --- | --- | --- |
| A. 改 seed，只產生「爬得到」的 as_of（建議） | 季 seed 改為「每季公告期限」（`app/pit.py`），只保留 Yahoo 窗口內、且期限已過的季度（約最近 2 季）；隨時間往前滾動，每季期限一過就由 cron 爬一次，爬的當下就是 PIT 正確的快照，之後凍結也沒關係。年表 seed 同理改用期限日或直接停用 | rule 18：欄位不變但值全換 → 新增 `_v2` 或刪除既有 1,331 列後重爬 | 約 870 家 × 2 季 ≈ 1,740 次 yfinance 呼叫（寬鬆） |
| B. 修 API 的 found 語意（與 A 搭配） | 窗口內沒有 as_of 之前的季度，或湊不滿 4 季時回 `found: false`（`reason: outside_yahoo_window`），TTM 欄位才會被品質盤點看見 | 既有列的 `found` 會改變 → 需要重爬或刪除 | 只影響錯誤路徑 |
| C. 停用 yfinance 財報表 | 歷史季資料全部改用 MOPS（`mops_quarterly_financials` 已是 PIT、2013 起完整，含營收、營益率、EPS） | 刪除 4 個 view／IMMV 與 2 個 seed；下游若有人用 `eps_ttm` 要改讀 MOPS | 0 次呼叫 |

建議 **A＋B**：保留 yfinance 當 MOPS 的即時交叉驗證來源（[Q007](../questions/Q007-quarterly-eps-yfinance-vs-mops.md) C3），但只在它答得出來的日期發查。若不需要 yfinance 的營益率／TTM，**C** 最簡單。

不論選哪個，既有 1,331 列都要處理：A／B 要刪除重爬，C 直接刪除。

## 修復紀錄（2026-12-01，指令 5；使用者選 A＋B）

- **B（L1）早已在 `app/service.py`**（`_yf_anchored_ttm`、`_yf_financials_miss_reason`）：as_of 當天應已公告的最新一季起算、4 季連續才有 TTM；算不出來時 `found=false`＋reason（`not_covered_by_yahoo`／`expected_quarter_not_on_yahoo_yet`／`outside_yahoo_window`）。本次確認 `/financials/yfinance?as_of=2025-09-30` → `found=false, outside_yahoo_window`（修前 `found=true` 空結果）。
- **新發現（L0）**：重爬後 1,540 列只有 2 列 `found=true`（2330）。原因不是窗口：1101 等公司的 4 季都在 Yahoo（淨利 TTM 算得出來），但 Yahoo 沒有 **2025Q4 的 EPS**——台股公司多半只公告全年 EPS，Q4 單季 EPS 要以全年減前三季，Yahoo 不一定提供；任何連續 4 季都含 Q4，所以多數公司的 EPS TTM 永遠是 NULL。原本這些列被標成 `outside_yahoo_window`（錯的原因），新增 `eps_not_reported_on_yahoo`：4 季都在 Yahoo、只是缺 EPS。要從年報 EPS 推 Q4 是新功能（多打 Yahoo 年報），沒有做；Q007 已知限制寫明 EPS TTM 用 MOPS。
- **A（L3）**：
  - `db/poc/financial_quarter_yfinance_list.sql` 改從 `company_basic_info_list` 產生「最近已過的公告期限」（Q1 5/15、Q2 8/31、Q3 11/14、Q4 隔年 3/31；與 `_yf_expected_quarter` 的 financial=True 安全界一致），期限 > 今天 − 150 天，每家最多 2 列（相鄰兩個期限間隔加總至少 153 天，不會有第 3 列）。欄位沿用 `quater`（raw 本來就以它當 as_of），只換值 → 就地修改，raw／正規化 SQL 不動、IMMV 不重建。
  - `db/poc/financial_year_yfinance_list.sql` 改成最近已過的 3/31（上一個會計年度）。寫成單元素 `generate_series(GREATEST(期限, trunc_year(incorporation_date)), 期限)`，讓 LineageX 追得到上游欄位（第一版純 CURRENT_DATE 運算被 `tests/sql` 血緣測試擋下）。
  - `db/poc/README.md` 兩段改寫；[Q007](../questions/Q007-quarterly-eps-yfinance-vs-mops.md) C2 改成只檢查 `found=true` 的列（join raw），並加可比對列數。
- 測試：`tests/source/test_yfinance_financials_ttm.py` 加「4 季都在、缺 Q4 EPS → eps_not_reported」；`pytest tests/sql` 221 passed；`pytest -q` 全綠（見 commit）。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | `CURRENT_DATE`、`date_trunc` 只在兩個 `_list` |
| 2、9、11 | `_list` 不呼叫 `http_get_content`；季表上游由 `raw_yearly_financials_yfinance` 改成 `company_basic_info_list`（不再依賴另一個 raw 的回應產生母體） |
| 6、7 | (stk_code, quater)、(stk_code, year_start_date) 唯一；主鍵仍取自 `_list` |
| 13 | 期限與 150／366 天邊界寫在產生器（CASE＋WHERE 是母體定義：已過、且仍在 Yahoo 窗口內） |
| 14、20 | 季／年兩張 `_list` 維持分開；與 FinMind 版分流不變 |
| 16 | seed 不經 pg_ivm；raw／正規化沒有改 |
| 18 | 欄位不變、值全換：issue 方案的「刪除既有 1,331 列後重爬」，就地修改 |
| 22 | 沒有 JSON 路徑 |

## 重爬與驗證

1. `poc_rebuild_views`（69）→ drift 只有兩個 seed → `replace_hidden_view`。hidden：季表每家 2 列（2026-08-31、2026-11-14，共 2,094）、年表每家 1 列（2026-03-31，1,047）。
2. 刪除既有 1,331 列（全部是孤兒）：季表 562（依 as_of 分 3 批）、年表 769（2 批），pin 全部、0 次 HTTP、兩張 IMMV 都 1:1。
3. 季表重爬：原本有列的 770 家 × 2 個期限 = 1,540 列（每批 10 家 20 列；5 批 15 秒連線逾時重試成功）。加了 `eps_not_reported_on_yahoo` 後重啟 API，把被標成 `outside_yahoo_window` 的 690 列再刪除重爬一次（第一次的重做只做到 500 家：`server.select` 預設上限 1,000 列）。
4. 結果（1,540 列）：`found=true` 2（2330，EPS TTM 86.27、98.26）、`eps_not_reported_on_yahoo` 1,363、`outside_yahoo_window` 139（例：1216 的 Yahoo 淨利只到 2025-12-31，2026-08-31 要的 2025-09-30 已滾出）、`expected_quarter_not_on_yahoo_yet` 32、`not_covered_by_yahoo` 4。正規化表淨利 TTM 1,334、營收 TTM 1,329、最新一季 EPS 1,536 列有值（修前 TTM 0 列）。
5. 年表：2026-03-31 已在 Yahoo 窗口外（要的 2025Q1–Q4 已滾出），現在爬只會得到 `found=false`，沒有補爬；2027-03-31 起新列會在期限後 5 個月內可爬。
6. [Q007](../questions/Q007-quarterly-eps-yfinance-vs-mops.md)（draft）：C2 PASS（可比對 2；修前 8／8 違規）、C3 8 組 PASS、C4、C5 PASS；C1 的 4 列是 7769 的 MOPS 季報還沒補爬（與本 issue 無關）。
7. 復發報警：Q007 C2（`found=true` 卻沒有 TTM）；`pop_raw_quality` 現在會把窗口外的列算成不可用（found=false）。
8. yfinance 呼叫：約 1,040 次 Yahoo（API 內 1 小時快取，同一家公司的兩個期限共用）。

## 未處理

- 兩個 yfinance seed 沒有 cron 排程；期限過後 2 個期限內要爬到，否則該期限滾出母體。要自動化需 `crawl_set_schedule`（§8.3 規則 7，留給使用者）。
- 從年報 EPS 推 Q4 單季 EPS（讓多數台股也有 EPS TTM）需要 adapter 多抓 Yahoo 年報，是新功能，另議。

## 提交與 CI

- `3968dac`（PR #82），run 46674041783：第一次 7／8，`test-live-sql` 的 `raw_ohlcv_current_day`（I021 的新 view，單日要冷抓 TWSE MI_INDEX 全市場 payload）45 秒逾時；`rerun --failed` 後 8／8 通過。
