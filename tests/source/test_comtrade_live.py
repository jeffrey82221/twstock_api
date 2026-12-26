"""The live UN Comtrade tests against a made-up upstream: what passes, fails or is not verified, and that a failure
shows no data. Every number here is invented."""
import importlib.util
from pathlib import Path

import httpx
import pytest

from app import comtrade_source as src
from tests import comtrade_live as live
from tests.source.comtrade_data import KEY, FakeUpstream
from tests.upstream_block import NOT_VERIFIED

Skipped, Failed = pytest.skip.Exception, pytest.fail.Exception
QUOTA = '{"statusCode": 403, "message": "Out of call volume quota. Quota will be replenished in 02:30:00."}'
MARK = 7777777777.0                                    # every value contains these digits


def annual_world() -> FakeUpstream:
    up = FakeUpstream()
    amount = {"TOTAL": MARK * 1000, **{c: MARK * (10 if len(c) == 4 else 1) for c in src.COMMODITIES if c != "TOTAL"}}
    for reporter in (src.TAIWAN, src.USA, live.MEXICO):
        up.release("A", live.YEAR, reporter, "2023-06-01T00:00:00")
        flow = "X" if reporter == src.TAIWAN else "M"
        partners = [src.USA, *range(1, 90)] if reporter == src.TAIWAN else [src.TAIWAN]
        for code, usd in amount.items():
            up.values["A", live.YEAR, reporter, flow, src.WORLD, code] = usd * 100
            for partner in partners:
                up.values["A", live.YEAR, reporter, flow, partner, code] = usd
    return up


@pytest.fixture
def up(monkeypatch):
    fake = annual_world()
    monkeypatch.setattr(src.httpx, "get", fake.get)
    monkeypatch.setattr(src.time, "sleep", lambda s: None)
    monkeypatch.setenv(src.KEY_NAME, KEY)
    return fake


@pytest.fixture
def contract(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / "upstream" / "test_upstream_contracts.py"
    spec = importlib.util.spec_from_file_location("live_contracts", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    notes = []

    def run():
        module.test_comtrade_contract(tmp_path / "live", monkeypatch, lambda name, value: notes.append(value))
        return notes
    return run


def test_a_correct_answer_passes_with_five_requests(up, contract):
    notes = contract()
    assert len(up.requests) == 5 and "5 requests" in notes[0] and "7777" not in notes[0]


def test_no_key_is_not_verified(up, contract, monkeypatch):
    monkeypatch.delenv(src.KEY_NAME)
    monkeypatch.setattr(src, "_env_files", lambda: [])
    with pytest.raises(Skipped, match=NOT_VERIFIED):
        contract()
    assert up.requests == []


def test_only_the_daily_quota_is_not_verified(up, contract):
    up.answers = [(403, QUOTA)]
    with pytest.raises(Skipped, match=f"{NOT_VERIFIED}.*quota"):
        contract()
    assert len(up.requests) == 1


@pytest.mark.parametrize("answers, message", [
    ([(401, "Access denied due to invalid subscription key.")], "HTTP 401"),
    ([(403, "Forbidden")], "HTTP 403"),
    ([(403, "Quota exceeded for this product")], "HTTP 403"),
    ([(429, "Rate limit is exceeded. Try again in 1 seconds.")] * 3, "HTTP 429"),
    ([(429, QUOTA)], "HTTP 429"),
    ([(503, "down 7777777777")] * 3, "HTTP 503"),
    ([httpx.ReadTimeout("slow")] * 3, "UpstreamFetchError"),
    ([(200, "<html>7777777777</html>")] * 3, "UpstreamFetchError"),
    ([(200, '{"count": 1, "error": "", "data": [{"period": 2022, "x": 7777777777}]}')], "KeyError"),
])
def test_every_other_answer_fails_without_quoting_it(up, contract, caplog, answers, message):
    up.answers = answers
    with pytest.raises(Failed, match=message) as caught:
        contract()
    assert "comtrade_source.py:" in str(caught.value) and caught.value.pytrace is False
    assert "7777" not in str(caught.value) + caplog.text and KEY not in str(caught.value) + caplog.text
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def _change(up, reporter, flow, partner, code, factor):
    up.values["A", live.YEAR, reporter, flow, partner, code] *= factor


@pytest.mark.parametrize("damage, message", [
    (lambda up: _change(up, src.TAIWAN, "X", 5, "8542", 10_000), "above the world total"),
    (lambda up: _change(up, src.TAIWAN, "X", 5, "TOTAL", 0.001), "headings above the total"),
    (lambda up: _change(up, src.TAIWAN, "X", 5, "854231", 11), "above their heading"),
    (lambda up: up.values.update({("A", live.YEAR, live.MEXICO, "RX", 0, "8542"): MARK}), "re-exports"),
    (lambda up: _change(up, src.TAIWAN, "X", 5, "8542", -1), "_download_rows"),
    (lambda up: up.values.pop(("A", live.YEAR, src.TAIWAN, "X", src.USA, "8542")), "missing or far too small"),
    (lambda up: up.releases.pop(("A", live.YEAR, live.MEXICO)), "2 of 3 datasets"),
    (lambda up: [up.values.pop(k) for k in list(up.values) if k[2] == live.MEXICO], "1 listed datasets"),
    (lambda up: [up.values.pop(k) for k in list(up.values) if k[4] in range(1, 90)], "only .* values"),
])
def test_wrong_data_fails_without_showing_it(up, contract, damage, message):
    damage(up)
    with pytest.raises(Failed, match=message) as caught:
        contract()
    assert "7777" not in str(caught.value) and caught.value.pytrace is False


def test_a_run_cannot_use_more_requests_than_its_limit(up, contract, monkeypatch):
    monkeypatch.setitem(live.MAX_REQUESTS, "contract", 2)
    with pytest.raises(Failed, match="UpstreamQuotaError"):       # our own limit is a failure, not "not verified"
        contract()
    assert len(up.requests) == 2


# ---------- views ----------
def test_views_need_three_requests_and_every_row(up, tmp_path, monkeypatch):
    assert live.fetch_small(tmp_path, monkeypatch, frozenset({src.TAIWAN}), live.MAX_REQUESTS["views"]) == 3 == len(up.requests)
    expected = live.expected_counts(tmp_path)
    changes = src.get_changes("A", live.YEAR, src.taipei_today())
    assert expected["comtrade_dataset"] == (len(changes["datasets"]), 1)
    assert expected["comtrade_trade"][0] == len(changes["items"]) > expected["comtrade_trade"][1] > 0
    for view, counts in expected.items():
        assert live.check_view(lambda sql: counts, view, expected) == counts
        with pytest.raises(Failed, match=view):
            live.check_view(lambda sql: (counts[0], counts[1] - 1), view, expected)


def test_a_database_error_does_not_quote_the_row():
    def broken(sql):
        raise ValueError('invalid input syntax: "7777777777"')
    with pytest.raises(Failed, match="ValueError") as caught:
        live.check_view(broken, "comtrade_trade", {})
    assert "7777" not in str(caught.value)
