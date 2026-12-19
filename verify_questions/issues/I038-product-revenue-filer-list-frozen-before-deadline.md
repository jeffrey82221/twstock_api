---
id: I038
title: 產品營收申報清單的取樣上限是當月，期限（次月 10 日）前抓到的清單只有部分公司，被 IMMV 凍結後，晚申報的公司永遠不會進母體
severity: S2                 # 缺值，不是錯值；晚申報公司的產品營收整列缺，不會自己補
dimension: 完整性
layer: L3（db/poc/product_revenue_filer_scope_list.sql 的上限）＋L0（MOPS 清單在期限前會變長）
status: closed               # 第 57 輪診斷；修復 agent 上線（227dceb、8252be3，fixes/I038.md）；第 85 輪驗證 agent 重跑 Q067 6／6 PASS 後關單
pop_tables: [raw_product_revenue_filers, product_revenue_filer_list, raw_product_revenue, product_revenue]
seeds: [product_revenue_filer_scope_list]
found_by: [Q067（出題，第 57 輪）]
---

## 症狀（附可重現的 SQL）

資料庫清空後還沒實際凍結（`raw_product_revenue_filers` 0 列）。出題時直接打 API（2026-12-05 12:40 台北，週六）：

| ym | market | `co_ids` 家數 | 期限 |
| --- | --- | ---: | --- |
| 11510 | sii | 143 | 2026-11-10（已過） |
| 11511 | sii | **13** | 2026-12-10（未到） |
| 11512 | sii | **0**（`found: true`） | 2027-01-10（未到） |

`product_revenue_filer_scope_list` 會產生 11511、11512 兩列（上限是 `CURRENT_DATE` 所在的月）。今天只要有人爬整個 scope（例如母體回補、`crawl_insert_filtered('product_revenue_filer_scope_list', {})`），這兩包清單就會以 13 家、0 家被 `raw_product_revenue_filers` 凍結（IMMV 每列只打一次 API，README §8）。

可重現（修好前，爬過以後）：
```sql
SELECT r.ym, r.market, jsonb_array_length(r.filers->'co_ids') AS n,
       (f.first_at AT TIME ZONE 'Asia/Taipei')::date AS first_fetch,
       custom.revenue_available_date(make_date(left(r.ym, 3)::int + 1911, right(r.ym, 2)::int, 1)) AS deadline
FROM pop.raw_product_revenue_filers r
JOIN job_control.fetch_record f ON f.url LIKE '%/api/product-revenue/filers?ym=' || r.ym || '&market=' || r.market
WHERE (f.first_at AT TIME ZONE 'Asia/Taipei')::date
      <= custom.revenue_available_date(make_date(left(r.ym, 3)::int + 1911, right(r.ym, 2)::int, 1))
```
（即 [Q067](../questions/Q067-product-mix-shift-filer-freeze.md) C1。）

## 證據

- `GET /api/product-revenue/filers?ym=11511&market=sii` → 13 家：1452 1477 1535 1721 2303 2417 2486 3004 3006 3669 4746 4994 5471。同一天 11510 是 143 家，2412、3711 都在 11510、不在 11511（還沒申報）。
- `GET /api/product-revenue/filers?ym=11512&market=sii` → `{"found": true, "co_ids": []}`：沒有任何訊號區分「還沒到期」和「真的沒人申報」。
- `db/poc/product_revenue_filer_scope_list.sql`：`generate_series(..., make_date(EXTRACT(YEAR FROM CURRENT_DATE), EXTRACT(MONTH FROM CURRENT_DATE), 1), '1 month')`，上限是當月。

## 根因

- **L3**：scope 的上限是當月。事件母體（rule 15）的前提是「清單決定誰有申報」，但清單在期限前不是最終版本；凍結的是「抓的那一刻」的版本，不是「那個月」的版本。
- **L0**：MOPS `ajax_t05st08_all` 依申報進度即時回傳，期限前會隨時間變長；未來月份回空清單而不是錯誤。
- 和 [I037](I037-mi-qfiis-today-empty-body-frozen.md) 同類（取樣「當下還沒定案」的日子），差別是這裡不是 NULL，而是**少列**：`product_revenue_filer_list` 沒有晚申報的公司，`product_revenue` 不會有它們的列，查詢端看不出缺。

影響：每次在某月期限前爬到該月清單，期限前沒申報的公司（10 月清單 143 家中約 130 家）那個月的產品營收永遠缺；`retry_failed.py` 看不到（raw 是 found）。

## 同類掃描

| seed | 上限 | 會不會凍結未定案的版本 |
| --- | --- | --- |
| `product_revenue_filer_scope_list` | 當月 | **會**（本 issue） |
| `financial_month_twse_list`／`financial_month_list` | as_of = 每月 10 日 ≤ 今天 | 不會：取樣日就是期限 |
| `mops_quarterly_financials_quarter_list` | 季報期限 ≤ 今天 | 不會 |
| `dividend_event_list` | 事件來自 TWSE 除權息清單 | 待查（下一題涵蓋股利及時性時一起看） |
| 月取樣 seed（外資、估值、法人、借券、新聞） | `CURRENT_DATE` | I037 已列 |

## 修復方案

- **方案 A（建議，L3）**：scope 上限改成「期限已過的最近一個月」：`date_trunc('month', (now() AT TIME ZONE 'Asia/Taipei')::date - 10) - INTERVAL '1 month'`（12-05 → 10 月；12-11 → 11 月）。和 `custom.revenue_available_date` 一致，可直接寫成 `WHERE custom.revenue_available_date(month_date) < 台北今天`。改一個 `_list.sql`，scope 少兩列，下游 IMMV 跟著少；已凍結的列（目前 0）在月份到期後重新出現時會重抓。需要對照 db/poc/README.md rule 13（不做 WHERE 過濾）：這裡過濾的是「還沒定案的時間」，同 `ohlcv_current_day_list` 的 `CURRENT_DATE - 1`（I021）。
- **方案 B（L1）**：API 對期限未過的 `ym` 回 `found: false`＋`error: "not yet due"`，讓 `retry_failed.py` 之後重抓。缺點：要靠人記得重抓，`http_cache` 也會快取。
- 不建議：定期整包重抓清單（IMMV 不會自己重算，要 `refresh_immv` 全表，MOPS 呼叫數 × 2 市場 × 60 個月）。

## db/poc 規則檢查

方案 A：rule 13（不做 WHERE 過濾）的例外理由同 I021；rule 8（seed 不讀其他 poc 表）不受影響。修時再填完整對照。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I038.md`](../fixes/I038.md)），commit `227dceb`（SQL＋db/poc/README＋測試）、`8252be3`（上線紀錄），CI 都全部通過（含 test-sql、test-live-sql）：

- `db/poc/product_revenue_filer_scope_list.sql`（L3）：`generate_series` 終點從當月改成 `date_trunc('month', CURRENT_DATE - 10) - 1 個月`＝申報期限（月底＋10 天）已過的最近一個月；DB 是 UTC，方向保守。
- 新增 `tests/sql/test_sql_view_creation.py::test_product_revenue_filer_scope_stops_at_last_month_past_deadline`（拿掉修改 FAIL）。

## 重爬與驗證

- 修復 agent：`pop_update_mat_views` 替換 hidden view，無 drift；`hidden.product_revenue_filer_scope_list` 上限 11512 → 11510（122 → 118 列）。pop 沒有凍結到未定案的清單（`ym > '11510'` 0 列），不需要刪列重爬，0 次 API。
- 驗證 agent（第 85 輪修復同步）：重跑 Q067 **6／6 PASS**（[run](../runs/2026-12-05_Q067_r85.md)）。C1（申報清單第一次抓取晚於期限，全表）本來就是防線；新增 C6（hidden view 與 pop 的掃描範圍不含期限未過的月份），把「今天」換成 2026-11-01 時會抓到 11510，確認斷言抓得到。
- 這次沒有「修前 FAIL → 修後 PASS」：修前 pop 沒有凍結到部分清單，修復證據是上限 11512 → 11510 與 C6。

