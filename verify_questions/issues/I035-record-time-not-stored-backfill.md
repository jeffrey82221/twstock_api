---
id: I035
title: 沒有記錄「第一次抓取時間」，歷史列幾乎全是事後回填：拿到的是上游現在的版本，若上游事後更正（財報重編、營收更正），as_of 當天其實看不到這個值
severity: S3                 # 值本身是官方的、只是可能比當時新；無法事後補救，只能量測、揭露、往後照時點爬
dimension: 時點正確性            # 2026-12-03 時點正確性從及時性拆出（使用者決定 3A）
layer: L3（seed／IMMV 只在 insert 當下凍結一次，沒有記錄時間）＋流程
status: closed               # 2026-12-02 指令 5：記錄時間表＋K3 改讀＋K3b 報警；回填列無法補救（已知限制），cron 由使用者決定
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

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | 寫入只在 `custom.http_get_content_logged`（`db/setting.sql`）的步驟 3b，與 `http_log`、`http_cache` 同一個函式；沒有新的 HTTP 呼叫路徑 |
| 2、9、11 | 沒有動任何 `db/poc` view；IMMV、seed、上游都不變 |
| 4 | 沒有 EXCEPTION 區塊；`ON CONFLICT (url) DO UPDATE` 是單句 upsert |
| 18 | 新表在 `job_control`，不是 pop 欄位；不需重建 IMMV |
| 快取／pin | 快取命中與 §10.5 pin 不經過步驟 3，不寫 `fetch_record`——記錄的是「真的向上游要到」的時間，pin 重建不會把舊列改成新的抓取時間 |

## 修復紀錄（2026-12-02，指令 5）

- `db/setting.sql`：
  - 新表 `job_control.fetch_record(url PK, first_at, first_hash, last_at, last_hash, n_fetches, n_changes)`。
  - 一次性回填：`http_log` 每個 URL 最早的成功請求（冪等，`ON CONFLICT DO NOTHING`；沒有內容雜湊）。
  - `custom.http_get_content_logged` 步驟 3b：回應是合法 JSON 時 upsert；`first_at` 不再改，`last_hash` 與上一次不同時 `n_changes` +1。
  - live DB 以 psql 只套用這兩段（`app_db`）：回填 15,389 個 URL。
- `verify_questions/pit_audit.py`：K3 改讀 `fetch_record`，多列「即時」「有雜湊」「上游改版」；新增 K3b（`http_log` 成功、`fetch_record` 沒有的 URL，必須 0，不是 0 就 exit 1）。
- 測試：`tests/sql/test_fetch_record.py`（假 `http_get`：第一次抓取建列、相同內容不加 `n_changes`、內容變了加 1 且 `first_at` 不變；5xx 不建列）。`pytest tests/sql tests/pipeline`：268 passed。
- 文件：README §13.2（記錄時間欄位）、§13.4（K3／K3b、回填列記為 L0 更正的規則）、§13.6；DATA_QUALITY §5.1、§5.2。

## 重爬與驗證

1. 不需重爬：記錄時間只對「之後真的去上游抓」的 URL 有意義，舊列的值無法事後換成當時的版本。
2. live 驗證：`custom.http_get_content_logged('…/2330/news/finmind?as_of=2026-12-01')` 新抓一次 → `fetch_record` 一列，`first_hash` 有值、`n_fetches` 1、`n_changes` 0。
3. `pit_audit.py`：exit 0；K3 10,684 個帶日期的 URL 中即時 31（quarterly-financials 13、news 15、revenue 3），回填仍幾乎 100%（量測，不是違規）；K3b 0。
4. 復發報警：`pit_audit.py` K3b（每輪指令 9）、`tests/sql/test_fetch_record.py`（CI）。

## 已知限制

- 2026-11-25 以前的列都是回填，值是上游現在的版本；無法補救，只能揭露（K3 回填比例）。accuracy 抽查遇到「現在的上游值 ≠ 當時公告值」記為 L0 更正（README §13.4）。
- 從 `http_log` 回填的 URL 沒有內容雜湊，要再抓一次才開始偵測上游改版。
- 公告期限當天的 cron 補爬是排程決定，留給使用者（§8.3 規則 7）；沒有 cron 時，即時比例只會因指令 3／5 剛好在公告期附近爬而上升。
