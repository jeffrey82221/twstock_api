---
id: I025
title: company_valuation 丟掉 BWIBBU 的「財報年/季」與「股利年度」，無法判斷 PER／PBR 用的是哪一季財報
severity: S3                 # 值本身沒錯，但缺了解讀所需的欄位：PBR 換季時的跳動與 I020 的 EPS 基準都無法驗證
dimension: 完整性
layer: L1
status: closed
pop_tables: [raw_company_valuation, company_valuation]
seeds: [company_valuation_monthly_list]
found_by: [Q016（指令 2 出題）]
---

## 症狀（附可重現的 SQL）

出 [Q016](../questions/Q016-valuation-pbr-percentile.md) 時想寫合理性斷言「同一份財報基準下，隱含每股淨值（收盤價 ÷ PBR）不變，只差 PBR 的捨入」。用公告期限（3/31、5/15、8/14、8/31、11/14）判斷換季，全表 1,065 組同基準的相鄰月份中有 49 組違規：

```sql
WITH v AS (
  SELECT stk_code, as_of, data_date, close_price, pbr,
         lag(close_price) OVER w AS pc, lag(pbr) OVER w AS ppbr, lag(data_date) OVER w AS pd
  FROM pop.company_valuation WHERE pbr > 0 AND close_price > 0 WINDOW w AS (PARTITION BY stk_code ORDER BY as_of)
)
SELECT stk_code, pd, data_date, pc, ppbr, close_price, pbr, round(((close_price / pbr) / (pc / ppbr) - 1)::numeric, 4) AS chg
FROM v WHERE pc IS NOT NULL AND data_date - pd <= 40
ORDER BY abs((close_price / pbr) / (pc / ppbr) - 1) DESC LIMIT 20
```

例：1232 2017-07-05 → 08-04 每股淨值變動 −15%，期限 8/14 還沒到——公司提早公告，TWSE 在公告當天就換了基準。實際換季日只有 BWIBBU 的「財報年/季」欄知道。

## 證據

- TWSE BWIBBU_d 原始回應（`www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date=20260805&selectType=ALL`、`date=20260904`，2026-11-27 19:00）欄位：`[證券代號, 證券名稱, 收盤價, 殖利率(%), 股利年度, 本益比, 股價淨值比, 財報年/季]`；2882 8/5 是 `115/1`、9/4 是 `115/2`（PBR 2.01 → 1.66，隱含每股淨值 50.0 → 69.3）。
- `pop.raw_company_valuation` 2882 as_of 2026-09-05 的 `constituent`：有 `close_price`、`per`、`pbr`、`dividend_yield_pct`、`eps_ttm`、`bvps`、`dps` 等，**沒有** `financial_report_period`、`dividend_year`。
- [`app/valuation_source.py`](../../app/valuation_source.py)：BWIBBU 解析時有讀這兩欄（294、297、326 行；舊版面 262 行設成 `None`），但組 constituent 時（400–418 行）沒有放進回應。

## 根因

L1：adapter 解析了「財報年/季」與「股利年度」，但 `company_valuation` 的回應（constituent）沒有輸出，正規化表也就沒有這兩欄。

影響：
- PER／PBR 換季時的跳動無法和錯值區分（上表 49 組都可能是提早公告，也可能有解析錯）。
- [I020](I020-2882-twse-per-eps-vs-mops.md)（2882 TWSE 隱含 EPS 比 MOPS 近四季低 6–7%）的假說「TWSE 用的 EPS 基準不同」需要這一欄才能確認。
- `dividend_yield_pct` 用的是哪一年度的股利也無法對照 [Q014](../questions/Q014-cash-dividend-accuracy.md) 的除息資料。

## 同類掃描

失效模式：「adapter 有解析但沒輸出的上游欄位」。

| 範圍 | 結果 |
| --- | --- |
| `market_valuation_summary` | 由個股加總，不需要財報季；不適用 |
| 其他 adapter | 沒有系統性掃描；指令 5 修復時用 `grep -n '"[a-z_]*": None' app/*source*.py` 對照各 response 欄位再看一次 |

## 修復方案

- **改哪些檔**：`app/valuation_source.py` constituent 加 `financial_report_period`、`dividend_year`；`db/poc/company_valuation.sql` 加兩欄（欄位規格變動 → 依 rule 18 新增 `company_valuation_v2.sql`，或確認可就地加欄）。
- **測試**：`tests/source/test_valuation_source.py` 斷言 constituent 有這兩欄；`pytest tests/sql/ -q`。
- **影響的既有列**：`company_valuation` 全部 1,684 列（raw 存的回應沒有這兩欄，要重爬才有）。IMMV 重建等於對每個 seed 列重打 BWIBBU（同一天全市場一份，磁碟快取命中率高），先 `pop_update_mat_views(dry_run=true)` 看 `seed_upstreams`。
- **重打 API 次數**：最多 1,684 次 API 請求；BWIBBU 以日期為單位快取，實際打 TWSE 的次數推估約等於不同交易日數（沒有實測）。
- **db/poc 規則檢查**：動 SQL，指令 5 依 §10.1 填寫（rule 18 為重點）。
- **復發報警**：[Q016](../questions/Q016-valuation-pbr-percentile.md) 補上「同一財報季內隱含每股淨值不變」的合理性斷言。

## db/poc 規則檢查

## 修復紀錄（2026-12-01，指令 5）

- 使用者決定**就地加欄**（不走 `company_valuation_v2`；rule 18 的「與使用方確認舊張可棄」）。
- `app/valuation_source.py` `build_constituent_row`：constituent 加 `financial_report_period`、`dividend_year`（TPEx peQryDate 沒有財報年/季，為 None）；`app/schemas.py` `MarketValuationConstituent` 加兩個欄位說明。
- `db/poc/company_valuation.sql`：加 `financial_report_period`、`dividend_year` 兩欄。
- 測試：`tests/source/test_valuation_source.py` 加 BWIBBU 8 欄 payload → constituent 有 `115/2`、`114`。67 passed；`pytest tests/sql/ -q` 202 passed。
- 同類掃描（方案要求的 `grep '"[a-z_]*": None' app/*source*.py`）：其餘 `None` 都是上游真的沒有的欄位（舊版面、TPEx），沒有「解析了卻沒輸出」的其他欄位。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | 只加 `->>` 取值，沒有 mutable 操作 |
| 2、9、11 | 正規化 view，不呼叫 `http_get_content`；上游仍是 `raw_company_valuation` |
| 6、7 | 主鍵 (stk_code, as_of) 不變，as_of 仍取 raw 的 seed 日期（I004） |
| 16 | 沒有 JOIN、window、DISTINCT、GROUP BY |
| 18 | 新增欄位屬規格變動；使用者 2026-12-01 選就地改寫（不並行 `_v2`），代價是 IMMV DROP 重建 |
| 22 | `company_valuation->'constituent'->>'x'` 沒有包在函式裡，LineageX 可追蹤（`tests/sql` 血緣測試通過） |

## 重爬與驗證

1. 重啟 API：`/api/company-valuation?stock_id=2882&date=2026-09-05` → `financial_report_period: 115/2`、`dividend_year: 114`；6488（上櫃）→ `null`、`114`。
2. **預熱磁碟快取**（避免 TWSE 封 IP）：`raw_company_valuation` 115 個不同日期 × 上市／上櫃 = 230 次 `_fetch_latest_trading_day`，每次間隔 3 秒；TWSE 29 個日期第一次逾時（約 32 秒），間隔 6 秒重試一輪全部成功。
3. 第一次試 `pgivm.refresh_immv('pop.raw_company_valuation')`：38 秒後 `Connection timed out after 15006 milliseconds`（DB → API 的連線偶發逾時），整筆 rollback，資料沒動。單一交易 1,798 次呼叫太脆弱，改用 §10.2 分批：
4. `company_valuation_monthly_list` 依 83 檔逐檔 `crawl_delete_rows`（pin、0 HTTP）→ `crawl_insert_filtered` 每批 12 列（§8.3）。2 批 15 秒連線逾時，重試成功。結果：1,798／1,798 列 `found=true`、0 NULL、全部帶新欄位。
5. 正規化表用 §10.5 的 pin 流程重建：`pin_seed_responses`（1,798 個 URL）→ `pop_update_mat_views(['company_valuation'])`（`recreate_immv`）→ `unpin_responses`。重建期間 `http_log` 的 company-valuation 呼叫 **0 次**，raw 與正規化用的是同一份回應（I011）。`pop_check_definitions` drift 0。
6. `company_valuation`：1,798 列，`financial_report_period` 有值 1,551（NULL 的 247 列全是上櫃），`dividend_year` 1,798。
7. 斷言：[Q016](../questions/Q016-valuation-pbr-percentile.md) 新增 C6（全表、同財報基準隱含每股淨值只差捨入），995 組 0 違規（修前用公告期限推換季日會誤判 49 組），6／6 PASS（[run](../runs/2026-12-01_Q016.md)）；Q001 6／6 PASS。[I020](I020-2882-twse-per-eps-vs-mops.md) 的假說現在可以用這一欄驗證。
8. 復發報警：Q016 C6（欄位又不見時 C6 會變成 0 組可比對，run 紀錄要看可比對數）。

## 提交與 CI

- `13b15a3`（PR #82），run 46663630723：第一次 7／8，`test-live-sql` 的 `listed_company_list`（I028 的新根節點，排在最前面、要冷抓 TWSE＋TPEx OpenAPI）45 秒逾時；`rerun --failed` 後 8／8 通過。
