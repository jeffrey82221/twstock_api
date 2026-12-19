---
id: I032
title: product_revenue 與 financial_analysis 沒有公告時點；product_revenue 的 raw 以「營收月 1 號」當 as_of 呼叫 API，那天該月還沒結束（前視 40 天）
severity: S2                 # 目前的題目都以事件月／年度對齊，沒有拿它當可得時點；但欄位語意會誘導回測誤用
dimension: 時點正確性            # 2026-12-03 時點正確性從及時性拆出（使用者決定 3A）
layer: L3（seed 的 as_of 取錯時點）＋L5（正規化表沒有 available_date）
status: closed
pop_tables: [raw_product_revenue, product_revenue, raw_financial_analysis, financial_analysis]
seeds: [product_revenue_filer_list, financial_analysis_year_list]
found_by: [pit_audit.py（README §13，2026-12-01 第一次 PIT 稽核）]
---

## 症狀（附可重現的 SQL）

```sql
SELECT r.stk_code, r.ym, r.report_month, r.product_revenue->>'as_of' AS api_as_of,
       r.product_revenue->>'year' AS y, r.product_revenue->>'month' AS m
FROM pop.raw_product_revenue r WHERE r.stk_code = '1519' ORDER BY r.ym DESC LIMIT 3
-- 1519 | 11510 | 2026-10-01 | 2026-10-01 | 115 | 10
```

`as_of = 2026-10-01` 回的是 2026 年 10 月的產品營收；這份資料最早在 11-10（次月 10 日）才公布。`product_revenue` 正規化表只有 `ym`、`report_month`（事件月），沒有 `as_of`／`available_date`。

`financial_analysis` 同樣只有 `year`：2025 年度的 ROE、負債比要到 2026-03-31（年報期限）才公開，表裡沒有任何欄位告訴查詢端這件事。

## 證據

- `verify_questions/pit_audit.py`：這兩張表登記為 `event_key`（沒有 as_of），公告時間只能由規則推（次月 10 日、隔年 3/31）。
- `db/poc/raw_product_revenue.sql`：`/product-revenue?as_of=' || custom.date_to_iso(report_month)`；`report_month` 是 `ym` 轉成的月初（`product_revenue_filer_list.sql` rule 12 註解）。API 的 `as_of` 在這裡實際上是「事件月」，不是「查詢時點」。
- 目前的題目沒有誤用：[Q008](../questions/Q008-product-revenue-concentration.md) 以營收月對月營收（事件對事件）、[Q003](../questions/Q003-quality-roe-debt.md)／Q052 以年度比年度。

## 根因

- **L3**：產品營收的事件母體（MOPS 申報清單）以申報月為 key，raw 直接把月初當成 API 的 as_of。
- **L5**：兩張正規化表都沒有把公告時點寫成欄位；PIT 規則只存在於文件。

## 同類掃描

`pit_audit.py` 的 PIT_REGISTRY 登記了全部 21 張承載決策值的表：`snapshot` 類（有 as_of＋公告時間）K1 全部 0 違規；`event_key` 類除了這兩張，只有 `ohlcv_daily`／`ohlcv_daily_current`（交易日收盤後即公開，以 trade_date 當公告時間即可，查詢端規則：收盤價訊號隔日成交）。

## 修復方案

- `db/poc/product_revenue.sql`、`financial_analysis.sql` 加 `available_date`（產品營收：次月 10 日；財務分析：隔年 3/31，金控同季報規則），寫成 `db/setting.sql` 的 immutable function（rule 1／3）；欄位新增屬規格變動，依 rule 18 新增 `_v2` 或與使用方確認就地加欄（正規化表重建會重打 API，建議用 §10.5 的 pin 流程，0 次 HTTP）。
- raw 的 URL 不必改（as_of＝事件月是 API 的定義），但 `db/poc/README.md` 兩段寫明「as_of 是事件鍵」。
- `pit_audit.py` 把兩張表改登記成 `known_src="column"`。
- 影響列數：`product_revenue` 673、`financial_analysis` 300；重打 API 0（pin）。
- 復發報警：`pit_audit.py` K1（改成 snapshot 後）與 `tests/pipeline/test_pit_registry.py`。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | 公告期限寫成 `db/setting.sql` 的 IMMUTABLE function：`custom.revenue_available_date(date)`（`custom.month_end(p) + 10`）、`custom.annual_report_available_date(int)`（`make_date(y+1, 3, 31)`）；正規化 view 只呼叫它們，沒有 `::DATE`／`CURRENT_DATE` |
| 2、9、11 | 正規化 view，不呼叫 `http_get_content`；上游不變 |
| 6、7 | 主鍵不變；`available_date` 由事件鍵（`report_month`、`year`）算出 |
| 16 | 沒有新的 JOIN／window／GROUP BY |
| 18 | 新增欄位屬規格變動；比照 I025（使用者同意就地加欄），以 §10.5 pin 流程重建，0 次 HTTP |
| 22 | 函式參數是欄位，不是巢狀 JSON 路徑；`tests/sql` 血緣測試通過 |

## 修復紀錄（2026-12-02，指令 5）

- `db/setting.sql`：新增上述兩個函式（與 `app/pit.py` 同規則）；live DB 以 psql 套用。
- `db/poc/product_revenue.sql`：`custom.revenue_available_date(report_month) AS available_date`；`db/poc/financial_analysis.sql`：`custom.annual_report_available_date(year) AS available_date`。
- raw 的 URL 不改：`/product-revenue?as_of=<report_month>` 的 as_of 在這支 API 是事件月，`db/poc/README.md` 兩段寫明，查詢一律以 `available_date` 篩選。
- `verify_questions/pit_audit.py`：兩張表的 `known` 改成 `available_date`（`known_src="column"`）。
- 測試：`pytest tests/sql tests/pipeline/test_pit_registry.py`：223 passed（含新欄位的血緣）。

## 重爬與驗證

1. `poc_rebuild_views` → drift 只有 `product_revenue`、`financial_analysis`（recreate_immv）。
2. §10.5 pin 流程：`pin_seed_responses(product_revenue_filer_list)` 182 個 URL → `pop_update_mat_views(['product_revenue'])` → unpin；`financial_analysis_year_list` 300 個 URL 同樣。重建期間 `http_log` **0 次**呼叫；drift 0。
3. `product_revenue` 673 列全部有 `available_date`，全部是營收月的次月 10 日；`financial_analysis` 300 列全部有，最大 2026-03-31（2025 年度）。
4. 斷言：[Q008](../questions/Q008-product-revenue-concentration.md) 新增 C6、[Q052](../questions/Q052-roe-trend-financial-analysis-uniqueness.md) 新增 C5（全表 `available_date` 符合規則）；兩題決策 SQL 加 `available_date ≤ T`。Q008 6／6、Q052 5／5、Q003、Q012、Q019、Q057 全過，決策不變。
5. `pit_audit.py`：兩張表 K2 0（公告晚於事件）。
6. 復發報警：Q008 C6、Q052 C5、`pit_audit.py` K2、`tests/pipeline/test_pit_registry.py`。
