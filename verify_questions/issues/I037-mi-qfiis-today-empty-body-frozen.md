---
id: I037
title: 取樣日是「今天」而且不是交易日時，TWSE MI_QFIIS 回空 body，adapter 當成封鎖頁回 502，上市股外資持股被凍結成 NULL
severity: S2                 # 缺值，不是錯值；每月 5 日當天爬到的上市股整列 NULL，不會自己重試
dimension: 可取得性
layer: L1（app/foreign_ownership_source.py 的 I010 表頭檢查）＋L0（TWSE 對今天的非交易日不給頁面）
status: closed               # 第 53 輪診斷；修復 agent 15:43 上線（f9e4b3b、b3adfad，fixes/I037.md）；第 84 輪驗證 agent 重跑 Q010 7／7 PASS 後關單
pop_tables: [raw_foreign_ownership, foreign_ownership]
seeds: [foreign_ownership_monthly_list]
found_by: [Q010（第 53 輪補爬）]
---

## 症狀（附可重現的 SQL）

第 53 輪（2026-12-05，週六）補爬 [Q010](../questions/Q010-financial-holding-valuation.md) 的 `foreign_ownership_monthly_list`，2882、2891、2886 共 180 列裡只有 as_of = 2026-12-05 的 3 列是 NULL：

```sql
SELECT stk_code, as_of FROM pop.raw_foreign_ownership WHERE foreign_ownership IS NULL
-- 2882 2026-12-05、2891 2026-12-05、2886 2026-12-05
```

`job_control.http_log`：3 個 URL 各 502 兩次（`/api/company/<id>/foreign-ownership?as_of=2026-12-05`）。

## 證據

- API 回應：`{"detail":"foreign-ownership upstream error: UpstreamFetchError: MI_QFIIS response has no header row: b'\r\n'"}`。
- 直接打上游 `https://www.twse.com.tw/fund/MI_QFIIS?response=csv&date=<日期>&selectType=ALLBUT0999`（2026-12-05 12:00 台北）：

  | date | 星期 | 回應 |
  | --- | --- | --- |
  | 20261204 | 五 | 有表頭與資料 |
  | 20261128 | 六 | 有表頭（「115年11月28日 外資及陸資投資持股統計」），0 列 |
  | 20261129 | 日 | 有表頭，0 列 |
  | 20261205 | 六（今天） | 只有 `\r\n` |

  過去的週末會有「表頭、0 列」的頁面，adapter 靠它判斷「非交易日、往前回溯」。今天的週末沒有頁面。
- 同一天其他 adapter 都正確回溯到 12-04：`/api/company/6488/foreign-ownership?as_of=2026-12-05`（TPEx qfii）、`/api/company-valuation?...&date=2026-12-05`（BWIBBU）、`/api/institutional-net-buy-sell?...&date=2026-12-05`（T86，上市與上櫃）、`/api/company/2330/sbl-history?as_of=2026-12-05`、`/api/market-valuation-summary?date=2026-12-05`。
- `/api/company/2882/foreign-ownership?as_of=2026-12-04` 正常回 200。

## 根因

- **L1**：`app/foreign_ownership_source.py` 175–177 行（I010 的防線）：沒有「證券代號」表頭就當成封鎖頁或錯誤頁，拋 `UpstreamFetchError`，不回溯。對過去的日期這是對的：交易日被封鎖時回溯會拿到前一天的資料，變成錯值。
- **L0**：TWSE 對「今天」的非交易日不產生頁面（空 body），和過去的非交易日不同。
- **L3**：`foreign_ownership_monthly_list` 的格點上限是 `CURRENT_DATE`（同 company_valuation、institutional、sbl_history），每月 5 日當天會產生 as_of = 今天的列。

影響：每月 5 日如果是週末或假日，當天爬到的上市股外資持股全部凍結成 NULL；修好前只能等日期過去再用 `retry_failed.py` 重爬（尚未確認 TWSE 在日期過去後會補出「表頭、0 列」的頁面，下一輪先驗證）。交易日的 5 日在盤後公布前是否也回空 body 還沒觀察到。

## 同類掃描

以「取樣日 = 今天、今天不是交易日」打每個月取樣 seed 的 endpoint（2026-12-05）：

| seed | endpoint | 結果 |
| --- | --- | --- |
| `foreign_ownership_monthly_list`（上市） | MI_QFIIS | **502** |
| `foreign_ownership_monthly_list`（上櫃） | TPEx qfii | 200，data_date 12-04 |
| `company_valuation_monthly_list` | BWIBBU／peQryDate | 200，data_date 12-04 |
| `institutional_monthly_list` | T86／TPEx | 200，trade_date 12-04 |
| `sbl_history_monthly_list` | t13sa870 | 200，data_date 12-04 |
| `market_valuation_date_list` | BWIBBU＋MI_QFIIS | 200，data_date 12-04（大盤估值的股數走另一條呼叫，見 I033） |

只有 MI_QFIIS 個股路徑會 502。

另一種「今天」的問題（第 54 輪 Q061 補爬前發現，沒有實際凍結）：`finmind_news_monthly_list` 的格點上限也是 `CURRENT_DATE`，FinMind 只收取樣日當天的新聞，當天還沒結束就爬，會把半天的新聞數凍結進 pop（不是 NULL，是偏低的值，S1 風險）。日 K（I021）、法人、估值在交易日盤中爬也是同一類：取樣日當天盤後才定案。本輪 Q061 以 `crawl_card.py` 的 `until: yesterday` 避開；長期解法是方案 B。

## 修復方案

- **方案 A（建議，L1）**：空 body（去掉空白後長度 0）而且 `report_date >= 今天（台北）` 時，當成「還沒有資料」往前回溯；過去日期的空 body 仍然拋錯（保留 I010 防線）。改 `app/foreign_ownership_source.py` 一處，新增測試：今天的空 body 回溯、過去日期的空 body 仍拋錯。影響既有列：目前 3 列（2882、2891、2886 2026-12-05），修好後 `retry_failed.py raw_foreign_ownership` 重爬，重打 API 3 次（MI_QFIIS 12-04 一次）。不動 SQL，不需要 `_v2`。
- **方案 B（L3）**：月取樣 seed 的格點上限改成 `CURRENT_DATE - 1`（台北時間）。不只 MI_QFIIS，所有「當天取樣」都會延到隔天，順便避開盤後才公布的資料在盤中被凍結（I021 的同類），以及當天新聞數只有半天（finmind_news_monthly_list）。要改 6 個 `_list.sql`，會影響每個 seed 的最新一列，需要對照 db/poc/README.md rule 13、18。
- 不建議：把空 body 一律當成非交易日（過去交易日被封鎖時會拿到前一天的資料，S1）。

## db/poc 規則檢查

方案 A 不動 SQL。選方案 B 時再填。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I037.md`](../fixes/I037.md)），commit `f9e4b3b`（程式＋測試）、`b3adfad`（上線紀錄），CI 都全部通過：

- `app/foreign_ownership_source.py` `_fetch_day`：200 而且 body 是空的，**同時** `report_date >= 台北今天` → 回 `{}`（這天還沒有資料），往前回溯，不寫快取；過去日期的空 body、今天的 HTML 封鎖頁照舊拋錯（I010 防線不變）。
- 新增 3 個測試（`tests/source/test_foreign_ownership_source.py`，拿掉修改 3 個 FAIL）；`pytest -q` 651 passed。

## 重爬與驗證

- 修復 agent（持有 fix 鎖 15:42–15:43）：重啟 API；`retry_failed.py raw_foreign_ownership --apply` re-inserted 3、still failed 0（MI_QFIIS 2 次）→ `raw_foreign_ownership` NULL 3 → 0；2882、2886、2891 的 data_date 2026-12-04。
- 驗證 agent（第 84 輪修復同步）：重跑 Q010 **7／7 PASS**（[run](../runs/2026-12-05_Q010_r84.md)）。Q010 原本的 C1–C5 不讀外資持股，所以新增兩條全表防線：C6（`raw_foreign_ownership` 沒有 NULL）、C7（資料日不晚於 as_of、落後 ≤ 12 天），都 0 違規。
- 同類但未修（方案 B）：月取樣 seed 的格點上限仍是 `CURRENT_DATE`，取樣日當天盤中爬的法人、估值、新聞數可能凍結成半天的值。目前沒有實際凍結的證據；補爬時用 `crawl_card.py` 的 `until: yesterday` 避開。出現凍結時另開 issue。
