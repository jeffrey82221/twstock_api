---
id: I040
title: EPS TTM 是 4 季浮點數直接相加，沒有捨入，回應出現 13.709999999999999 這種位數
severity: S4                 # 顯示與精確比對問題，數值誤差 < 1e-14，不影響門檻判斷
dimension: 精確性
layer: L1（app/service.py `_ttm_value`、`_yf_anchored_ttm` 回傳 `sum(...)` 沒有 round）
status: closed               # 第 66 輪診斷；修復 agent 上線（6488ad0、6146a10，fixes/I040.md）；第 87 輪驗證 agent 重跑 Q073 5／5 PASS 後關單
pop_tables: [raw_yearly_financials, raw_quarterly_financials_yfinance, raw_yearly_financials_yfinance]
seeds: [financial_year_list, financial_quarter_yfinance_list, financial_year_yfinance_list]
found_by: [Q073（第 66 輪執行時的決策輸出）]
---

## 症狀（附可重現的 SQL）

Q073 的決策輸出：2317 2026-01-01 TTM `13.709999999999999`、2330 2025-01-01 `40.019999999999996`。全表（6 列有 TTM）3 列有浮點雜訊：

```sql
SELECT stk_code, as_of, financials->'eps'->>'ttm' AS ttm
FROM pop.raw_yearly_financials
WHERE (financials->'eps'->>'ttm')::numeric <> round((financials->'eps'->>'ttm')::numeric, 2)
-- 2330 2025-01-01 40.019999999999996、2317 2026-01-01 13.709999999999999、2882 2025-01-01 6.209999999999999
```

## 證據

- `app/service.py` 157–170 行 `_ttm_value`：`return sum(v for _, v in eligible), ...`；362 行 `_yf_anchored_ttm`：`return sum(values), quarters`。整個檔案沒有任何 `round(`。
- 上游單季 EPS 都是 2 位小數（Q055 C1 全表守住 `latest_quarter_value`），4 個 2 位小數的 float 相加會帶出二進位誤差。
- 淨利、營收 TTM 是整數元的 float 相加，不受影響（`1584450335000.0`）。

## 根因

- **L1**：TTM 是 adapter 自己算的推導值，沒有捨入到來源的位數。Q055 C1 只驗單季 EPS 的位數，沒有驗 TTM，所以之前沒抓到。

影響：數值誤差 < 1e-14，門檻判斷不受影響；但 (1) 查詢端用 `= 13.71` 精確比對會失敗，(2) 顯示與匯出時出現 17 位小數，(3) 和 MOPS／公司公布的 TTM 比對要另外加容差。yfinance 路徑目前 EPS 全是 NULL（I039），I039 修好後同樣會出現。

## 同類掃描

| 推導欄位 | 位置 | 是否捨入 |
| --- | --- | --- |
| EPS TTM（FinMind） | `_ttm_value` | **否** |
| EPS TTM（yfinance） | `_yf_anchored_ttm` | **否**（目前 NULL，I039） |
| 營業利益率 % | `query_financials*` 的 `op_income_ttm / revenue_ttm_fs * 100` | 否（`57.97645230874281`；比率本來就是推導值，不算缺陷，但同樣沒有位數約定） |
| 月營收年增率 % | `app/sources.py` | 否（`45.730399518079835`，Q074 C2 用 0.01 容差） |
| 估值隱含 EPS | `app/valuation_source.py` | 未查 |

## 修復方案

- **方案 A（建議）**：EPS TTM 在 `_ttm_value`、`_yf_anchored_ttm` 回傳前 `round(x, 2)`（來源位數）；比率類欄位不動，在 API 文件寫明「未捨入」。新增測試：4 季 [3.21, 3.19, 4.15, 3.16] 的 TTM 等於 13.71。影響既有列：`raw_yearly_financials` 6 列（3 列值會變），JSON 值改變，依 rule 18 刪除後重爬（FinMind 6 次）。
- **方案 B**：不改 API，在正規化層（若有）`round(..., 2)`；`raw_yearly_financials` 沒有正規化表，查詢端自己 round。
- 不建議：維持現狀只靠查詢端容差（每個新斷言都要記得加）。

## db/poc 規則檢查

方案 A 不動 SQL。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I040.md`](../fixes/I040.md)），commit `6488ad0`（程式＋測試）、`6146a10`、`4eb7a61`（上線與 CI 紀錄），CI 都全部通過：

- `app/service.py`：新增 `_sum_ttm`，FinMind（`_ttm_value`）與 yfinance（`_yf_anchored_ttm`）的 EPS TTM 捨入到 2 位小數；淨利、營收、營業利益照舊加總。
- `app/schemas.py`：`EpsSection.ttm` 寫明捨入到 2 位；`operating_margin_pct` 寫明推導值、未捨入。
- 新增 `tests/source/test_ttm_rounding.py`（5 個，用 2882 真實 4 季重現 `6.209999999999999`；拿掉修改 2 FAIL）。

## 重爬與驗證

- 修復 agent：重啟 API；`raw_yearly_financials` 只刪除重爬有雜訊的 3 列（2330 2025、2317 2026、2882 2025；FinMind 3 次），另 3 列修前修後相同不動 → `ttm <> round(ttm, 2)` 3 → 0。
- 驗證 agent（第 87 輪修復同步）：重跑 Q073 **5／5 PASS**（[run](../runs/2026-12-05_Q073_r87.md)）。新增 C5（EPS TTM 最多 2 位，FinMind 與 yfinance 季表、年表全表）：11 個值 0 違規；yfinance 季表的 5 個值是 I039 修後才有的，這條對 yfinance 路徑不再是空檢查。
- 同類但未修：月營收年增率、估值隱含 EPS 等比率是推導值，不捨入（API 文件寫明），查詢端用容差。

