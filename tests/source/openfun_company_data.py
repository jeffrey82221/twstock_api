"""A synthetic OpenFun registry answer. No real company or person is in it."""
from datetime import datetime

SECRET_NAMES = ("虛構甲", "虛構乙", "虛構丙")
TAX_ID = "12345678"


def at(text):
    return int(datetime.fromisoformat(f"{text}+08:00").timestamp())


def day(year, month, dom):
    return {"year": year, "month": month, "day": dom}


def seat(name, title="董事", entity="", shares="1,000"):
    return {"序號": "0001", "職稱": title, "姓名": name, "所代表法人": entity, "出資額": shares}


def change(moment, old, new):
    return {"db_updated_at": at(moment), "old_value": old, "new_value": new}


T1, T2, T3, T4 = "2014-03-05T10:00:00", "2019-10-09T09:00:00", "2020-06-05T14:30:00", "2026-05-18T12:00:00"


def answer():
    """Five states: before the log; T1 capital and board; T2 only notation; T3 name, person; T4 only fields that vanish."""
    first = [seat("虛構甲", "董事長", ["87654321", "測試投資股份有限公司"]), seat("虛構乙", "獨立\n 董事", shares="0")]
    second = [*first, seat("缺額", "監察人")]
    third = [seat("虛構丙", "董事長", [0, "測試投資股份有限公司"]), *second[1:]]
    return {"data": {
        "公司名稱": "新名測試股份有限公司", "登記現況": "核准設立", "登記機關": "經濟部商業發展署",
        "資本總額(元)": "5,000,000", "實收資本額(元)": "2,000,000", "代表人姓名": "虛構丙", "公司所在地": "台北市測試路１號",
        "核准設立日期": day(1990, 1, 2), "最後核准變更日期": day(2020, 5, 20),
        "所營事業資料": [["CC01080", "電子零組件製造業"], ["CC01080", "電子零組件製造業"]], "董監事名單": third, "經理人名單": [],
        "財政部": {"營業人名稱": "新名測試"},
        "_change_logs": {
            "實收資本額(元)": [change(T1, "1,000,000", "2,000,000")],
            "董監事名單": [change(T1, first, second), change(T3, second, third)],
            "公司所在地": [change(T2, "臺北市測試路1號", "台北市測試路１號")],
            "公司名稱": [change(T3, "舊名測試股份有限公司", "新名測試股份有限公司")],
            "代表人姓名": [change(T3, "虛構甲", "虛構丙")],
            "最後核准變更日期": [change(T1, day(2012, 7, 1), day(2014, 2, 20)), change(T3, day(2014, 2, 20), day(2020, 5, 20))],
            "公司狀況": [change(T4, "核准設立", "")],
            "登記現況": [change(T4, "", "核准設立")],
            "章程所訂外文公司名稱": [change(T4, "MADE UP CO", "")],
        },
        "_version_map": [],
    }}


NOT_REGISTERED = {"data": {"財政部": {}}}
