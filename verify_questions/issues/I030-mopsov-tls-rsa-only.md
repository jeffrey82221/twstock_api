---
id: I030
title: mopsov.twse.com.tw 改成只接受 RSA 金鑰交換的 AES256-GCM-SHA384，Python 預設 cipher 握手失敗，所有 MOPS 舊站 adapter 都拿不到資料
severity: S2                 # 回應帶 source_errors（found=false），不會變成看起來正常的錯值；但補爬會把失敗凍結進 pop
dimension: 可取得性
layer: L0（上游 TLS 設定改變）＋L1（adapter 沒有 MOPS 專用的 TLS 設定）
status: closed
pop_tables: [raw_monthly_revenue_twse, raw_product_revenue, raw_product_revenue_filers, raw_mops_quarterly_financials, raw_financial_analysis]
seeds: [financial_month_twse_list, product_revenue_month_list, financial_quarter_list, financial_analysis_year_list]
found_by: [指令 5 前置條件（2026-11-30，修 I023／I027 前 curl 對照）]
---

## 症狀（附可重現的 SQL）

2026-11-30 22:40 修 [I023](I023-mops-revenue-page-truncated.md) 前抽查上游：

```bash
curl -s 'localhost:5002/api/company/2308/revenue/twse?as_of=2026-10-10'
# found=false，source_errors 每一頁都是
# ConnectError: [SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] sslv3 alert handshake failure
```

同一個 URL 用 curl 是 200（456,350 bytes）。

```sql
-- pop 還沒有被凍結的列（沒有 cron 在跑，cron.job 0 筆）
SELECT count(*) FILTER (WHERE revenue::text LIKE '%SSLV3_ALERT%') FROM pop.raw_monthly_revenue_twse;  -- 0
-- raw_mops_quarterly_financials、raw_product_revenue、raw_financial_analysis、raw_company_info 也都是 0
```

## 證據

| 主機 | curl 協商結果 | Python 3.11（OpenSSL 3.0.13）預設 context |
| --- | --- | --- |
| `mopsov.twse.com.tw` | TLSv1.2 / **AES256-GCM-SHA384**（RSA 金鑰交換） | 握手失敗 |
| `mops.twse.com.tw` | TLSv1.3 / AES128-GCM-SHA256 | 正常 |
| `www.twse.com.tw`、`openapi.twse.com.tw` | TLSv1.3 | 正常 |
| `www.tpex.org.tw` | TLSv1.2 / ECDHE-RSA-AES128-GCM-SHA256 | 正常 |

- Python 3.10 起預設 cipher 字串只有 ECDHE／DHE 套件（`ssl.create_default_context().get_ciphers()` 17 個，沒有 `AES256-GCM-SHA384`），伺服器又只給 RSA 金鑰交換，所以握手失敗。curl（LibreSSL）預設仍提供 RSA 套件。
- `verify=False` 不影響 cipher 清單，所以 `tests/upstream` 的 MOPS contract（`verify=False`）一樣會失敗。
- 上次 CI `test-upstream` 通過是 2026-11-29 15:09 UTC（run 46276742099，`db66de7`），t51sb02 也打 mopsov，所以上游的改變在那之後。

## 根因

- **L0**：mopsov 舊站的 TLS 設定改成只接受 `AES256-GCM-SHA384`。
- **L1**：MOPS adapter（`app/sources.py` t21sc03、t05st08 三處；`app/mops_quarterly_financials.py` t163sb04／06；`app/mops_financial_analysis.py` t51sb02）都用 httpx 預設的 TLS context。

## 同類掃描

`grep -ohE "https://[a-z.]*(twse|tpex)[a-z.]*\.(com|org)\.tw" app/*.py`：7 個主機，只有 mopsov 不提供 ECDHE（上表）。`ic.tpex.org.tw`、`mopsfin.twse.com.tw` 沒有被管線呼叫失敗的紀錄，未另外量測。

## 修復方案

- **改哪些檔**：新增 `app/mops_tls.py` 的 `MOPS_SSL_CONTEXT`：certifi CA、保留憑證與主機名稱驗證、保留 Python 預設套件的順序，只在最後補上 `AES256-GCM-SHA384`、`AES128-GCM-SHA256`；6 個 MOPS `httpx.AsyncClient` 改用 `verify=MOPS_SSL_CONTEXT`。
- **測試**：`tests/source/test_mops_tls_source.py`（context 內容與順序、三個 adapter 都用這個 context）；`tests/upstream` 的 MOPS contract 改用同一個 context，並新增 mopsov t21sc03 的 contract（[I023](I023-mops-revenue-page-truncated.md) 修復時再加上頁面完整性判斷）。
- **_v2 SQL**：不需要。
- **影響的既有列**：0（pop 沒有被凍結的列）。
- **重打 API 次數**：0。
- **復發報警**：`tests/upstream` 的 `test_mops_mopsov_tls_and_revenue_page`（CI `test-upstream`）。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

- 新增 `app/mops_tls.py`；`app/sources.py`（4 處）、`app/mops_quarterly_financials.py`、`app/mops_financial_analysis.py` 的 MOPS client 加 `verify=MOPS_SSL_CONTEXT`。
- 修後直接呼叫 `_fetch_mops_revenue_page('sii', 115, 9)`：997 家、沒有 source error（修前握手失敗）。
- 測試：`tests/source/test_mops_tls_source.py` 3 passed；`RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -k mops`：2 passed（修前 t51sb02／t05st08 contract 在 mopsov 握手失敗）；`pytest -q`：521 passed、81 skipped（含 I023／I027 未提交改動的工作目錄）。
- 本機環境：Documents 被 iCloud「最佳化儲存空間」逐出，`.venv` 有 40,225 個 dataless 檔，import 與 pgserver（`pg_config` SIGKILL）都卡住；`find . -flags +dataless | xargs cat` 取回後恢復。和 README 指令 8 的「記憶體不足 SIGKILL」症狀相同，原因不同。

## 重爬與驗證

pop 沒有被凍結的列，不需要重爬。重啟 uvicorn 後：

| 呼叫 | 修前 | 修後 |
| --- | --- | --- |
| `/api/company/2308/revenue/twse?as_of=2026-10-10` | found=false，26 頁全部 SSL 握手失敗 | found=true，2026/09、65,399,563,000 元，沒有 source_errors（第一次冷啟動 504 超過預算，第二次 200） |
| `/api/company/1402/product-revenue?ym=11509`（t05st08） | — | found=true |
| t163sb06、t51sb02 直接 POST | 握手失敗 | 200（232 KB／13.3 秒、1.09 MB／26.8 秒）。API 端點冷啟動仍回 `upstream_timeout`：上游本身慢，超過請求預算，與 TLS 無關 |

## 提交與 CI

- `537acfe` push 到 `enhance/data_quality`（PR #82）；run 46453260434 的 8 個 check 全部通過（`test-upstream` 1m16s，含新的 mopsov contract）。
