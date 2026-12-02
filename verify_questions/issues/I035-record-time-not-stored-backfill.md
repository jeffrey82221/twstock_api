---
id: I035
title: 沒有記錄「第一次抓取時間」，歷史列幾乎全是事後回填：拿到的是上游現在的版本，若上游事後更正（財報重編、營收更正），as_of 當天其實看不到這個值
severity: S3                 # 值本身是官方的、只是可能比當時新；無法事後補救，只能量測、揭露、往後照時點爬
dimension: 及時性（PIT）
layer: L3（seed／IMMV 只在 insert 當下凍結一次，沒有記錄時間）＋流程
status: diagnosed
pop_tables: [全部 raw_*]
seeds: [全部]
found_by: [pit_audit.py K3（2026-12-01）]
---

## 症狀

`pit_audit.py` K3（第一次抓取距查詢時點超過 14 天＝回填；資料來源是 `job_control.http_log`，最早一筆 2026-11-23）：

| endpoint | URL 數 | 回填比例 |
| --- | ---: | ---: |
| `company-valuation` | 1,798 | 100% |
| `revenue/twse` | 1,032 | 100% |
| `quarterly-financials` | 683 | 98.1%（13 列是 I019 在期限當天補的） |
| `news/finmind` | 98 | 85.7% |
| 其他 11 個 endpoint | — | 100% |

## 證據與影響

- 資料庫在 2026-11-25 整個重建（§10.6），所有 2026-11 以前的 as_of 都是這一週才抓的。
- 回填的值是上游**現在**提供的版本：MOPS 月營收彙總頁每天重新產生、會反映公司的營收更正；季報表格反映的是目前申報的版本（重編後覆蓋）。這正是「保留歷史版本，不覆寫重編資料」要避免的情況：as_of 2024-05-15 那一列的值，可能是 2025 年才更正的數字。
- 本系統的 seed＋IMMV 天生是 insert-only 快照：**只要在公告時點附近爬**，每一列就是當時的版本，之後上游更正也不會覆蓋（新的 as_of 才拿新值）——等於免費的 PIT 版本化。問題只在「歷史回填」與「沒有記錄抓取時間，分不出哪些列是當期快照」。
- `http_log` 只保留抓取紀錄，不是 pop 列的屬性；IMMV 重建（`refresh_immv`、`pop_update_mat_views`）會以重建當下的回應覆蓋，抓取時間也跟著改變。

## 根因

- **L3**：raw 表沒有 `fetched_at`（第一次取得回應的時間），K3 只能從 `http_log` 推。
- **流程**：題目補爬與 §10.6 重建都是「現在」去抓歷史 as_of。

## 同類掃描

全部 raw 表都一樣（K3 表）。

## 修復方案（建議）

- **量測與揭露（立即，不改程式）**：`pit_audit.py` K3 每輪盤點記一次；README §13 規定 accuracy 抽查若發現「現在的上游值 ≠ 當時公告值」，記為 L0 更正，不算錯值。
- **記錄時間**：`db/setting.sql` 的 `custom.http_get_content_logged` 已寫 `http_log`；加一張 `job_control.first_fetch`（url → 第一次成功的時間與回應雜湊），不被 IMMV 重建覆蓋，K3 改讀它。
- **往後照時點爬**：公告型 seed（月營收、季報、yfinance 財報）在公告期限當天由 cron 補爬（I016／I019 已把 seed 對齊期限；排程留給使用者，§8.3 規則 7）。
- 復發報警：K3 的「當期快照」比例應隨時間上升。

## db/poc 規則檢查

`first_fetch` 動 `db/setting.sql` 時依 §10.1 逐條填寫（rule 1／3：寫入只能在 `custom.http_get_content_logged` 內）。

## 修復紀錄

## 重爬與驗證
