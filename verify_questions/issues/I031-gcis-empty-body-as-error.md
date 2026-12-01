---
id: I031
title: 經濟部商工 API 對外國註冊公司（KY、開曼控股）回 HTTP 200 空 body，adapter 當成上游失敗（JSONDecodeError），營業項目 raw 帶 source_errors
severity: S3                 # 不是錯值；可取得性斷言與 retry 會一直把它當失敗
dimension: 有效性
layer: L1（＋L0：外國公司不在經濟部公司登記資料）
status: closed
pop_tables: [raw_company_info, company_business_items]
seeds: [company_list]
found_by: [I028 重爬, Q056]
---

## 症狀（附可重現的 SQL）

[I028](I028-company-list-only-ic-chain-members.md) 把不在產業鏈上的上市櫃公司補進母體後，[Q056](../questions/Q056-business-items-design-share.md) C1（每家公司至少有代碼或文字敘述）111 列、C4（營業項目 raw 沒有錯誤）99 列 FAIL：

```sql
SELECT e->>'source' AS src, left(e->>'message', 60) AS msg, count(*)
FROM pop.raw_company_info, jsonb_array_elements(business_items->'source_errors') e
GROUP BY 1, 2
-- GCIS | JSONDecodeError: JSONDecodeError: Expecting value: line 1 column 1 (char 0) | 99（TDR 刪除前 109）
```

## 證據

- `curl 'https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C?%24format=json&%24filter=Business_Accounting_NO%20eq%2037759808'`（1256 鮮活控股）→ **HTTP 200、0 bytes**。同一 API 對 2330（22099131）回正常 JSON。
- 失敗的公司名稱都是「控股」「(開曼)」「-KY」：1256 鮮活控股、1337 亞洲塑膠再生資源控股、1338 廣華控股、1341 富林塑膠工業(開曼)控股、1626 艾美特(開曼)國際……它們是外國註冊公司，在經濟部公司登記資料裡查不到。
- 刪掉重爬一次（delete 109 → insert 109，2026-12-01）結果完全相同，不是暫時性失敗。

## 根因

- **L0**：外國註冊公司不在經濟部商工登記資料，API 回 200 空 body（不是 `[]`）。
- **L1**：[`app/sources.py`](../../app/sources.py) `get_business_scope` 經 `_http_get` 呼叫 `r.json()`，空 body 丟 `JSONDecodeError`，記成 GCIS source error。

## 同類掃描

失效模式「合法空回應被當成上游失敗」（[I013](I013-mops-product-revenue-legit-pages-as-failure.md)、[I014](I014-empty-answers-treated-as-failures.md) 同家族）。`_http_get` 的其他呼叫者（TWSE／TPEx OpenAPI、FinMind）沒有回空 body 的紀錄；只改 GCIS 這個呼叫點。

## 修復方案

- **改哪些檔**：`app/sources.py`：`_http_get` 加 `empty_ok`（HTTP 200 且 body 為空時回 `None`，不記錯）；`get_business_scope` 用 `empty_ok=True`，空 body 視為「經濟部查無此公司」，回空清單並快取；business-items 回應加 `registry_status: "not_in_gcis"` 讓斷言分辨。
- **測試**：`tests/source/test_business_scope_source.py` 加空 body 的 fixture。
- **_v2 SQL**：不需要（`company_business_items` 只展開代碼，不讀新欄位）。
- **影響的既有列**：99 個 `company_list` 列（刪掉重爬，經濟部 99 次）。
- **斷言**：[Q056](../questions/Q056-business-items-design-share.md) C1 排除 `not_in_gcis`（外國公司本來就沒有經濟部營業項目），C4 修好後應 0 違規。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

- `app/sources.py`：`_http_get` 加 `empty_ok`（HTTP 200 空 body 回 `None`、不記錯）；`get_business_scope` 用 `empty_ok=True`。空 body 或 `[]` → `not_in_gcis`；有登記但 `Cmp_Business` 是空清單 → `no_business_items`（重爬時發現的第二種情況：12 家外國公司認許，例 2929 淘帝-KY `英屬開曼群島商淘帝國際控股有限公司`、`Cmp_Business: []`）。`business_scope_registry_status()` 回這兩種原因。
- `app/service.py` `query_business_items`：營業項目為空且有原因時，回應加 `registry_status`。
- 與方案的差異：方案只有 `not_in_gcis`，實作多了 `no_business_items`；[Q056](../questions/Q056-business-items-design-share.md) C1 兩種都排除（上游本來就沒有營業項目），仍然抓得到「上游有、adapter 沒拆出來」的情況。
- 測試：`tests/source/test_business_scope_source.py` 加 3 個（空 body 不記錯、回應帶 `not_in_gcis`、有登記無營業項目）。4 passed。

## 重爬與驗證

1. 重啟 API：`/api/company/1256/business-items` → `found=true`、`error=null`、`registry_status=not_in_gcis`（修前 found=false＋GCIS `JSONDecodeError`）。
2. `crawl_delete_rows company_list`：營業項目全空的 111 家（99 家錯誤＋12 家空清單）→ deleted 111（pin 222、0 HTTP）→ 每批 10 重爬；一批 15 秒逾時 rollback，重試成功。
3. 再發現 12 家 `Cmp_Business: []` → 加 `no_business_items` 後刪 12（pin 24）重爬。
4. 結果：`raw_company_info` 的 GCIS source_errors 99 → 0；`registry_status` `not_in_gcis` 99 家（名稱全是 -KY）、`no_business_items` 12 家。
5. [Q056](../questions/Q056-business-items-design-share.md)：4／4 PASS（C1 111 → 0、C4 99 → 0；[run](../runs/2026-12-01_Q056b.md)），題目回到 passing。C1、C4 是復發報警。

## 提交與 CI

- `44a8d7f`（PR #82），run 46567317710：6／8 通過。`test-live-sql` 2 個 FAIL（`raw_company_valuation`、`foreign_ownership`）、`test-upstream` 4 個 FAIL（TWSE `STOCK_DAY`、`T86`、`MI_QFIIS`、`BWIBBU` 讀取逾時／connection reset），都是 CI runner 連 TWSE 的問題；`raw_company_info`、`company_business_items` 的 live view 通過。
