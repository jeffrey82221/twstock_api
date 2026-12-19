---
id: I039
title: Yahoo 季財報對台股不再提供「Basic EPS」列，yfinance 路徑的最新一季 EPS 與 EPS TTM 全部變成 NULL
severity: S2                 # 缺值，不是錯值；系統性（所有台股），新爬的列全部凍結成 NULL
dimension: 完整性
layer: L0（Yahoo quarterly_financials 拿掉 EPS 列）＋L1（app/yfinance_source.py 只認「Basic EPS」）
status: closed               # 第 59 輪診斷；使用者決定方案 A；修復 agent 上線（942714e、e6d1796，fixes/I039.md）；第 86 輪驗證 agent 重跑 Q069（C1 FAIL → PASS）後關單，EPS 準確度落差保留為已知限制（Q069 C7）
pop_tables: [raw_quarterly_financials_yfinance, financial_quarterly_yfinance, raw_yearly_financials_yfinance, financial_yearly_yfinance]
seeds: [financial_quarter_yfinance_list, financial_year_yfinance_list]
found_by: [Q069（出題，第 59 輪；第 62 輪執行 C1 FAIL 5／5）]
---

## 症狀（附可重現的 SQL）

資料庫清空後兩張表都還是 0 列。出題時直接打 API（2026-12-05 13:00 台北）：

| stk_code | as_of | found | reason | `eps.latest_quarter_value` | `net_income.ttm` |
| --- | --- | --- | --- | --- | --- |
| 2330 | 2026-11-14 | false | `eps_not_reported_on_yahoo` | **null** | 2,527,571,475,000 |
| 2330 | 2026-08-31 | false | `eps_not_reported_on_yahoo` | **null** | 2,216,808,460,000 |
| 2454 | 2026-11-14 | false | `eps_not_reported_on_yahoo` | **null** | 99,296,113,000 |
| 6488 | 2026-11-14 | false | `eps_not_reported_on_yahoo` | **null** | 9,381,071,000 |

I016 修好時（2026-12-01）同一張表重爬 1,540 列：「最新一季 EPS 1,536 列有值」，2330 的 EPS TTM 也有值（86.27、98.26）。三天後連最新一季 EPS 都沒有。

爬過以後可重現：
```sql
SELECT count(*) AS n, count(latest_quarter_eps) AS has_eps, count(net_income_ttm) AS has_ni
FROM pop.financial_quarterly_yfinance
```
（即 [Q069](../questions/Q069-yfinance-quarterly-net-income.md) C1。第 62 輪執行：淨利 TTM 有值的 5 列全部沒有 EPS，`reason = eps_not_reported_on_yahoo`，[run](../runs/2026-12-05_Q069.md)。）

## 證據

- 直接用 yfinance 1.6.0（`.venv`）：`yf.Ticker('2330.TW').quarterly_financials` 與 `quarterly_income_stmt` 的列名裡**沒有任何含「EPS」的列**（有 Net Income、Operating Income、Total Revenue、Diluted NI Availto Com Stockholders 等 40 多列）；2454.TW 相同。年表 `income_stmt` 也沒有。
- 同一個 Ticker 的 `earnings_history` 仍有 `epsActual`（最近 4 季）：2330 2026-03-31 22.08、06-30 27.25、09-30 29.43。
- `app/yfinance_source.py` `_TYPE_MAP = {"EPS": "Basic EPS", ...}`：只認「Basic EPS」；`app/service.py` `query_financials_yfinance` 沒有 EPS 列時回 `eps_not_reported_on_yahoo`（I016 為「缺 Q4 單季 EPS」新增的原因），現在變成所有台股、所有季度都套這個原因。
- `requirements.txt` 的 yfinance 一直是 1.6.0，`app/yfinance_source.py` 最後一次修改是 I014（`fd4e859`），都不是本地改動 → 上游 Yahoo 的改變。

## 根因

- **L0**：Yahoo 的財報 API 對台股拿掉「Basic EPS」「Diluted EPS」列（2026-12-01 ～ 12-05 之間）。
- **L1**：adapter 只有一個 EPS 來源，沒有備援；缺 EPS 時也沒有區分「這一季沒有」與「整個欄位消失」。

影響：今後新爬的 `financial_quarterly_yfinance`、`financial_yearly_yfinance` 的 `eps_ttm`、`latest_quarter_eps`、`latest_quarter_date` 全部 NULL（`latest_quarter_date` 是 EPS 的季別；欄位名看起來像「最新一季」，容易被當成淨利的季別誤用：第 74 輪 Q081 C2、C4 出題時就讀錯，C4 因 `IS NOT NULL` 濾掉 NULL 而 0 列 = PASS，改讀 raw `net_income` 的季別）；淨利、營收、營業利益率不受影響。用 yfinance EPS 的既有問題（例如對 MOPS 的一致性斷言）重跑時會 FAIL 或 INCONCLUSIVE。FinMind 與 MOPS 的 EPS 路徑不受影響。

## 同類掃描

| adapter | 欄位 | 2026-12-05 |
| --- | --- | --- |
| `yfinance_source.py` 季財報 | Basic EPS | **消失** |
| 同上 | Net Income、Operating Income、Total Revenue | 正常 |
| `yfinance` 股利（`Ticker.dividends`） | 現金股利 | 正常（2330 最新 2026-09-16 7.000001） |

## 修復方案

- **方案 A（建議，L1）**：EPS 改成兩層來源：先找「Basic EPS」，沒有時用 `Ticker.earnings_history` 的 `epsActual`（以季末日對齊）。`earnings_history` 只有最近 4 季，剛好夠 TTM；Q4 單季 EPS 是否提供要再驗。改 `app/yfinance_source.py` 一處＋測試（mock 沒有 Basic EPS 列、有 earnings_history）。影響既有列：目前 0 列，不需重爬。
- **方案 B（L1）**：`latest_quarter_date` 改用淨利的季別，EPS 欄位明確標成 deprecated（API 文件與 schema），並在 `reason` 新增 `eps_field_removed_by_yahoo`，讓下游知道不是單季缺漏。EPS 改用 MOPS／FinMind。
- 不建議：用淨利 ÷ 股數推 EPS（推導值不是公司公布的 EPS，和 MOPS 比對會有股數時點差）。

## 方案決定

**使用者 2026-12-05 18:2x 決定走方案 A**（看過 `fixes/I039.md` 的 MOPS 對照後；修復 agent `942714e` 實作、`e6d1796` 上線）。`earnings_history.epsActual` 對 MOPS 42 季：21 季相同、12 季差 0.01、3 季差 30% 以上，修復 agent 寫成已知限制並揭露在 API 文件。

驗證 agent 在 deployed 後要做：重跑 Q069；加一條 accuracy 斷言比對 yfinance 路徑的 EPS 與 MOPS 同季，把已知的大差距季度列進問題卡的已知限制（不視為 FAIL 的依據要寫明），其餘季度差 ≤ 0.01，避免差距擴大時沒有發現。

## db/poc 規則檢查

方案 A、B 都不動 SQL；方案 B 若改 `latest_quarter_date` 的來源，正規化 view 要改 JSON 路徑（rule 18：欄位值改變 → 既有列要重建或 `_v2`，目前 0 列）。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I039.md`](../fixes/I039.md)），commit `942714e`（程式＋測試）、`e6d1796`、`f2ca9e2`（上線與 CI 紀錄），CI 都全部通過；先前 `9024327` 是 blocked 紀錄：

- `app/yfinance_source.py`：季度沒有 Basic EPS 時用 `Ticker.earnings_history.epsActual` 補（Basic EPS 優先）；`earnings_history` 例外記 source error、其他欄位照常；`source` 欄位含 `earnings_history`，可分辨修前修後的列。
- 已知限制寫進 docstring 與 API 文件（`app/main.py`）。
- 新增 `tests/source/test_yfinance_eps_fallback.py`（拿掉修改 4 FAIL）；全套 662 passed。

## 重爬與驗證

- 修復 agent：重啟 API；`crawl_delete_rows` 季表 10 列、年表 3 列（0 次 API），`crawl_insert_filtered` 放回原本的 10＋3 列（Yahoo 5 個 ticker）。`raw_quarterly_financials_yfinance` 10 列中 5 列 found（as_of 11-14 五檔），最新一季 EPS 10／10 有值（修前 0）；年表 3 列 `outside_yahoo_window`。
- 驗證 agent（第 86 輪修復同步）：重跑 Q069（[run](../runs/2026-12-05_Q069_r86.md)）：**C1 FAIL 5／5 → PASS**（comparable 5），C2–C6 PASS。新增 C7（最新一季 EPS 對 MOPS 同季差 ≤ 0.01，全表）：8 組可比 1 組違規（2317 2026Q2 4.24 vs 4.28），是方案 A 的已知限制（使用者決定時已看過對照），保留 FAIL 作監控，寫進 Q069 已知限制。
- 殘留：`epsActual` 不是公司公布值（修復 agent 實測 42 季 21 同、12 差 0.01、9 差更多），TTM 也受影響（6488 as_of 11-14 18.63 vs MOPS 19.61）；earnings_history 只有最近 4 季，較早的 as_of 仍沒有 TTM。需要公告 EPS 的決策用 MOPS／FinMind。

