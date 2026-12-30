---
id: I069
title: 8-K 的 1.01 標題後面多了「/」「and」或寫法不同時，殘字被當成合約內文 → sec_agreement 5 份標成 extracted 卻沒有內容
severity: S4                 # 5,451 份裡 5 份；摘錄是空話，合約類別是 NULL，不會被當成合約
dimension: 合理性
layer: L1（`app/sec_filing_text.py` 的 `read_agreement`）
status: closed
pop_tables: [sec_agreement]
seeds: [sec_text_update_list]
found_by: [Q163（第 156 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

[Q163](../questions/Q163-sec-and-trade-tables-agree.md) C5 **FAIL 5**。

```sql
SELECT cik, accession_number, section_length, excerpt FROM pop.sec_agreement WHERE status = 'extracted' AND section_length < 60
```

## 證據（2026-12-29 讀 SEC 原文）

| 公司 | 申報 | 摘錄 | 原文 | 應該的狀態 |
| --- | --- | --- | --- | --- |
| SANM | 0001104659-04-032392 | `/` | 1.01 和 2.03 的標題並列，共用一段 | shared_section |
| KMT | 0000950152-05-009856 | `and` | 1.01 和 5.02 的標題並列 | shared_section |
| VFC | 0000893220-06-000408 | `Entry into a Definitive Material Agreement.` | 1.01 和 5.02 的標題並列 | shared_section |
| TER | 0001193125-06-202090 | `See Items 5.02 and 8.01 below.` | 只寫見其他項目 | refers_elsewhere |
| RMBS | 0001193125-05-021252 | `See Section 2.03 …` | 只寫見其他項目 | refers_elsewhere |

## 根因

`_HEADING` 只去掉標準寫法的標題，剩下的標點、`and` 和「Definitive Material」被當成內文；`_ELSEWHERE` 只認得 `see item`，不認得 `see items`、`see section`。

## 修復方案（A）

- **A（採用，建議）**：標題的其他寫法一併去掉，去掉後只剩標點或 `and` 時當成沒有內文，改讀並列標題下的那一段；`_ELSEWHERE` 加上 `items`、`section 2.03`。

## 重爬與驗證

修復分支見 [PR #130](https://github.com/jeffrey82221/twstock_api/pull/130)。上線後重讀這 5 份、重載這 5 家的 `sec_update_list`，重跑 Q163。

**2026-12-30 部署**（`5a98d0c`，5002 跑 `871da80`）：重讀的 34 份 8-K 寫入本機後，刪除 13 家在 `sec_text_update_list` 的 2026-12-26 列（13 列），重載 26 列（2026-12-26 與 2026-12-30 各 13 列；上面寫的 `sec_update_list` 是誤植）。
`sec_agreement` 重載前後都是 5,763 列；內容改變的正好是 31 份，其中 5 份改變狀態：KMT、SANM、VFC → `shared_section`，RMBS、TER → `refers_elsewhere`。`sec_tw_mention`、`sec_filing_scan` 的內容不變。
Q163 8／8、Q137 4／4、Q139 13／13、Q140 8／8 → **closed**。

已知剩餘：AEIS 2006 年 3 份的標題寫成「Entry into a Definitive Material Contract」，摘錄開頭仍留著標題；後面有完整內文，不影響狀態。
