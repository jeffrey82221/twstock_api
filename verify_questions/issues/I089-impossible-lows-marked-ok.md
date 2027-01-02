---
id: I089
title: 美股歷史日線有 3 天的最低價不合理，卻標示為正常
severity: S1
dimension: 合理性
layer: L0（DoltHub 日線）＋L1（`app/us_history_source.py` 的 `price_check` 只看開收盤是否在高低價之間）
status: closed
pop_tables: [us_history_daily]
seeds: [us_history_update_list]
found_by: [Q199（第 166 輪）]
---

## 症狀（附可重現的 SQL）

Q199 C6 **FAIL**：3 列。最低價不到開盤與收盤的一半，當天的開收盤都正常。

| 公司 | 日期 | 開收盤較低者 ÷ 最低價 |
| --- | --- | ---: |
| MRK | 2021-06-11 | 4.98 |
| VZ | 2026-01-08 | 3.79 |
| WOLF | 2025-09-29 | 2.24 |

WOLF 那天重整完成、換發新股，最低價可能是舊股的價格。

## 影響

用最低價算停損或波動度，會以為當天大跌過。收盤價與報酬不受影響。

## 修復方案（採用 A，已部署）

- **A（建議）**：最高或最低價離開收盤價超過一倍時，`price_check` 標成 `bad_range`。全部 145 萬列只有這 3 列符合，GME 2021 年 1 月那種真的大波動不會被標到。

## 結案（2027-01-02，第 167 輪）

- [PR #159](https://github.com/jeffrey82221/twstock_api/pull/159)：最低價不到開收盤一半、最高價超過兩倍的日子標成 `bad_range`，值不改。
- 部署後 3 天都已標示，Q199 8／8。
