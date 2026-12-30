"""app/openfun_company_source.py: versions rebuilt from the change log, dates, names, cache. No network."""
import asyncio
import gzip
import json
from datetime import date

import pytest

from app import openfun_company_source as src
from app.errors import UpstreamFetchError
from app.openfun_client import OpenFunRefused, OpenFunTokenMissing
from tests.source.openfun_company_data import NOT_REGISTERED, SECRET_NAMES, TAX_ID, T1, T3, answer, change, day, seat


@pytest.fixture
def upstream(monkeypatch):
    replies, calls = [], []

    async def request_json(method, url, params=None):
        calls.append((method, url, params))
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def basic():
        return {"1111": {"tax_id": TAX_ID}, "9999": {"tax_id": "00000000"}}

    monkeypatch.setattr(src.openfun_client, "request_json", request_json)
    monkeypatch.setattr(src, "load_basic_table", basic)
    return replies, calls


def versions():
    return src.build_versions(answer()["data"])


def test_versions_are_the_registration_as_it_was():
    built = versions()
    rows = [(v["version_no"], v["company_name"], v["paid_in_capital"], v["approval_date"], len(v["board"])) for v in built["versions"]]
    assert rows == [
        (1, "舊名測試股份有限公司", 1_000_000, "2012-07-01", 2),
        (2, "舊名測試股份有限公司", 2_000_000, "2014-02-20", 3),
        (3, "新名測試股份有限公司", 2_000_000, "2020-05-20", 3),
    ]
    assert built["chain_breaks"] == 0
    assert all(v["status"] == "核准設立" and v["business_item_codes"] == ["CC01080"] for v in built["versions"])


def test_available_date_is_when_the_change_was_seen_not_when_it_was_approved():
    first, second, third = versions()["versions"]
    assert (first["detected_at"], first["available_date"]) == (None, "2013-02-01")
    assert (second["detected_at"], second["available_date"]) == ("2014-03-05T10:00:00+08:00", "2014-03-05")
    assert third["available_date"] == "2020-06-05" and third["approval_advanced"] and not first["approval_advanced"]


def test_the_state_before_the_log_has_no_date_when_it_was_approved_later():
    data = answer()["data"]
    data["_change_logs"]["最後核准變更日期"][0]["old_value"] = day(2013, 6, 1)
    assert src.build_versions(data)["versions"][0]["available_date"] is None


def test_a_different_notation_or_a_vanished_field_is_not_a_version():
    built = versions()
    assert built["format_only_count"] == 2
    assert [v["changed_fields"] for v in built["versions"]] == [
        [], ["paid_in_capital", "approval_date", "board", "board_members"],
        ["company_name", "approval_date", "representative", "board_members"]]


def test_no_personal_name_is_kept():
    text = json.dumps(versions(), ensure_ascii=False)
    assert not any(name in text for name in SECRET_NAMES)
    assert [v["representative_changed"] for v in versions()["versions"]] == [False, False, True]


@pytest.mark.parametrize("entity, kept", [("虛構丁", None), ([0, "虛構丁"], None), ("行政院", "行政院"), ("測試投資有限公司", "測試投資有限公司")])
def test_a_person_in_the_entity_column_is_dropped(entity, kept):
    data = {"董監事名單": [seat("虛構甲", entity=entity)]}
    assert src.parse_state(data)["board"][0]["represented_entity"] == kept


def test_board_seats():
    chairman, independent, vacant = versions()["versions"][1]["board"]
    assert chairman == {"seat_no": 1, "title": "董事長", "is_independent": False, "represented_entity": "測試投資股份有限公司",
                        "shares": 1000, "is_vacant": False}
    assert independent["title"] == "獨立董事" and independent["is_independent"] and independent["represented_entity"] is None
    assert vacant["is_vacant"]


@pytest.fixture
def boards():
    """Versions of one company from [(paid-in capital, shares of the chairman)], capital and board changing each time."""
    def build(states, authorized="9,000,000,000"):
        states = [(f"{capital:,}", [seat("虛構甲", "董事長", shares=f"{shares:,}")]) for capital, shares in states]
        moments = [f"20{15 + n}-03-05T10:00:00" for n in range(len(states))]
        data = {**answer()["data"], "資本總額(元)": authorized, "實收資本額(元)": states[-1][0], "董監事名單": states[-1][1], "_change_logs": {
            "實收資本額(元)": [change(m, a[0], b[0]) for m, a, b in zip(moments, states, states[1:]) if a[0] != b[0]],
            "董監事名單": [change(m, a[1], b[1]) for m, a, b in zip(moments, states, states[1:]) if a[1] != b[1]]}}
        return [v["board"][0]["shares"] for v in src.build_versions(data)["versions"]]
    return build


@pytest.mark.parametrize("states, shares", [
    ([(50_000_000, 2_000_000), (50_000_000, 20000001500000), (50_000_000, 1_500_000)], [2_000_000, None, 1_500_000]),   # two in one
    ([(50_000_000, 2_000_000), (50_000_000, 2_000_000_000)], [2_000_000, None]),                      # three zeros too many
    # the capital changed while the wrong number stayed: both versions repeat it
    ([(50_000_000, 2_000_000), (50_000_000, 2_000_000_000), (51_000_000, 2_000_000_000), (51_000_000, 2_000_000)],
     [2_000_000, None, None, 2_000_000]),
    ([(50_000, 5_100), (50_000, 7_480_000), (50_000_000, 5_100)], [5_100, 7_480_000, 5_100]),         # the capital is what was wrong
    ([(50_000_000, 40_000_000), (50_000_000, 90_000_000)], [40_000_000, 90_000_000]),                 # a par value below NT$1
    ([(50_000_000, 900_000_000)], [900_000_000]),                                                     # nothing to compare with
])
def test_a_share_count_that_cannot_be_true_is_blank(boards, states, shares):
    assert boards(states) == shares


@pytest.mark.parametrize("now", ["", "0"])
def test_a_company_without_par_value_has_no_authorized_capital(now):
    data = answer()["data"]
    data["資本總額(元)"] = now
    data["_change_logs"]["資本總額(元)"] = [change(T1, "1,000,000", now)]
    assert [v["authorized_capital"] for v in src.build_versions(data)["versions"]] == [1_000_000, None, None]


def test_an_empty_authorized_capital_that_becomes_zero_is_not_a_change():
    data = answer()["data"]
    data["資本總額(元)"] = "0"
    data["_change_logs"]["資本總額(元)"] = [change(T1, "1,000,000", ""), change(T3, "", "0")]
    built = src.build_versions(data)["versions"]
    assert [v["authorized_capital"] for v in built] == [1_000_000, None, None]
    assert not any("authorized_capital" in v["changed_fields"] for v in built)


def test_a_title_nobody_filled_in_is_missing():
    data = answer()["data"]
    data["董監事名單"] = [seat("虛構甲", "--請選擇--"), seat("虛構乙", ""), seat("虛構丙")]
    assert [s["title"] for s in src.parse_state(data)["board"]] == [None, None, "董事"]


def test_the_order_number_after_the_status_is_dropped():
    assert src.parse_state({"公司狀況": "解散\r\n\t\t (110年01月02日府字第000號)"})["status"] == "解散"


def test_an_address_cut_down_to_the_name_of_a_park_is_not_a_move():
    data = answer()["data"]
    full = "新竹科學園區測試市測試路9號"
    data["公司所在地"] = full
    data["_change_logs"]["公司所在地"] = [change("2017-07-05T00:00:00", full, "新竹科學工業園區"),
                                    change("2020-08-31T00:00:00", "新竹科學工業園區", full)]
    result = src.build_versions(data)["versions"]
    assert {v["address"] for v in result} == {full}
    assert not any("address" in v["changed_fields"] for v in result)


def test_available_dates_never_go_back():
    data = answer()["data"]
    data["_change_logs"]["資本總額(元)"] = [change("2013-01-24T00:00:00", "4,000,000", "5,000,000")]
    dates = [v["available_date"] for v in src.build_versions(data)["versions"]]
    assert dates[:2] == ["2013-02-01", "2013-02-01"] and dates == sorted(dates)


def test_a_log_that_does_not_fit_the_present_state_is_counted():
    data = answer()["data"]
    data["_change_logs"]["公司名稱"].append(change("2021-01-05T00:00:00", "甲公司", "乙公司"))
    assert src.build_versions(data)["chain_breaks"] >= 1


def test_a_company_that_first_appears_later_has_no_older_version():
    name = "後來設立股份有限公司"
    data = {"公司名稱": name, "最後核准變更日期": day(2022, 1, 3), "董監事名單": [seat("虛構甲")],
            "_change_logs": {"公司名稱": [change("2022-02-05T01:00:00", "", name)],
                             "最後核准變更日期": [change("2022-02-05T01:00:00", "", day(2022, 1, 3))]}}
    only, = src.build_versions(data)["versions"]
    assert only["is_first"] and only["available_date"] == "2022-02-05"


@pytest.mark.parametrize("broken", [{"_change_logs": {"公司名稱": [{"old_value": "x"}]}}, {"_change_logs": {"公司名稱": 3}},
                                    {"_change_logs": "x"}, {"實收資本額(元)": "很多"}])
def test_a_changed_layout_is_an_error(broken):
    with pytest.raises(UpstreamFetchError):
        src.build_versions({**answer()["data"], **broken})


def test_an_empty_log_comes_as_a_list():
    only, = src.build_versions({"公司名稱": "測試", "_change_logs": []})["versions"]
    assert only["detected_at"] is None and only["available_date"] is None


def test_history_is_cached_on_disk_without_names(upstream):
    replies, calls = upstream
    replies.append(answer())
    first = asyncio.run(src.get_history("1111"))
    assert asyncio.run(src.get_history("1111")) == first and len(calls) == 1
    assert calls[0][1].endswith(f"/api/show/{TAX_ID}") and calls[0][2] == {"with_changelog": "1"}
    stored, = src.CACHE_DIR.glob("*.gz")
    text = gzip.open(stored, "rt", encoding="utf-8").read()
    assert not any(name in text for name in SECRET_NAMES)
    assert [v["board"] is None for v in first["versions"]] == [False, False, True]     # third: another person, same seats


def test_an_old_cache_is_read_again(upstream, monkeypatch):
    replies, calls = upstream
    replies.extend([answer(), answer()])
    asyncio.run(src.get_history("1111"))
    monkeypatch.setattr(src, "CACHE_TTL", src.timedelta(0))
    asyncio.run(src.get_history("1111"))
    assert len(calls) == 2


@pytest.mark.parametrize("as_of, number", [(date(2013, 2, 1), 1), (date(2014, 2, 21), 1), (date(2014, 3, 5), 2), (date(2025, 1, 1), 3)])
def test_as_of_never_uses_a_version_nobody_could_see(upstream, as_of, number):
    upstream[0].append(answer())
    result = asyncio.run(src.get_as_of("1111", as_of))
    assert result["registration"]["version_no"] == number and result["data_date"] <= as_of.isoformat()
    assert len(result["registration"]["board"]) == (2 if number == 1 else 3)


def test_a_first_version_without_a_date_is_never_returned(upstream):
    changed = answer()
    log = changed["data"]["_change_logs"]
    log["最後核准變更日期"][0]["old_value"] = ""
    log["董監事名單"] = [entry for entry in log["董監事名單"] if entry["db_updated_at"] != log["實收資本額(元)"][0]["db_updated_at"]]
    changed["data"]["董監事名單"] = log["董監事名單"][0]["new_value"]
    upstream[0].append(changed)
    before = asyncio.run(src.get_as_of("1111", date(2014, 3, 4)))
    assert not before["found"] and before["registration"] is None
    second = asyncio.run(src.get_as_of("1111", date(2014, 3, 5)))["registration"]
    assert second["version_no"] == 2 and "board" not in second["changed_fields"] and len(second["board"]) == 3


def test_companies_without_a_registration(upstream):
    replies, calls = upstream
    replies.append(NOT_REGISTERED)
    foreign = asyncio.run(src.get_history("1111"))
    assert not foreign["found"] and foreign["tax_id"] == TAX_ID
    receipt = asyncio.run(src.get_history("9999"))
    assert not receipt["found"] and receipt["tax_id"] is None and len(calls) == 1
    with pytest.raises(LookupError):
        asyncio.run(src.get_history("0001"))


@pytest.mark.parametrize("error", [OpenFunRefused("OpenFun HTTP 429: rate limited"), OpenFunTokenMissing("OPENFUN_TOKEN is not set"),
                                   UpstreamFetchError("OpenFun: HTTP 503")])
def test_a_failure_is_not_an_empty_answer_and_is_not_cached(upstream, error):
    upstream[0].append(error)
    with pytest.raises(type(error)):
        asyncio.run(src.get_history("1111"))
    assert not list(src.CACHE_DIR.glob("*")) if src.CACHE_DIR.exists() else True


def test_unexpected_answer(upstream):
    upstream[0].append(["not an object"])
    with pytest.raises(UpstreamFetchError):
        asyncio.run(src.get_history("1111"))
