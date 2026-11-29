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
