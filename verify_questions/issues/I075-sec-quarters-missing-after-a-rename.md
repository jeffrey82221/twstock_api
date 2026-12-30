---
id: I075
title: 美股財報換科目名稱後，第四季等單季數字沒有推算出來
severity: S2                 # 缺值
dimension: 完整性
layer: L1（`app/sec_edgar_source.py`）
status: closed
pop_tables: [sec_financial]
seeds: [sec_update_list]
found_by: [Q179（第 160 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q179 C1、Q182 C3 **FAIL**：Alphabet 2020Q4、2021Q4 與 NVIDIA 2020Q4 沒有單季營收。

```sql
SELECT period_type, period_start, period_end, concept, is_derived FROM pop.sec_financial WHERE cik = 1652044 AND metric = 'revenue' AND period_end IN ('2020-09-30', '2020-12-31')
```

## 根因

年報常只給全年數字，第四季靠「全年減前三季」推算。前三季與全年的 XBRL 科目不同時一律不推算，即使公司已用新科目重列過舊期間、金額完全相同。

## 修復方案（A）

- **A（採用，建議）**：公司用新科目重列的舊期間金額和先前公布的完全相同時，視為同一科目。
- B：不同科目一律相減。不採用：本機資料裡有 52 處兩個科目的金額不同。

## 重爬與驗證

修復見 [PR #141](https://github.com/jeffrey82221/twstock_api/pull/141)。上線後重載受影響公司的 `sec_update_list`（只讀本機檔案），重跑 Q179、Q182。

2026-12-30：PR #141 已部署（5002 更新到 `10b80a5`），37 家公司重載。Q179 6／6、Q182 C3 通過，關閉。
