"""臺指 VIX 試算值 on made-up markets: option prices are Black prices of a chosen volatility, so the right answer is
known. No network: `net` (tests/source/test_taifex_free_sources.py) answers the source tests."""
import asyncio
import math
from datetime import date, datetime

import httpx
import pytest

from app import taiwan_vix_estimate as v
from app import taifex_source as tx
from app.errors import UpstreamFetchError
from tests.source.test_taifex_free_sources import DAY, Net, _fm_rows, net  # noqa: F401 - fixture

QUIET = date(2031, 3, 5)            # 203103 settles on 03-19, the pair moves on on 03-17


def _norm(x):
    return (1 + math.erf(x / math.sqrt(2))) / 2


def _chain(vol, days, fwd=10000.0, low=4000, high=20000, step=100, rate=v.RATE):
    t, out = days / 365, {}
    for k in range(low, high + 1, step):
        d1 = (math.log(fwd / k) + vol * vol * t / 2) / (vol * math.sqrt(t))
        d2, df = d1 - vol * math.sqrt(t), math.exp(-rate * t)
        out[float(k)] = {"call": df * (fwd * _norm(d1) - k * _norm(d2)), "put": df * (k * _norm(-d2) - fwd * _norm(-d1))}
    return out


def _market(day, vol=0.2, vol_next=None, months=("203103", "203104", "203105"), **kw):
    return {m: _chain(vol if i == 0 else vol_next or vol, max((v.schedule(m)[0] - day).days, 1), **kw)
            for i, m in enumerate(months)}


# ------------------------------------------------------------------ the formula

@pytest.mark.parametrize("vol", [0.1, 0.2, 0.4])
def test_flat_market_gives_its_own_volatility(vol):
    out = v.estimate(QUIET, _market(QUIET, vol), {"203103": 10000.0, "203104": 10000.0})
    assert out["vix_estimate"] == pytest.approx(vol * 100, rel=0.012) and out["reason"] is None   # 100-point strikes
    assert (out["near"]["contract_month"], out["near"]["days"], out["near"]["final_settlement_date"]) == ("203103", 14, "2031-03-19")
    assert (out["next"]["contract_month"], out["next"]["days"]) == ("203104", 42)
    assert out["near"]["forward_source"] == "tx_close" and out["near"]["strikes"] > 30 and out["strikes_truncated"] is False
    assert not any(k.startswith("_") for k in out["near"])


def test_two_months_are_interpolated_to_30_days_in_total_variance():
    out = v.estimate(QUIET, _market(QUIET, 0.4, 0.2), {})
    expected = 100 * math.sqrt((14 * 0.16 * 12 + 42 * 0.04 * 16) / 28 / 30)
    assert out["vix_estimate"] == pytest.approx(expected, rel=0.005)


@pytest.mark.parametrize("near, far, expected", [((37, 0.16), (65, 0.04), 40), ((30, 0.16), (58, 0.04), 40), ((2, 0.16), (30, 0.04), 20)])
def test_both_months_on_one_side_use_the_closest_alone(near, far, expected):
    assert v.interpolate(near, far) == pytest.approx(expected)


def test_one_point_of_interest_rate_moves_the_result_by_a_fraction_of_a_percent():
    options, futures = _market(QUIET, 0.25), {"203103": 10000.0, "203104": 10000.0}
    low, high = (v.estimate(QUIET, options, futures, rate)["vix_estimate"] for rate in (0.01, 0.02))
    assert 0 < high / low - 1 < 0.002


# ------------------------------------------------------------------ forward

def test_forward_without_a_futures_price_comes_from_parity():
    prices = _chain(0.2, 14, fwd=10040.0)
    fwd, source = v.forward(prices, 14 / 365, None)
    assert source == "put_call_parity" and fwd == pytest.approx(10040, abs=0.01)


def test_futures_at_the_daily_limit_are_not_used():
    fwd, source = v.forward(_chain(0.2, 14), 14 / 365, 10200.0)
    assert source == "put_call_parity_futures_out_of_line" and fwd == pytest.approx(10000, abs=0.01)
    assert v.forward(_chain(0.2, 14), 14 / 365, 10050.0) == (10050.0, "tx_close")


# ------------------------------------------------------------------ months

@pytest.mark.parametrize("day, near", [
    ("2031-03-14", "203103"), ("2031-03-17", "203104"), ("2031-03-19", "203104"),    # Friday, Monday, settlement day
    ("2018-06-14", "201806"), ("2018-06-15", "201807"),                              # Monday 06-18 is a holiday
    ("2026-02-11", "202602"), ("2026-02-23", "202603"),                              # New Year: not before it is over
    ("2005-07-15", "200507"), ("2005-07-19", "200508"),                              # typhoon on 07-18: not foreseen
])
def test_roll_day(day, near):
    months = [f"{y}{m:02d}" for y in (2005, 2018, 2026, 2031) for m in range(1, 13)]
    assert v.pick_months(date.fromisoformat(day), months)[0] == near


def test_settlement_postponed_by_holidays_counts_the_real_days():
    day = date(2026, 2, 10)
    out = v.estimate(day, _market(day, months=("202602", "202603")), {})
    assert out["near"]["final_settlement_date"] == "2026-02-23" and out["near"]["days"] == 13


def test_schedule_is_consistent():
    for month, (final, roll) in v.SCHEDULE.items():
        assert month <= v.SCHEDULE_CHECKED_UNTIL and final >= tx.nominal_final_day(month) and roll <= final
        assert final.weekday() < 5 and roll.weekday() < 5
    assert v.estimate(date(2028, 1, 5), _market(date(2028, 1, 5), months=("202801", "202802")), {})["near"]["schedule_checked"] is False


# ------------------------------------------------------------------ days that cannot be calculated

def _reason(options, futures=None, day=QUIET):
    out = v.estimate(day, options, futures or {})
    assert out["vix_estimate"] is None
    return out["reason"]


def test_market_below_every_listed_strike():
    """2008-10-24 and 10-27: the limit-down market fell below the lowest TXO strike, so there was no put to use."""
    assert "超出有結算價的履約價範圍" in _reason(_market(QUIET, low=10300), {"203103": 10250.0, "203104": 10250.0})


@pytest.mark.parametrize("ends", [{"low": 9400}, {"high": 10600}])
def test_strikes_that_end_early_are_marked(ends):
    """After a fast move the list ends close to the market: 2020-03-19, the days before 2008-10-24."""
    out = v.estimate(QUIET, _market(QUIET, 0.4, **ends), {})
    assert out["strikes_truncated"] is True and max(out["near"]["edge_ratio"], out["next"]["edge_ratio"]) > 0.25
    assert 20 < out["vix_estimate"] < 38                                     # lower than the true 40


def test_missing_months_and_thin_markets():
    options = _market(QUIET)
    assert "不足兩個" in _reason({"203103": options["203103"]})
    assert "次近月 203104 沒有結算價" in _reason({"203103": options["203103"], "203106": options["203104"]})
    assert _reason({**options, "203104": dict(list(options["203104"].items())[:3])}).startswith("203104：")
    assert "無" in _reason({})


# ------------------------------------------------------------------ sources and availability

def _now(day, hour=18):
    return datetime(day.year, day.month, day.day, hour, tzinfo=tx.TAIPEI)


def _finmind_market(monkeypatch, net, days):
    """FinMind answers `days` with a flat 20% market."""
    def rows(dataset, day):
        if dataset == "futures":
            return [{**r, "contract_date": m, "close": 10000.0} for m in ("203103", "203104") for r in _fm_rows(dataset, day)[:1]]
        if dataset != "options":
            return _fm_rows(dataset, day)
        base = _fm_rows(dataset, day)[0]
        return [{**base, "contract_date": m, "strike_price": k, "call_put": side, "settlement_price": round(p, 4)}
                for m, chain in _market(day, months=("203103", "203104")).items() for k, pair in chain.items() for side, p in pair.items()]
    monkeypatch.setattr("tests.source.test_taifex_free_sources._fm_rows", rows)
    for name in net.finmind:
        net.finmind[name] = days


def test_answer_names_its_basis_and_is_never_called_official(net, monkeypatch):
    _finmind_market(monkeypatch, net, [QUIET])
    out = asyncio.run(v.get_estimate(QUIET, 0, _now(date(2031, 6, 2))))
    assert out["vix_estimate"] == pytest.approx(20, rel=0.004) and out["sources"] == {"tx": tx.FINMIND, "txo": tx.FINMIND}
    assert (out["data_date"], out["available_date"], out["is_official"]) == ("2031-03-05", "2031-03-06", False)
    assert "非期交所官方" in out["method"] and len(net.sent) == 2


def test_the_daily_summary_and_the_estimate_share_one_download(net, monkeypatch):
    _finmind_market(monkeypatch, net, [QUIET])
    now = _now(date(2031, 6, 2))
    asyncio.run(v.get_estimate(QUIET, 0, now))
    sent = len(net.sent)
    asyncio.run(tx.day_record("options", QUIET, now.date()))
    asyncio.run(tx.day_record("futures", QUIET, now.date()))
    assert len(net.sent) == sent


def test_today_is_never_served_even_after_the_close(net, monkeypatch):
    yesterday = date(2031, 3, 12)
    _finmind_market(monkeypatch, net, [yesterday, DAY])
    out = asyncio.run(v.get_estimate(DAY, 14, _now(DAY, 23)))
    assert out["data_date"] == yesterday.isoformat() and out["available_date"] <= DAY.isoformat()
    assert asyncio.run(v.get_estimate(DAY, 0, _now(DAY, 23)))["found"] is False


def test_holiday_is_not_found_and_a_late_source_is_an_error(net, monkeypatch):
    _finmind_market(monkeypatch, net, [QUIET])
    assert asyncio.run(v.get_estimate(date(2031, 3, 6), 0, _now(date(2031, 6, 2))))["found"] is False
    net.openapi = {name: httpx.Response(500) for name in net.openapi}
    with pytest.raises(UpstreamFetchError):
        asyncio.run(v.get_estimate(date(2031, 3, 12), 0, _now(date(2031, 3, 13), 1)))


def test_day_without_option_prices_has_a_reason_not_a_number(net, monkeypatch):
    _finmind_market(monkeypatch, net, [QUIET])
    net.finmind["options"] = []
    out = asyncio.run(v.get_estimate(QUIET, 0, _now(date(2031, 6, 2))))
    assert out["found"] and out["vix_estimate"] is None and "不足兩個" in out["reason"]
