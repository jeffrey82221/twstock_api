"""I029：商工把營業項目代碼寫在說明欄、代碼欄留空時，要拆成代碼與說明。"""
import asyncio

from app import sources


def test_code_in_description_is_split(monkeypatch):
    payload = [{"Cmp_Business": [
        {"Business_Seq_NO": "1", "Business_Item": "", "Business_Item_Desc": "CC01080\t電子零組件製造業"},
        {"Business_Seq_NO": "2", "Business_Item": "", "Business_Item_Desc": "I501010 產品設計業"},
        {"Business_Seq_NO": "3", "Business_Item": "F401010", "Business_Item_Desc": "國際貿易業"},
        {"Business_Seq_NO": "4", "Business_Item": "", "Business_Item_Desc": "研究、開發、製造、銷售下列產品："},
        {"Business_Seq_NO": "5", "Business_Item": "", "Business_Item_Desc": "1.各種積體電路之設計。"},
    ]}]

    async def fake_get(url, **kwargs):
        return payload

    monkeypatch.setattr(sources, "_http_get", fake_get)
    monkeypatch.setattr(sources, "_business_cache", {})
    items = asyncio.run(sources.get_business_scope("28112890"))

    coded = [(i["code"], i["desc"]) for i in items if not i["is_narrative"]]
    assert coded == [("CC01080", "電子零組件製造業"), ("I501010", "產品設計業"), ("F401010", "國際貿易業")]
    narrative = [i["desc"] for i in items if i["is_narrative"]]
    assert narrative == ["研究、開發、製造、銷售下列產品：", "各種積體電路之設計。"]


def test_empty_gcis_body_is_not_registered_not_an_error(monkeypatch):
    """I031: GCIS answers HTTP 200 with an empty body for foreign-registered companies (KY／開曼控股)."""
    import httpx

    class FakeResp:
        status_code = 200
        content = b""

        def raise_for_status(self):
            return None

        def json(self):
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

    async def fake_get(self, url, **kwargs):
        return FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(sources, "_business_cache", {})
    monkeypatch.setattr(sources, "_business_not_registered", set())
    token = sources._request_source_errors.set([])
    try:
        items = asyncio.run(sources.get_business_scope("37759808"))
        errors = sources.get_source_errors()
    finally:
        sources._request_source_errors.reset(token)
    assert items == [] and errors == []
    assert sources.business_scope_not_registered("37759808")


def test_business_items_response_marks_not_in_gcis(monkeypatch):
    import app.service as service

    async def fake_basic(stock_id):
        return {"tax_id": "37759808"}

    async def empty_scope(tax_id):
        sources._business_not_registered.add(tax_id)
        return []

    monkeypatch.setattr(service, "_get_basic", fake_basic)
    monkeypatch.setattr(service, "get_business_scope", empty_scope)
    monkeypatch.setattr(sources, "_business_not_registered", set())
    out = asyncio.run(service.query_business_items("1256"))
    assert out["found"] is True and out["registry_status"] == "not_in_gcis"


def test_registered_company_without_business_items(monkeypatch):
    """I031: 外國公司認許（例 2929 淘帝-KY）有登記，但 Cmp_Business 是空清單。"""
    async def fake_get(url, **kwargs):
        return [{"Business_Accounting_NO": "54381224", "Company_Name": "英屬開曼群島商淘帝國際控股有限公司", "Cmp_Business": []}]

    monkeypatch.setattr(sources, "_http_get", fake_get)
    monkeypatch.setattr(sources, "_business_cache", {})
    monkeypatch.setattr(sources, "_business_no_items", set())
    assert asyncio.run(sources.get_business_scope("54381224")) == []
    assert sources.business_scope_registry_status("54381224") == "no_business_items"
    assert sources.business_scope_registry_status("22099131") is None
