---
id: I027
title: TTM 取「最近 N 個有資料的期」而不檢查是否連續，上游缺一期時 TTM 會跨 N＋1 期（FinMind 季財報 2 列、I023 的月營收也是這個機制）
severity: S1                 # 值看起來正常；目前實際受影響的只有 2001-01-01 的 2 列，但機制在三個 TTM 計算都有
dimension: 一致性
layer: L1（＋L0：上游缺期）
status: closed
pop_tables: [raw_yearly_financials, raw_monthly_revenue, raw_monthly_revenue_twse, monthly_revenue_twse]
seeds: [financial_year_list, financial_month_list, financial_month_twse_list]
found_by: [Q035]
---

## 症狀（附可重現的 SQL）

出 [Q035](../questions/Q035-finmind-ttm-eps-vs-mops.md) 時掃 `raw_yearly_financials`（FinMind 年度財報）的 `eps.ttm_quarters`：76 列有 4 季，其中 2 列的 4 季不連續（第 1 季與第 4 季相隔 366 天，正常是 273–276 天）：

```sql
WITH r AS (
  SELECT stk_code, as_of, ARRAY(SELECT jsonb_array_elements_text(financials->'eps'->'ttm_quarters'))::date[] AS q,
         financials->'eps'->>'ttm' AS ttm
  FROM pop.raw_yearly_financials WHERE jsonb_array_length(coalesce(financials->'eps'->'ttm_quarters', '[]'::jsonb)) = 4
)
SELECT stk_code, as_of, ttm, q, q[1] - q[4] AS span_days FROM r WHERE q[1] - q[4] > 280
```

| 代號 | as_of | TTM EPS | 用到的 4 季 |
| --- | --- | ---: | --- |
| 1103 | 2001-01-01 | −0.40 | 2000Q3、2000Q2、**1999Q4、1999Q3**（缺 2000Q1） |
| 2330 | 2001-01-01 | 5.76 | 同上 |

## 根因

- **L1**：[`app/service.py`](../../app/service.py) `_ttm_value`（139–149 行）把 `as_of` 前所有有值的季排序後取前 4 個（`eligible[:4]`），只檢查個數不檢查連續；缺 2000Q1 時就往前多拿 1999Q3。
- **L0**：FinMind `TaiwanStockFinancialStatements` 沒有這兩家公司 2000Q1 的資料。

同一個寫法在另外兩處：

| 位置 | 用途 | 影響 |
| --- | --- | --- |
| `app/service.py` 441–442 行 `eligible_mr[:12]`、`[12:24]` | FinMind 月營收 TTM、TTM YoY | 上游缺月時跨 13 個月（目前 `raw_monthly_revenue` 只有 [Q013](../questions/Q013-monthly-revenue-two-sources.md) 補的 18 列，沒有掃到） |
| `app/service.py` 654–655 行 `eligible[:12]`、`[12:24]` | TWSE／MOPS 月營收 TTM、TTM YoY | **就是 [I023](I023-mops-revenue-page-truncated.md) 的 TTM 錯值機制**：MOPS 9 月頁截斷 → 缺 9 月 → TTM 跨 13 個月 |

## 同類掃描

| 範圍 | 結果 |
| --- | --- |
| `raw_yearly_financials` 76 列有 4 季的 TTM | 2 列不連續（上表） |
| `monthly_revenue_twse` | [I023](I023-mops-revenue-page-truncated.md) 的 6 列（as_of 2026-11-10 的 TTM 缺 9 月）；其餘沒有缺月 |
| `grep -n "\[:4\]\|\[:12\]\|\[12:24\]" app/*.py` | 只有上表三處 |

## 修復方案

- **改哪些檔**：`app/service.py`：TTM 只在「最近 N 期連續」時計算（季：相鄰兩季差 3 個月；月：相鄰差 1 個月），不連續回 `None` 並在回應附 `ttm_gap`（缺哪一期）。三處抽成同一個 helper。
- **測試**：`tests/source/` 對三個函式各加缺一期的 fixture，斷言回 `None`。
- **_v2 SQL**：不需要（欄位不變，值變成 NULL）。
- **影響的既有列**：`raw_yearly_financials` 2 列（FinMind 2 次）；`monthly_revenue_twse` 6 列與 [I023](I023-mops-revenue-page-truncated.md) 一起重爬。
- **重打 API 次數**：FinMind 2 次＋[I023](I023-mops-revenue-page-truncated.md) 的約 30 次 MOPS。
- **復發報警**：[Q035](../questions/Q035-finmind-ttm-eps-vs-mops.md) C5（TTM 4 季連續，窗口內）；[I023](I023-mops-revenue-page-truncated.md) 的 [Q013](../questions/Q013-monthly-revenue-two-sources.md) C3（營收月唯一）間接抓得到月營收缺月。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

- `app/service.py`：新增 `_quarters_consecutive`、`_months_consecutive`。`_ttm_value`（季）在 4 季不連續時回 `None`（`ttm_quarters` 照列實際找到的 4 季，供診斷）；`query_revenue`（FinMind 月營收）與 `query_revenue_twse`（MOPS 月營收）最近 12 個月不連續時 `ttm_value` 為 `None`，24 個月不連續時 `ttm_yoy_pct` 為 `None`。
- 與方案的差異：沒有另外加 `ttm_gap` 欄位。值變 NULL、`ttm_quarters` 仍列出實際用到的季，已足夠診斷，也不用改正規化 SQL。
- 測試（`tests/source/test_revenue_twse_source.py`）：季 TTM 缺 2000Q1 → `None`、連續 → 4；MOPS 月營收缺 2026/09 → TTM 與 TTM YoY 都 `None`、連續 → 1200／0%；FinMind 月營收缺 2026/09 → `None`、只缺前一年的 2025/03 → TTM 1200 但 TTM YoY `None`。9 passed；`pytest -q` 521 passed（加 FinMind 測試前）。
- 復發報警：[Q035](../questions/Q035-finmind-ttm-eps-vs-mops.md) 新增 C6（全表 TTM 非 NULL 時 4 季一定連續；修前 2 列違規）。月營收缺月由 [I023](I023-mops-revenue-page-truncated.md) 的實體重複剖析與 Q002 唯一性斷言抓。

## 重爬與驗證

| seed | filters | dry run | 執行 | 重爬 | 結果 |
| --- | --- | --- | --- | --- | --- |
| `financial_year_list` | 1103、2330；`year_start_date` 2001-01-01 | 2 列、pin 2、`raw_yearly_financials` 1:1 | deleted 2（64 → 62），0 次 HTTP | inserted 2，0.67 秒（FinMind 2 次） | 兩列 `eps.ttm` 由 −0.40、5.76 變成 NULL，沒有 source_errors |
| `financial_month_twse_list` | 2308、2882、3045 × as_of 2026-10-10、2026-11-10（與 [I023](I023-mops-revenue-page-truncated.md) 共用） | 6 列、pin 6、兩張 IMMV 1:1 | deleted 6，0 次 HTTP | 先用 curl 暖 API 快取（6 個 200），inserted 6，0.06 秒 | 見 I023「重爬與驗證」 |

- [Q035](../questions/Q035-finmind-ttm-eps-vs-mops.md)：6／6 PASS（[run](../runs/2026-11-30_Q035.md)），C6 修前 2 → 0。


## 提交與 CI

- `2991947` push 到 `enhance/data_quality`（PR #82），run 46455287475：7／8 通過，`test-live-sql` FAIL。原因是上游：`raw_sbl_history`／`sbl_history` 的 TWSE SBL `t13sa870` 回 HTTP 200 的「網站維護中 - 臺灣證券交易所」HTML（adapter `JSONDecodeError`），第一次另有 `foreign_ownership` 45 秒逾時。本機同一 URL 在 2026-12-01 00:03–01:11 也回維護頁（00:10、00:29 偶爾回 JSON，後端輪流維護）。本 commit 只改 `app/service.py` 的 TTM，與 SBL 無關。
- 依指令 8 `gh run rerun --failed` 兩次（16:01、16:13 UTC），都只剩 SBL 兩個 view 失敗、訊息相同。SBL 恢復後重跑最新的 run 確認（之後的 commit 的 CI 也包含本 commit）。
