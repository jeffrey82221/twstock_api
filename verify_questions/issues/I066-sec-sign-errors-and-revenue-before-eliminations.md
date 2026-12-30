---
id: I066
title: 公司在 SEC XBRL 把正負號填反，或營收標了未消除部門間銷售的合計 → sec_financial 照收；LULU、DIOD 的市銷率空白
severity: S2                 # 錯值會讓營收年增率變成 -200% 或多 28%；每日估值只有空白，沒有錯值
dimension: 一致性
layer: L1（`app/sec_edgar_source.py` 沒有正負號核對；`_choose` 對較大的 `Revenues` 沒有上限）
status: closed
pop_tables: [sec_financial, us_stock_valuation_basis, us_stock_valuation_daily]
seeds: [sec_update_list, us_stock_update_list]
found_by: [Q152（第 153 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

[Q152](../questions/Q152-sec-signs-and-revenue-basis.md) C2 **FAIL 32**、C3 **FAIL 21**、C4 **FAIL 2**、C5 **FAIL 5**。

```sql
SELECT metric, period_type, period_end, previous_value, value, change_type, filing_date FROM pop.sec_financial
WHERE cik = 1397187 AND filing_date = '2012-09-07' AND value < 0
```

## 證據

- **正負號相反**：lululemon 2012-09-07 的 10-Q 把營收、成本、毛利、營業利益都標成負數，系統把去年同期的正數「更正」成負數，2013-03 的 10-K 才改回來。OLED、KLIC、TXN、EMR、VSH、LOGI、LKQ 的成本、研發或資本支出也有負數。
- **虧損但 EPS 為正**：CRSR 2018、2019、2023 年，META 2012 年第三季。
- **營收口徑**：Diodes 2014-08-08 的 10-Q 有兩個營收科目。`Revenues` 是 286.6 百萬，`SalesRevenueNet` 是 223.2 百萬；成本加毛利等於後者。系統選了前者，2015-03 才被改掉。
- **估值**：同一天的營收和前一版差太多，`revenue_status` 變成 `restated_basis`，LULU 132 天、DIOD 140 天沒有市銷率。

## 根因

- `scale_suspect` 只檢查差一千倍，沒有檢查正負號。
- `_choose` 為了保留含金融收入的總營收（Snap-on），只要 `Revenues` 較大就採用，沒有上限。

## 同類掃描

217 家的全部版本用新舊規則各算一次：18 家改變，其中只有 LULU、DIOD 影響估值。

## 修復方案（A）

- **A（採用，建議）**：正負號可能相反的數字標 `scale_suspect`，數值照申報原樣；`Revenues` 比對得上的營收大超過 15% 時改用後者。
- **B（不採用）**：直接把負數改成正數。會改動申報的原始數字，而且兩版互為相反數時無法判斷哪一版才對。

## 重爬與驗證

修復分支見 [PR #124](https://github.com/jeffrey82221/twstock_api/pull/124)。用修正後的版本離線模擬，C2～C5 都是 0 筆。上線後重跑 Q152。

**2026-12-30 部署**（`ba204e1`，5002 跑 `871da80`）：重算 LULU、DIOD（市銷率補回或更正，272 個公司日，和試算相同），刪除並重載 18 家的 `sec_update_list`。Q152 8／8、Q136 4／4、Q137 4／4、Q138 12／12、Q148 9／9、Q150 6／6 → **closed**。
