"""I012: FinMind TaiwanStockDividend is filtered upstream by `date` (the record date, ~5 days
after the ex-dividend date). query_dividend must fetch past as_of so an event whose ex-date is
on/just before as_of is not dropped, while still never returning an event after as_of."""
import asyncio
from datetime import date

from app import service

ROWS = [
    {"date": "2021-07-28", "year": "109年", "CashExDividendTradingDate": "2021-07-22",
     "CashEarningsDistribution": 4.0, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
     "StockStatutorySurplus": 0, "AnnouncementDate": "2021-07-07"},
    {"date": "2022-07-10", "year": "110年", "CashExDividendTradingDate": "2022-07-04",
     "CashEarningsDistribution": 5.2, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
     "StockStatutorySurplus": 0, "AnnouncementDate": "2022-06-08"},
]


def _fake_finmind(calls):
    async def fake(stock_id, start, end):
        calls.append((start, end))
        return [r for r in ROWS if start <= r["date"] <= end]   # FinMind filters on `date`
    return fake


def test_event_on_its_ex_date_is_returned(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "get_dividend", _fake_finmind(calls))
    out = asyncio.run(service.query_dividend("2317", "2022-07-04"))
    assert out["dividend"]["reference_date"] == "2022-07-04"
    assert out["dividend"]["cash_dividend"] == 5.2
    assert calls[0][1] > "2022-07-10"   # window reaches the record date


def test_event_after_as_of_is_not_returned(monkeypatch):
    monkeypatch.setattr(service, "get_dividend", _fake_finmind([]))
    out = asyncio.run(service.query_dividend("2317", "2022-07-03"))
    assert out["dividend"]["reference_date"] == "2021-07-22"


def test_lag_constant_covers_record_date():
    assert service.FINMIND_DIVIDEND_RECORD_LAG_DAYS >= (date(2022, 7, 10) - date(2022, 7, 4)).days


def test_all_zero_rights_issue_row_is_not_a_dividend_event():
    """I024: FinMind lists a capital increase / reduction (year 「不適用」, every amount 0) as a row
    with an ex-rights date; it is not a dividend event (2882 2022-12-05)."""
    rights = {"date": "2022-12-09", "year": "不適用", "StockExDividendTradingDate": "2022-12-05",
              "CashEarningsDistribution": 0, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
              "StockStatutorySurplus": 0, "AnnouncementDate": "2022-11-20"}
    assert service._dividend_row_to_event(rights) is None
    stock_only = dict(rights, year="111年", StockEarningsDistribution=0.5)
    assert service._dividend_row_to_event(stock_only)["stock_dividend"] == 0.5
    assert service._dividend_row_to_event(ROWS[0])["cash_dividend"] == 4.0


HISTORY_ROWS = [
    # 3040 2026-12-17 除息、基準日 12-23：2026-12-20 抓歷史時除息日已過、基準日未到（I047）
    {"date": "2026-12-23", "year": "115年第3季", "CashExDividendTradingDate": "2026-12-17",
     "CashEarningsDistribution": 3.5, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
     "StockStatutorySurplus": 0, "AnnouncementDate": "2026-12-02"},
    {"date": "2025-07-03", "year": "113年", "CashExDividendTradingDate": "2025-06-27",
     "CashEarningsDistribution": 1.0, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
     "StockStatutorySurplus": 0, "AnnouncementDate": "2025-06-12"},
    # 預告：除息日 2027-01-05 還沒到（TWT48U 已公告），歷史不收
    {"date": "2027-01-09", "year": "115年第3季", "CashExDividendTradingDate": "2027-01-05",
     "CashEarningsDistribution": 24.5, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
     "StockStatutorySurplus": 0, "AnnouncementDate": "2026-12-15"},
]


def _fake_history(calls):
    async def fake(stock_id, start, end):
        calls.append((start, end))
        return [r for r in HISTORY_ROWS if start <= r["date"] <= end]   # FinMind filters on `date`
    return fake


def test_history_keeps_event_past_ex_date_before_record_date(monkeypatch):
    """I047: an event whose ex-date has passed but whose record date has not must be in the history."""
    calls = []
    monkeypatch.setattr(service, "get_dividend", _fake_history(calls))
    out = asyncio.run(service.query_dividend_history("3040", today=date(2026, 12, 20)))
    refs = [e["reference_date"] for e in out["events"]]
    assert "2026-12-17" in refs
    assert calls[0][1] > "2026-12-23"   # window reaches the record date


def test_history_drops_announced_future_event(monkeypatch):
    monkeypatch.setattr(service, "get_dividend", _fake_history([]))
    out = asyncio.run(service.query_dividend_history("3040", today=date(2026, 12, 20)))
    refs = [e["reference_date"] for e in out["events"]]
    assert refs == ["2026-12-17", "2025-06-27"]


def test_as_of_after_rights_issue_returns_previous_real_dividend(monkeypatch):
    """I048: /dividend?as_of= must skip a capital-increase row (year 「不適用」, all amounts 0) and return
    the last real dividend (2414: rights issue 2026-11-06, last dividend 2026-07-23)."""
    rows = [
        {"date": "2026-07-29", "year": "114年", "CashExDividendTradingDate": "2026-07-23",
         "CashEarningsDistribution": 1.2, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
         "StockStatutorySurplus": 0, "AnnouncementDate": "2026-07-08"},
        {"date": "2026-11-12", "year": "不適用", "StockExDividendTradingDate": "2026-11-06",
         "CashEarningsDistribution": 0, "CashStatutorySurplus": 0, "StockEarningsDistribution": 0,
         "StockStatutorySurplus": 0, "AnnouncementDate": "2026-10-30"},
    ]

    async def fake(stock_id, start, end):
        return [r for r in rows if start <= r["date"] <= end]

    monkeypatch.setattr(service, "get_dividend", fake)
    out = asyncio.run(service.query_dividend("2414", "2026-12-20"))
    assert out["dividend"]["reference_date"] == "2026-07-23"
    assert out["dividend"]["cash_dividend"] == 1.2
    assert service._pick_dividend(rows[1:], date(2026, 12, 20)) is None


# I060：盈餘配發＋公積配發兩個 float 相加帶出二進位雜訊（3045 2024：3.6251＋0.6749 = 4.300000000000001）。
ROW_3045 = {"date": "2024-07-12", "year": "112年", "CashExDividendTradingDate": "2024-07-08",
            "CashEarningsDistribution": 3.6251, "CashStatutorySurplus": 0.6749,
            "StockEarningsDistribution": 0.0, "StockStatutorySurplus": 0.0,
            "CashDividendPaymentDate": "2024-07-31", "AnnouncementDate": "2024-06-21"}


def test_component_sum_is_rounded_in_history_event():
    assert 3.6251 + 0.6749 != 4.3                      # 前提：直接相加有雜訊
    event = service._dividend_row_to_event(ROW_3045)
    assert event["cash_dividend"] == 4.3
    assert event["stock_dividend"] == 0.0


def test_component_sum_is_rounded_in_point_in_time_pick():
    picked = service._pick_dividend([ROW_3045], date(2024, 7, 8))
    assert picked["cash_dividend"] == 4.3


def test_sum_keeps_eight_decimals_and_treats_missing_as_zero():
    assert service._sum_amounts(1.12345678, None) == 1.12345678
    assert service._sum_amounts(None, None) == 0
