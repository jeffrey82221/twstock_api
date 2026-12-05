---
id: I043
title: 當月日 K（MI_INDEX 日檔路徑）在除權息日的漲跌是 0.00，不是 NULL：勤益控 12-03、大眾控 12-04、智邦 12-04 收盤離參考價 −8% 仍記成平盤；月份結束後同一天在歷史表（STOCK_DAY）是 NULL，兩條路徑不一致
severity: S2                 # 除權息日的漲跌被記成平盤，用漲跌欄算報酬或找「除權息日」的決策都會錯；每個月都有數十檔（含 ETF）
dimension: 有效性
layer: L1（adapter：`app/ohlcv_source.py` MI_INDEX 解析把漲跌方向 `X` 當成正號）
status: closed               # 第 99 輪發現並診斷；修復 agent 方案 A（fd0c9ff）；第 104 輪修復同步 Q099 4／4 後關閉
pop_tables: [ohlcv_daily_current]
seeds: [ohlcv_current_day_list]
found_by: [Q099（第 99 輪出題，直接呼叫 /api/ohlcv 確認）]
---

## 症狀（附可重現的 SQL）

```sql
-- TWT49U 2026-11-30～12-04 的除權息事件 × 當月表：漲跌應該是 NULL（同歷史表）
WITH ex(stk_code, ex_date) AS (VALUES
  ('2543', DATE '2026-11-30'), ('00939', DATE '2026-12-01'), ('00984D', DATE '2026-12-01'), ('00406A', DATE '2026-12-02'),
  ('00946', DATE '2026-12-03'), ('00953B', DATE '2026-12-03'), ('00985B', DATE '2026-12-03'), ('020038', DATE '2026-12-03'),
  ('1437', DATE '2026-12-03'), ('2345', DATE '2026-12-04'), ('3701', DATE '2026-12-04'), ('7780', DATE '2026-12-04'))
SELECT c.stk_code, c.trade_date, c.close, c.change
FROM ex JOIN pop.ohlcv_daily_current c ON c.stk_code = ex.stk_code AND c.trade_date = ex.ex_date
WHERE c.change IS NOT NULL
```

2026-12-05 出題時這幾檔還沒爬進當月表；直接呼叫 API（同一條路徑）：

| 呼叫 | 收盤 | change | TWT49U 參考價 | 實際相對參考價 |
| --- | ---: | ---: | ---: | ---: |
| `/api/ohlcv?stk_code=1437&from=2026-12-03&to=2026-12-03` | 29.55 | **0.0** | 29.42 | +0.13 |
| `/api/ohlcv?stk_code=3701&from=2026-12-04&to=2026-12-04` | 61.00 | **0.0** | 66.60 | −5.60（−8.4%） |
| `/api/ohlcv?stk_code=2345&from=2026-12-04&to=2026-12-04` | 1565.00 | **0.0** | 1711.19 | −146.19（−8.5%） |

## 證據

- TWSE MI_INDEX（`type=ALLBUT0999` CSV）除權息日那一列：漲跌(+/-) 欄是 `X`、漲跌價差欄是 `0.00`（例：2026-11-06 00400A `"X","0.00"`）。
- TWSE STOCK_DAY 同一天的漲跌價差是 `X0.00`（1437 115/12/03、3701 115/12/04、2345 115/12/04），adapter 的 `_parse_num` 轉不出數字 → NULL；歷史表 `ohlcv_daily` 全表 31 個 NULL 漲跌都是 `X0.00`（第 98 輪抽 2884、7710、6806 確認）。README §7.1 與 LEDGER 欄位剖析寫的契約是「除權息日 TWSE 標 X，解析成 NULL」。
- MI_INDEX 解析（`app/ohlcv_source.py` 約 340 行）：`change = _parse_num(diff_txt)`，只有 `sign == "-"` 時取負；`sign == "X"` 時保留 `0.00` → 0.0。

## 根因

L1：MI_INDEX 把方向與價差拆成兩欄，adapter 沒有處理 `X`（除權息）這個方向值。STOCK_DAY 把兩者寫在同一格（`X0.00`），剛好被 `_parse_num` 擋成 NULL，所以歷史表沒事。

影響：
- 當月表在除權息日的漲跌是 0（平盤）：用漲跌找「除權息日」或算當日報酬的決策會錯（大眾控、智邦除權息日實際相對參考價 −8%，被當成平盤）。
- 月份結束後同一天會同時在兩張表：歷史表 NULL、當月表 0.0，UNION 不會去重（同一天兩列）；Q096 C2（重疊日完全相同）在月底那天剛好是除權息日時會 FAIL。
- Q097 C2（當月表漲跌 = 收盤 − 前一日收盤）在除權息日會因為 0 ≠ 收盤 − 前收而 FAIL（目前三檔窗口內沒有除權息日）。

## 同類掃描

| 路徑 | 除權息日的漲跌 | 狀態 |
| --- | --- | --- |
| 上市歷史（STOCK_DAY） | `X0.00` → NULL | 符合契約 |
| 上市當月（MI_INDEX） | `X` + `0.00` → 0.0 | **本 issue** |
| 上櫃歷史（tradingStock） | 漲跌欄是文字 `除息`／`除權` → NULL（3680 115/11/12，第 101 輪查） | 符合契約 |
| 上櫃當月（dailyQuotes） | 漲跌欄是文字 `除息 ` → NULL（4749 2026-12-04；`/api/ohlcv` 回 change null，第 101 輪查） | 符合契約（[Q100](../questions/Q100-otc-current-month-ex-day-change.md) 守住） |

## 修復方案

- **方案 A（建議）**：MI_INDEX 解析遇到 `sign` 是 `X`（或任何非 `+`／`-`／空白的值）時 `change = None`，和 STOCK_DAY 一致；已入庫的當月列刪掉重爬（`raw_ohlcv_current_day` 是 IMMV 凍結，要刪 raw 列）。TPEx 兩條路徑已確認是文字標記、解析成 NULL，不用改。
- **方案 B**：改契約，兩條路徑都算「相對參考價的漲跌」（收盤 − 除權息參考價，參考價取 TWT49U／TPEx 除權息表）。要多打一個上游、歷史表 31 列要重爬，改動大；目前沒有決策需要。

## db/poc 規則檢查

方案 A 只改 adapter，不動 SQL；重爬當月 raw（rule 18：raw 凍結，刪列後由 seed 重新產生）。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I043.md`](../fixes/I043.md)），commit `fd0c9ff`（程式＋測試）、`59107e9`（上線紀錄），CI 都通過（`fd0c9ff` 第一次 `raw_foreign_ownership` 上游逾時，rerun 後通過）：

- `app/ohlcv_source.py` `_parse_twse_mi_index_csv`：方向欄只接受 `+`、`-`、空白；其他值（`X`＝除權息或其他不比價）→ `change = None`，和 STOCK_DAY `X0.00` 一致；平盤（空白）照舊 0.0。
- 新增 `tests/source/test_ohlcv_ex_dividend_change.py` 4 個（拿掉修改 2 個 FAIL）；TPEx 兩條路徑 `除息` → None 加契約測試鎖住。
- 上游實測：12-04 MI_INDEX 方向 `X` 共 8 列，不只除權息（2024 志聯、2891C、0200xx 也是不比價）。

## 重爬與驗證

- 修復 agent（fix 鎖 19:57–19:58）：重啟 API；MI_INDEX 磁碟快取存的是**解析後**的 dict，修正前的 0.0 也在裡面 → 刪 11-30～12-04 五個日檔、各重抓一次（TWSE 5 次）；新舊快取只有 `change` 不同，45 個股票日全是方向 `X` 的列。`pop.ohlcv_daily_current` 已入庫的列沒有落在這 45 個股票日，0 列刪除。補爬 Q099 的 15 列（快取命中，上游 0 次）。
- 驗證 agent（第 104 輪修復同步）：Q099 **4／4 PASS**（[run](../runs/2026-12-05_Q099_r104.md)）：C1 三個除權息日漲跌都是 NULL（原本 API 回 0.0）、C2 12／12 = STOCK_DAY、C3 除權息前收盤 = TWT49U、C4 完整。
- 復發防線：Q099 C1（全表，TWT49U 一週 12 個除權息事件）；上櫃由 Q100 C1 守住。
- 契約文字：「方向 `X`（不比價，含除權息、減資恢復交易等）→ NULL」；README §10.2 補「全市場日檔快取存解析後結果，改解析要刪快取」。
