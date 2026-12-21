---
id: I061
title: Q102 C5 假設「EPS 與純益率同號」，但 EPS 只算母公司、純益率含非控制權益 → 2002 2025Q4、3105 2025Q1 一正一負是上游真實值
severity: S4                 # 斷言前提錯，資料正確；沒有錯值進庫
dimension: 合理性
layer: L7（Q102 C5 斷言）
status: closed
pop_tables: [mops_quarterly_financials]
seeds: [mops_quarterly_financials_quarter_list]
found_by: [Q102（第 147 輪，批次收尾的全 passing 唯讀掃描）]
---

## 症狀（附可重現的 SQL）

[Q102](../questions/Q102-quarterly-ytd-vs-twse-openapi.md) C5（全表：EPS 與純益率同號）第 147 輪 **FAIL 2**：

```sql
SELECT stk_code, fiscal_year, quarter, eps, net_margin_pct FROM pop.mops_quarterly_financials
WHERE eps IS NOT NULL AND net_margin_pct IS NOT NULL AND eps <> 0 AND net_margin_pct <> 0
  AND sign(eps) <> sign(net_margin_pct)
-- 2002 2025Q4 EPS −0.02、純益率 1.17%；3105 2025Q1 EPS 0.04、純益率 −1.77%
```

第 109 輪出題時全表 72 列 0 違規；2026-12-20 重建與本批補爬後全表變大，兩列進來。

## 證據（L0：MOPS t163sb04 原頁，2026-12-21 直接查）

| 公司 | 期間 | 營收（千元） | 本期淨利（合併） | 歸屬母公司 | 歸屬非控制權益 | 基本 EPS |
| --- | --- | --- | --- | --- | --- | --- |
| 3105 | 2025Q1 | 3,575,803 | −63,334 | **+15,628** | −78,962 | 0.04 |
| 2002 | 2025 前三季 | 241,782,578 | −4,393,520 | −4,138,992 | −254,528 | −0.27 |
| 2002 | 2025 全年 | 317,155,264 | −3,506,701 | −4,349,185 | +842,484 | −0.29 |

- 3105 2025Q1：合併虧損 63.3 百萬、母公司賺 15.6 百萬（非控制權益虧 79.0 百萬）→ EPS 正、純益率 −63,334 ÷ 3,575,803 = −1.77%。
- 2002 2025Q4 單季（全年 − 前三季）：合併 +886.8 百萬（純益率 1.17%）、母公司 −210.2 百萬（EPS −0.02）、非控制權益 +1,097.0 百萬。
- 管線的值和原頁一致：EPS 來自 t163sb04、純益率來自 t163sb06，單季相減（I001）也正確。

## 根因

**L7**：C5 的前提「一正一負代表抓錯公司、期別或正負號」不成立——EPS 是歸屬母公司、純益率是合併（含非控制權益），非控制權益和母公司反向而且較大時就會異號。[Q050](../questions/Q050-gross-margin-accuracy-reasonableness.md) C3 是同一條規則，出題時已經寫明這個原因並加了門檻（|EPS| ≥ 0.05、|純益率| ≥ 1），Q102 C5 沒有沿用。

## 同類掃描

- 全部題卡 `sign(` 與「同號」：只有 Q050 C3（有門檻，第 147 輪全表 0 違規）與 Q102 C5（無門檻）。
- 年度版 `financial_analysis`（t51sb02）的 EPS 與純益率異號／不一致已由 [I041](I041-t51sb02-eps-margin-mismatch-nci.md)、Q087 處理（同樣是非控制權益）。

## 修復方案

- **方案 A（建議）**：Q102 C5 沿用 Q050 C3 的門檻（|EPS| ≥ 0.05 且 |純益率| ≥ 1 才比），說明改寫成真正的原因，加可比對列數；兩列都低於 EPS 門檻。題卡改動，不動資料。
- **方案 B**：管線多存 t163sb04 的「歸屬母公司淨利」，C5 改比 EPS 與母公司淨利率。要改 `parse_income_statement_html`、schema、`db/poc` SQL 與 IMMV，範圍大；門檻法已足夠抓「抓錯公司／期別」這類大錯，不建議。

## db/poc 規則檢查

方案 A 不動 SQL。

## 修復紀錄

方案 A（[fixes/I061.md](../fixes/I061.md)）：Q102 C5 沿用 Q050 C3 的門檻（|EPS| ≥ 0.05 且 |純益率| ≥ 1），說明改成真正原因；不動資料。

## 重爬與驗證

- 修復 agent 唯讀重跑 Q102 5／5（C5 可比對 169、0 違規）。第 148 輪修復同步 Q102 **5／5** → **closed**。
