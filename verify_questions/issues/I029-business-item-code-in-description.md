---
id: I029
title: 經濟部把營業項目代碼寫在說明欄、代碼欄留空時，adapter 把它當文字敘述，company_business_items 少了這些代碼（6695 的 6 個）
severity: S3                 # 缺值，但目前只有 1／915 家；用營業項目篩選公司時會漏掉它
dimension: 完整性
layer: L1（＋L0：上游欄位用法不一致）
status: closed
pop_tables: [raw_company_info, company_business_items]
seeds: [company_list]
found_by: [Q056]
---

## 症狀（附可重現的 SQL）

[Q056](../questions/Q056-business-items-design-share.md) C2：文字敘述裡以營業項目代碼開頭的條目，應該都在 `company_business_items`。

```sql
SELECT r.stk_code, n.item
FROM pop.raw_company_info r
CROSS JOIN LATERAL jsonb_array_elements_text(coalesce(r.business_items->'narrative', '[]'::jsonb)) AS n(item)
WHERE n.item ~ '^[A-Z]{1,2}[0-9]{5,6}\s'
  AND NOT EXISTS (SELECT 1 FROM pop.company_business_items i
                  WHERE i.stock_id = r.stk_code AND i.code = substring(n.item FROM '^([A-Z]{1,2}[0-9]{5,6})'))
-- 6 列，全部是 6695 芯鼎：CC01080、I501010、F401010、I301010、I301020、F601010
```

## 證據

`raw_company_info.business_items` 的 6695（2026-11-30 查）：`categories` 是空陣列，`narrative` 有 12 條，前 6 條是 `"CC01080\t電子零組件製造業"` 這種「代碼＋tab＋說明」，後 6 條才是真正的文字敘述。全表 915 家中 `categories` 為空的有 8 家，其餘 7 家的敘述都沒有代碼（早年登記的文字型營業項目，L0 合法）。

## 根因

- **L0**：經濟部商工登記公示資料（`Cmp_Business`）對這家公司把代碼放在 `Business_Item_Desc`，`Business_Item` 留空。
- **L1**：[`app/sources.py`](../../app/sources.py) 760–772 行只用 `Business_Item` 判斷：代碼欄空就標成 `is_narrative`，沒有檢查說明欄開頭是不是代碼。

## 同類掃描

全表 `raw_company_info` 915 家：`categories` 有值而敘述裡又有代碼的 0 家；`categories` 為空、敘述裡有代碼的只有 6695。其他用到經濟部的欄位（公司名稱、統編）不受影響。

## 修復方案

- **改哪些檔**：`app/sources.py`：代碼欄為空、但說明欄符合 `^([A-Z]{1,2}\d{5,6})\s+(.+)$` 時，拆成代碼與說明，`is_narrative=False`。
- **測試**：`tests/source/` 加一個「代碼寫在說明欄」的 fixture，斷言拆成 categories。
- **_v2 SQL**：不需要（欄位不變，只是多出列）。
- **影響的既有列**：`company_list` 1 列（6695）；`company_business_items` 增加 6 列。
- **重打 API 次數**：經濟部 1 次（§10.2 刪 6695 的 `company_list` 列再重爬；`company_basic_info_list` 是獨立的表，不受影響）。
- **復發報警**：[Q056](../questions/Q056-business-items-design-share.md) C2。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

- `app/sources.py` `get_business_scope`：代碼欄為空、說明欄符合 `^([A-Z]{1,2}\d{5,6})\s+(\S.*)$` 時，拆成代碼與說明（`_BUSINESS_CODE_IN_DESC`）。純文字敘述不受影響。
- 新增 `tests/source/test_business_scope_source.py`：tab 與空白分隔的代碼都拆出、原本有代碼的照舊、文字敘述（含「1.」序號）仍是 narrative。`pytest tests/source/ tests/endpoint/ -q`：248 passed。
- 重啟 API 後 `/api/company/6695/business-items` 回 6 個 categories、6 條 narrative（修前 0／12）。

## 重爬與驗證

- `crawl_delete_rows("company_list", {stk_code: "6695"})`：dry run 1 列、pin 2 筆；執行 `deleted`，`raw_company_info` 1 → 0、`company_business_items` 不變（6695 原本 0 列）。
- `crawl_insert_filtered("company_list", {stk_code: "6695"})`：pending 1、inserted 1；`company_business_items` 20,032 → 20,038，6695 有 CC01080、F401010、F601010、I301010、I301020、I501010。
- 重跑 [Q056](../questions/Q056-business-items-design-share.md)：4／4 PASS（C2 6 → 0）。復發報警：[Q056](../questions/Q056-business-items-design-share.md) C2。
