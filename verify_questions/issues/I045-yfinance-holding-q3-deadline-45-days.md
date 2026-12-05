---
id: I045
title: yfinance 季報路徑不知道金控 Q1／Q3 期限是 60 天：2882 國泰金 as_of 2026-11-14 就看到 2026Q3（金控期限 11-29，早 15 天）；PIT 稽核 K1 = 1
severity: S3                 # 只影響 13 家上市金控的 Q1／Q3，每年 2 個 15 天窗口；以 yfinance 最新一季做決策的回測會用到未公告的季報
dimension: 時點正確性
layer: L3（seed：`financial_quarter_yfinance_list` 的期限一律 45 天）＋ L1（`app/service.py` `_yf_expected_quarter` 不分金控）
status: diagnosed            # 2026-12-05 第 103 輪指令 9（PIT 稽核 exit 1）發現並診斷（指令 4）；不改程式。I019「未處理（同類，另記）」的那一項
pop_tables: [financial_quarterly_yfinance, financial_yearly_yfinance]
seeds: [financial_quarter_yfinance_list]
found_by: [pit_audit.py（第 103 輪，K1）, Q007（第 102 輪補爬 2882 的 yfinance 列）]
---

## 症狀（附可重現的 SQL）

```sql
SELECT stk_code, as_of, latest_quarter_date, latest_quarter_eps, (latest_quarter_date + 60) AS holding_deadline
FROM pop.financial_quarterly_yfinance
WHERE stk_code IN ('2880','2881','2882','2883','2884','2885','2886','2887','2888','2889','2890','2891','2892','5880')   -- app/pit.py FINANCIAL_HOLDING_CODES
  AND EXTRACT(MONTH FROM latest_quarter_date) IN (3, 9)
  AND latest_quarter_date + 60 > as_of
-- 2026-12-05：2882 as_of 2026-11-14、latest_quarter_date 2026-09-30、EPS 1.99（金控 Q3 期限 11-29）
```

`pit_audit.py`：`financial_quarterly_yfinance` K1 **1**（最多早 15 天），exit 1（第 102 輪以前都是 0；Q007 第 102 輪補爬 5 檔 yfinance 時才有 2882 的列）。

## 證據

- `app/pit.py`：上市金控（`FINANCIAL_HOLDING_CODES`）Q1／Q3 期限 60 天（05-30、11-29），TWSE 114Q3 公告「金控以外 11-14、13 家金控 11-29」（I019）。
- `db/poc/financial_quarter_yfinance_list.sql` 註解：「金控 60 天（I019）在 yfinance 路徑沒有套用，見 I019『未處理』」；seed 的 Q3 期限一律 `q + 45 days` = 11-14。
- I019「未處理（同類，另記）」：`app/service.py` 的 `_is_quarter_before`、`_yf_expected_quarter` 仍用 45 天，「目前這兩條路徑的金控資料很少（I016 讓 yfinance TTM 全空），留待 I016 修復時一起處理」。I016、I039 修好後 yfinance 有資料了，這個缺口變成實際的 K1 列。
- Q007 C4（yfinance 最新一季在 as_of 已過期限）用的是 45 天期限，所以 PASS；PIT 稽核用金控 60 天，所以報 K1。

## 根因

L3＋L1：金控的 60 天期限只在 MOPS 路徑（I019）套用；yfinance seed 在 11-14 產生 as_of，adapter 依 45 天判斷「應該看到 Q3」，回傳 Yahoo 現在已有的 Q3（爬取時點 12-05，已經公告）。若在 11-14 當天即時爬，Yahoo 可能還沒有 Q3，會凍結成「找不到預期季度」。

## 同類掃描

| 路徑 | 金控 Q1／Q3 期限 | 狀態 |
| --- | --- | --- |
| MOPS 季報（`mops_quarterly_financials`） | 60 天（I019） | 已處理 |
| yfinance 季表 seed＋`_yf_expected_quarter` | 45 天 | **本 issue** |
| FinMind 季度（`_is_quarter_before`） | 45 天 | 同類（目前 FinMind 季表沒有金控的列，未實測） |

## 修復方案

- **方案 A（建議）**：seed 的期限與 `_yf_expected_quarter`、`_is_quarter_before` 都改用 `app/pit.py` 的金控規則（金控 Q1／Q3 60 天）；2882 as_of 11-14 那一列刪掉，seed 改產生 11-29 後重爬（rule 18：raw 凍結，刪列重爬）。Q007 C4 的期限同步改成金控規則。
- **方案 B（只揭露）**：不改，PIT 稽核對 yfinance 金控 Q1／Q3 加例外並寫進 Q007／Q069 已知限制。稽核出現例外清單後容易掩蓋新的 K1，不建議。

## db/poc 規則檢查

方案 A 改 `db/poc/financial_quarter_yfinance_list.sql`（seed 期限）與 `app/service.py`；raw 列刪除重爬。
