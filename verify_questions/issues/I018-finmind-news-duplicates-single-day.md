---
id: I018
title: finmind_news 22% 是重複 link（上游同一份回應就重複），而且每月只收取樣日當天的新聞
severity: S3                 # 目前沒有問題用到新聞；有事件題時重複會讓新聞數多算（S1）
dimension: 唯一性（另含完整性：每月只有 1 天）
layer: L0（上游重複）＋ L3（seed 只取 1 天）
status: closed
pop_tables: [raw_finmind_news, finmind_news]
seeds: [finmind_news_monthly_list]
found_by: [2026-11-27 指令 1 維度剖析]
---

## 症狀（附可重現的 SQL）

```sql
SELECT stk_code, link, count(*) AS n, count(DISTINCT as_of) AS n_as_of, array_agg(DISTINCT left(title, 20)) AS titles
FROM pop.finmind_news GROUP BY stk_code, link HAVING count(*) > 1 ORDER BY n DESC
```

321 個 link 重複，多 431 列（全表 1,955 列的 22%）。

## 證據

- 重複在 raw 就存在：2330 的 69 列 raw 共 1,955 則，其中只有 1,526 個不同 link。正規化 SQL 只是攤平，沒有製造重複。
- 兩種重複：同一篇「不斷更新」文章收錄多個標題版本（例：ETtoday 2022-07-05 同一 link 6 個標題）；Yahoo股市與奇摩股市轉載同一 link，`source` 不同。
- 跨 as_of 的 1 個 link 是 CMoney「台積電(2330) 個股概覽」，每天都出現，不是新聞。
- `app/finmind_news_source.py` 只送 `start_date=<as_of>`，所以每個 as_of 只拿到當天的新聞：`finmind_news` 只有每月 5 日的新聞，不能拿來做「重大新聞後的股價反應」這類事件研究。
- 實體歸屬是對的：1,955 則標題全部含「台積／2330／TSMC」。

## 根因

L0：FinMind 的新聞資料以「標題版本＋來源」為單位，同一個 link 多列。L3：seed 每月一個取樣日、adapter 只查單日，覆蓋率是設計使然。

## 同類掃描

其他表的實體重複見 [I017](I017-sbl-window-overlap-duplicates.md) 的同類掃描與 LEDGER 剖析基線：`company_business_items` 也是上游清單重複（11 家、多 263 列），列為合法。

## 修復方案（待使用者決定）

- **去重**：A（L1）`app/finmind_news_source.py` 依 `link` 去重、保留最新標題，再用 §10.5 的 pin 流程以新 adapter 重建不可行（pin 會重用舊回應），要重爬 69 列 FinMind（分批，§8.3 每題 20）；或 B（L7）不改資料，事件題自己去重並寫進已知限制。
- 不能在正規化 SQL 用 `DISTINCT ON` 去重：db/poc/README.md rule 16 的附註要求 pg_ivm 的 view 避免 `DISTINCT`、window function、`GROUP BY`（見下方規則檢查）。

## db/poc 規則檢查

| 規則 | 檢查 | 結果 |
| --- | --- | --- |
| rule 16 附註（避免 `DISTINCT`、window、`GROUP BY`、CTE） | 原本想在 `finmind_news.sql` 用 `DISTINCT ON (stk_code, link)` | 不符合，改成方案 A（adapter 去重）或 B |
| rule 18 | 方案 A 不改 SQL；回應的欄位不變 | 不需要 `_v2` |
| 覆蓋（seed 改日頻） | rule 11（不過度密集發查）、rule 15（新聞屬事件資料，應有事件母體 endpoint） | 要做的話先新增事件母體 endpoint，不是單純把月格點改成日格點 |
- **覆蓋**：要做事件研究就得改成逐日取樣（seed 改日頻）。FinMind 免費層 300 req/hr、cron 已用約 240，逐日會多出每檔每年約 250 次呼叫，需要先決定要不要做。
- 去重之前，`snapshot.py` 剖析會持續報告這 431 列（剖析基線列為「缺陷 I018」）。

## 修復紀錄（2026-12-01，指令 5；使用者選「A＋逐日取樣」）

- **去重（A，L1）**：`app/finmind_news_source.py` 新增 `_dedupe_by_link`：同一個 link 只留時間最新的一列（最後的標題版本），沒有 link 的列照留；`get_news` 套用。跨取樣日的同一 link 不去重（CMoney「個股概覽」每天都有，是合法的）。
- **逐日取樣（L3）**：新增 `db/poc/finmind_news_daily_list.sql`（每 (stk_code, news_date) 一列，GREATEST(上市日, 2019-01-01) 到昨天；不含今天，避免當天的新聞收一半就凍結，I021 同型）、`raw_finmind_news_daily.sql`、`finmind_news_daily.sql`（欄位同 `finmind_news`）。月表不動（key、既有資料與 Q036／Q061 都建立在月取樣上，rule 14 另開日表）。`retry_failed.py` 加 `raw_finmind_news_daily`；`db/poc/README.md` 加段落。
- 測試：`tests/source/test_finmind_news_source.py` 加同 link 多標題版本＋Yahoo／奇摩轉載的 fixture；`pytest -q` 560 passed（含新 view 的建立與血緣）。

## db/poc 規則檢查

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | `CURRENT_DATE` 只在 `_list`；raw 只用 `custom.date_to_iso` |
| 2、9、11 | `_list` 不呼叫 `http_get_content`；raw 一個 (stk_code, news_date) 一個 payload |
| 6、7 | (stk_code, news_date) 唯一；正規化的 as_of 取自 seed（I004） |
| 13 | 邊界（2019-01-01、昨天）寫在 generate_series |
| 14、20 | 日粒度另開 `_list`，與月表分開；更新節奏不同 |
| 16 | 正規化只用 CROSS JOIN LATERAL；不能用 `DISTINCT ON` 去重，所以去重放在 adapter（原方案已說明） |
| 18 | 月表不改；日表三張是新增 |
| 22 | 沒有包在函式裡的巢狀 JSON 路徑 |

## 重爬與驗證

1. 重啟 API；`poc_rebuild_views`（69 個 view）→ 依序建立 `finmind_news_daily_list`（seed）、`raw_finmind_news_daily`、`finmind_news_daily`（IMMV），drift 0。2330 的逐日母體 2,891 天。
2. FinMind 額度：60 分鐘內 0 次。`crawl_delete_rows finmind_news_monthly_list {stk_code: 2330}`：95 列、pin 95、0 HTTP → 每批 5 列重爬（批次間隔 5 秒）。第一批 5 列全部 NULL，查 `http_log` 都是 404（2019 年初沒有新聞，與 11-25 相同），是合法的；停止條件誤把 NULL 當錯誤，修正後繼續。一批 15 秒連線逾時重試成功。結果 95／95：69 列有新聞、26 列 404（與修前一致）。
3. `finmind_news`（2330）1,955 → **1,526** 列（issue 預測的不同 link 數），同一取樣日同一 link 0 組（修前 321 組、多 431 列）。
4. 逐日：`finmind_news_daily_list` 2330、2026-11-01～11-30，每批 5：30／30 found、0 錯誤，1,325 則（月取樣同期只有 11-05 一天），同日重複 0、新聞日 = 取樣日。FinMind 本次共 125 次。
5. [Q036](../questions/Q036-tsmc-news-heat.md) 新增 C5（全表唯一性），5／5 PASS（[run](../runs/2026-12-01_Q036.md)）；[Q061](../questions/Q061-news-heat-availability.md)（draft）4／4 PASS。決策不受影響（原本就 `count(DISTINCT link)`）。
6. 復發報警：Q036 C5；§7.5 剖析的 `finmind_news (stk_code, link)` 實體鍵改成 (stk_code, as_of, link)。

## 提交與 CI

- `a2483b0`（PR #82），run 46669951213：7／8，`test-live-sql` 的 `raw_finmind_news_daily` 回應 NULL——**程式造成的**：新 view 的自然第一列是（第一家公司, 2019-01-01），那天沒有新聞（合法的 404 → NULL），live 測試要求回應非 NULL。月表 `raw_finmind_news` 早就有同樣的 WHERE override。
- 修正：`tests/live_sql/test_sql_select_one_row.py` 對 `raw_finmind_news_daily`、`finmind_news_daily` 指定 2330 的 2026-11-26（已爬過，49 則新聞；`as_of` 是 seed 日期的直通欄位，會推到 seed，只打 1 次 FinMind）。
- `ec579ad`：8／8 通過。
