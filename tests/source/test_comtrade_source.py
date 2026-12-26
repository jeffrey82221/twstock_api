"""app/comtrade_source.py against a made-up upstream: what is stored, when it was public, quota and key handling."""
import logging
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app import comtrade_source as src
from app.errors import UpstreamFetchError, UpstreamQuotaError
from app.pit import comtrade_available_date
from tests.source.comtrade_data import KEY, small_world

QUOTA = '{"statusCode": 403, "message": "Out of call volume quota. Quota will be replenished in 02:30:00."}'


@pytest.fixture
def up(monkeypatch):
    fake = small_world()
    monkeypatch.setattr(src.httpx, "get", fake.get)
    monkeypatch.setattr(src.time, "sleep", lambda s: None)
    monkeypatch.setenv(src.KEY_NAME, KEY)
    set_day(monkeypatch, "2026-12-26")
    return fake


def set_day(monkeypatch, day):
    moment = datetime.fromisoformat(day + "T12:00:00").replace(tzinfo=timezone(timedelta(hours=8)))
    monkeypatch.setattr(src, "_now", lambda: moment)


def fetch(frequency="M", *args):
    return src.download(src.make_plan(frequency, *args))


def series(reporter, partner, code, flow="M", as_of="2026-12-26", frequency="M", start="202401", end="202402"):
    body = src.get_trade(frequency, reporter, partner, code, flow, date.fromisoformat(as_of), start, end)
    return [(i["period"], i["status"], i["value_usd"]) for i in body["items"]]


# ---------- values, missing and zero ----------
def test_values_and_the_three_kinds_of_missing(up):
    fetch()
    assert series("USA", "TWN", "8542") == [("202401", "reported", 100.0), ("202402", "reported", 200.0)]
    assert series("MEX", "TWN", "8542") == [("202401", "not_listed", None), ("202402", "not_listed", None)]
    # Canada: HS 1992 has no 854231, and nothing at all is out for February
    assert series("CAN", "TWN", "854231") == [("202401", "code_not_in_edition", None), ("202402", "not_reported", None)]
    # a partner nobody expected is kept, and its gaps are "not listed" as well
    assert series("USA", "AFG", "8542")[0][2] == 7.0 and series("USA", "AFG", "8471")[0] == ("202401", "not_listed", None)


def test_a_reported_zero_stays_a_zero(up):
    up.values["M", "202401", 842, "M", 490, "8542"] = 0.0
    fetch()
    assert series("USA", "TWN", "8542")[0] == ("202401", "reported", 0.0)


def test_a_valuation_that_is_not_given_is_null_not_zero(up):
    up.extra = {"cifvalue": 100.0, "fobvalue": 0.0}
    fetch()
    item = src.get_trade("M", "USA", "TWN", "8542", "M", date(2026, 12, 26), "202401", "202401")["items"][0]
    assert (item["cif_usd"], item["fob_usd"]) == (100.0, None)


def test_only_totals_are_requested_and_groups_are_left_out(up):
    fetch()
    data = [p for url, p, _ in up.requests if "/getDa/" not in url]
    assert data and all((p["partner2Code"], p["customsCode"], p["motCode"]) == (0, "C00", 0) for p in data)
    changes = src.get_changes("M", "202401", date(2026, 12, 26))
    assert {d["reporter_code"] for d in changes["datasets"]} == {842, 484, 124}
    keys = [(i["reporter_code"], i["partner_code"], i["flow"], i["commodity"]) for i in changes["items"]]
    assert len(keys) == len(set(keys))


def test_datasets_say_who_did_not_report(up):
    fetch()
    status = {d["reporter_name"]: d["status"] for d in src.get_changes("M", "202402", date(2026, 12, 26))["datasets"]}
    assert status == {"USA": "released", "Mexico": "released", "Canada": "not_reported"}


def test_listed_as_released_but_without_data_is_not_a_zero(up, monkeypatch):
    up.release("M", "202402", 124, "2024-05-01T00:00:00")
    assert fetch()["no_data_returned"] == ["Canada 202402"]
    assert series("CAN", "TWN", "8542")[1] == ("202402", "not_reported", None)
    set_day(monkeypatch, "2026-12-27")
    assert set(src.make_plan("M").needed) == {("202402", 124)}     # asked for again


@pytest.mark.parametrize("extra", [{"motCode": 1000}, {"customsCode": "C04"}, {"partner2Code": 484}, {"primaryValue": None},
                                   {"primaryValue": -1.0}, {"primaryValue": float("inf")}, {"classificationCode": "H1"}])
def test_unexpected_records_stop_the_download_and_nothing_is_stored(up, extra):
    up.extra = extra
    if extra.get("primaryValue") == float("inf"):
        up.extra = {"primaryValue": "1"}                          # JSON has no infinity; text is as wrong
    with pytest.raises(UpstreamFetchError):
        fetch()
    assert src.list_changes()["changes"] == []


def test_an_incomplete_answer_is_an_error(up):
    up.answers = [(200, '{"count": 3, "data": [], "error": ""}')]
    with pytest.raises(UpstreamFetchError, match="incomplete"):
        src.make_plan("M")


def test_a_cut_off_answer_is_split_into_shorter_periods(up, monkeypatch):
    monkeypatch.setattr(src, "MAX_RECORDS", 12)
    fetch()
    assert series("USA", "TWN", "8542") == [("202401", "reported", 100.0), ("202402", "reported", 200.0)]
    monkeypatch.setattr(src, "MAX_RECORDS", 2)
    up.release("M", "202401", 842, "2026-01-01T00:00:00")
    set_day(monkeypatch, "2026-12-27")
    with pytest.raises(UpstreamFetchError, match="more than 2"):
        fetch()


# ---------- point in time ----------
def test_available_the_day_after_the_release(up):
    assert comtrade_available_date(date(2024, 12, 31)) == date(2025, 1, 1)
    fetch()
    assert series("USA", "TWN", "8542", as_of="2024-04-11") == [("202401", "reported", 100.0), ("202402", "not_reported", None)]
    assert series("USA", "TWN", "8542", as_of="2024-04-12")[1] == ("202402", "reported", 200.0)
    with pytest.raises(src.NoData):
        series("USA", "TWN", "8542", as_of="2024-03-10")


def test_a_later_release_is_marked_as_a_revision_nobody_could_see(up):
    up.release("M", "202401", 842, first="2024-03-10T08:00:00", last="2025-06-01T08:00:00")
    fetch()
    body = src.get_trade("M", "USA", "TWN", "8542", "M", date(2026, 12, 26), "202401", "202401")["items"][0]
    assert (str(body["available_date"]), body["available_basis"]) == ("2025-06-02", "official_revision")
    assert body["first_available_date"] == date(2024, 3, 11)
    assert series("USA", "TWN", "8542", as_of="2025-06-01")[0] == ("202401", "not_reported", None)


def test_a_revision_adds_a_version_and_keeps_the_first_value(up, monkeypatch):
    fetch()
    set_day(monkeypatch, "2027-02-10")
    up.release("M", "202401", 842, first="2024-03-10T08:00:00", last="2027-02-01T08:00:00", checksum=2)
    up.values["M", "202401", 842, "M", 490, "8542"] = 111.0
    del up.values["M", "202401", 842, "M", 4, "8542"]
    before = len(up.requests)
    fetch()
    asked = [p for url, p, _ in up.requests[before:] if "/getDa/" not in url]
    assert {p["period"] for p in asked} == {"202401"} and {p["reporterCode"] for p in asked} == {"842"}
    assert series("USA", "TWN", "8542", as_of="2027-02-01")[0][2] == 100.0
    assert series("USA", "TWN", "8542", as_of="2027-02-02")[0][2] == 111.0
    assert series("USA", "AFG", "8542", as_of="2027-02-02")[0] == ("202401", "not_listed", None)     # withdrawn
    items = src.get_changes("M", "202401", date(2027, 2, 10))["items"]
    assert {(i["partner_code"], i["commodity"], i["value_usd"]) for i in items} == {(490, "8542", 111.0), (4, "8542", None)}


def test_a_change_without_a_new_release_time_counts_from_the_day_obtained(up, monkeypatch):
    fetch()
    set_day(monkeypatch, "2027-01-05")
    up.release("M", "202401", 842, "2024-03-10T08:00:00", checksum=9)
    up.values["M", "202401", 842, "M", 490, "8542"] = 123.0
    fetch()
    assert series("USA", "TWN", "8542", as_of="2027-01-04")[0][2] == 100.0
    assert series("USA", "TWN", "8542", as_of="2027-01-05")[0][2] == 123.0


def test_a_withdrawn_dataset_is_marked(up, monkeypatch):
    fetch()
    set_day(monkeypatch, "2027-01-05")
    del up.releases["M", "202402", 484]
    fetch()
    assert [(d["reporter_name"], d["status"]) for d in src.get_changes("M", "202402", date(2027, 1, 5))["datasets"]] == [
        ("Mexico", "not_reported")]
    assert series("MEX", "WLD", "8542", as_of="2027-01-04")[1] == ("202402", "reported", 600.0)
    assert series("MEX", "WLD", "8542", as_of="2027-01-05")[1] == ("202402", "not_reported", None)
    assert src.make_plan("M").chunks == []


def test_one_period_is_stored_at_most_once_a_day(up):
    """A row that Postgres has already read must not grow afterwards."""
    fetch()
    up.release("M", "202401", 842, "2026-12-26T01:00:00", checksum=5)
    plan = src.make_plan("M")
    assert plan.needed == {} and plan.waiting == ["202401"]


def test_impossible_release_dates_are_refused(up):
    up.release("M", "202402", 842, "2024-02-10T00:00:00")          # before the month was over
    with pytest.raises(UpstreamFetchError, match="impossible release dates"):
        src.make_plan("M")


# ---------- download ----------
def test_nothing_new_costs_one_request(up):
    fetch()
    before = len(up.requests)
    plan = src.make_plan("M")
    assert (plan.needed, plan.chunks, plan.requests, len(up.requests) - before) == ({}, [], 0, 1)


def test_a_failed_block_can_be_repeated(up):
    up.release("M", "202501", 842, "2025-03-10T00:00:00")
    up.values["M", "202501", 842, "M", 490, "8542"] = 300.0
    plan = src.make_plan("M")
    plan.chunks = [["202401", "202402"], ["202501"]]
    real, calls = src._download_rows, []

    def second_fails(*args):
        calls.append(1)
        if len(calls) == 2:
            raise UpstreamFetchError("down")
        return real(*args)

    src._download_rows = second_fails
    try:
        with pytest.raises(UpstreamFetchError):
            src.download(plan)
    finally:
        src._download_rows = real
    assert src.list_changes()["last_checked"]["M"] is None
    assert {k[0] for k in src.make_plan("M").needed} == {"202501"}
    fetch()
    assert series("USA", "TWN", "8542", end="202501", start="202501") == [("202501", "reported", 300.0)]
    assert src.list_changes()["last_checked"]["M"] == "2026-12-26"


def test_part_of_the_range_does_not_count_as_checked(up):
    fetch("M", "202401", "202401")
    assert src.list_changes()["last_checked"]["M"] is None


# ---------- quota ----------
def test_a_used_up_quota_stops_and_is_remembered(up):
    up.answers = [(403, QUOTA)]
    with pytest.raises(UpstreamQuotaError, match="151 minutes"):
        src.make_plan("M")
    count = len(up.requests)
    with pytest.raises(UpstreamQuotaError, match="Run again after"):
        src.make_plan("M")
    assert len(up.requests) == count                               # no request while the quota is used up
    assert src.list_changes()["changes"] == []


def test_our_own_daily_limit(up, monkeypatch):
    monkeypatch.setattr(src, "DAILY_LIMIT", 2)
    with pytest.raises(UpstreamQuotaError):
        fetch()
    assert len(up.requests) == 2 and src.requests_left() == 0 and src.list_changes()["changes"] == []


def test_requests_keep_their_distance(up, monkeypatch):
    waits = []
    monkeypatch.setattr(src, "MIN_INTERVAL_S", 1.2)
    monkeypatch.setattr(src.time, "sleep", waits.append)
    monkeypatch.setattr(src.time, "time", lambda: 1000.0)
    for _ in range(3):
        src._take_slot()
    assert [round(w, 1) for w in waits] == [0.0, 1.2, 2.4]


def test_rate_limit_and_server_errors_are_tried_again(up):
    up.answers = [(429, "Rate limit is exceeded. Try again in 1 seconds."), (502, "bad gateway")]
    assert len(src.get_releases("A")) == 1
    up.answers = [(401, "Access denied")]
    count = len(up.requests)
    with pytest.raises(UpstreamFetchError, match="HTTP 401"):
        src.get_releases("A")
    assert len(up.requests) == count + 1


# ---------- key ----------
@pytest.mark.parametrize("answer", [
    (401, f"invalid subscription key {KEY}"), (403, f"{KEY} Out of call volume quota"), (500, f"oops {KEY}"),
    (200, f'{{"error": "bad key {KEY}", "data": [], "count": 0}}'), (200, f"<html>{KEY}</html>"),
    httpx.ConnectError(f"failed with {KEY}")])
def test_the_key_never_shows_up(up, caplog, answer):
    caplog.set_level(logging.DEBUG)
    up.answers = [answer] * src.ATTEMPTS
    with pytest.raises(UpstreamFetchError) as caught:
        src.make_plan("M")
    chain, error = [], caught.value
    while error:
        chain.append(repr(error))
        error = error.__cause__
    url, params, headers = up.requests[0]
    assert KEY not in " ".join(chain) + caplog.text + url + str(params)
    assert headers["Ocp-Apim-Subscription-Key"] == KEY
    assert KEY.encode() not in src._path().read_bytes()


def test_without_a_key(up, monkeypatch):
    fetch()
    monkeypatch.delenv(src.KEY_NAME)
    with pytest.raises(UpstreamFetchError, match="COMTRADE_API_KEY is not set"):
        src.make_plan("M")
    assert series("USA", "TWN", "8542")[0][2] == 100.0             # reading needs no key


def test_the_key_is_read_from_the_env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(f"# note\nOTHER=1\nexport {src.KEY_NAME} = '{KEY}'\n")
    monkeypatch.setattr(src, "_env_files", lambda: [tmp_path / "missing", path])
    assert src.api_key() == KEY
    monkeypatch.setenv(src.KEY_NAME, "from-the-environment")
    assert src.api_key() == "from-the-environment"


# ---------- queries ----------
def test_what_is_not_collected_is_refused(up):
    fetch()
    for args in (("CAN", "MEX", "M"), ("USA", "TWN", "X"), ("USA", "USA", "M"), ("XXX", "TWN", "M")):
        with pytest.raises(src.NotCollected):
            series(args[0], args[1], "8542", flow=args[2])


def test_re_exports_are_part_of_exports(up):
    fetch()
    assert series("MEX", "USA", "847150", flow="X")[0][2] == 200.0 and series("MEX", "USA", "847150", flow="RX")[0][2] == 100.0


def test_taiwan_reports_years_only(up):
    fetch("A")
    body = src.get_trade("A", "TWN", "842", "8542", "X", date(2026, 12, 26))
    assert (body["data_period"], body["value_usd"], body["available_date"]) == ("2023", 5000.5, "2024-10-17")
    fetch("M")
    with pytest.raises(src.NoData):
        series("TWN", "USA", "8542", flow="X")


def test_an_empty_store_says_what_to_do():
    with pytest.raises(src.NotDownloaded, match="comtrade_fetch.py.*COMTRADE_API_KEY"):
        src.list_changes()


def test_periods():
    assert src.period_end("202402") == date(2024, 2, 29) and src.period_end("202412") == date(2024, 12, 31)
    assert src.period_end("2023") == date(2023, 12, 31)
    assert src.period_range("M", "202311", "202402") == ["202311", "202312", "202401", "202402"]
