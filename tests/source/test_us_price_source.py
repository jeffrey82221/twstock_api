"""app/us_price_source.py with invented prices: what was paid is recovered from Yahoo's adjusted numbers, stored rows never
change because of a later event, and a refusal stops everything."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app import us_price_source as src
from app.errors import UpstreamFetchError
from tests.us_stock_data import ETF, META, SYMBOL, paid, yahoo

ROWS = paid()
DAYS = [r[0] for r in ROWS]
START_REVIEW = date(2020, 1, 1)


def after(rows, day, ratio):
    """The same history, with prices that fall by `ratio` on `day` as they do on a split."""
    return [r if r[0] < day else (r[0], *(round(x / ratio, 2) for x in r[1:5]), r[5]) for r in rows]


def rebuilt(frame, symbol=SYMBOL):
    return src.rebuild(symbol, src.parse_history(frame, symbol)[0])


@pytest.fixture
def events(tmp_path, monkeypatch):
    """Replace the list of known events."""
    def write(*lines):
        path = tmp_path / "events.csv"
        path.write_text("symbol,ex_date,kind,share_ratio,price_ratio,dividend,note\n" + "\n".join(lines) + "\n", encoding="utf-8")
        monkeypatch.setattr(src, "EVENTS_FILE", path)
        src._read_events.cache_clear()
    yield write
    src._read_events.cache_clear()


@pytest.fixture
def clock(monkeypatch):
    def at(text):
        monkeypatch.setattr(src, "_now", lambda: datetime.fromisoformat(text).replace(tzinfo=timezone.utc))
    at("2020-07-01T00:00:00")
    return at


@pytest.fixture
def upstream(monkeypatch, clock):
    frames, asked = {}, []

    def fetch(symbol):
        asked.append(symbol)
        answer = frames[symbol]
        if isinstance(answer, Exception):
            raise answer
        return answer, {**META, "symbol": symbol}
    monkeypatch.setattr(src, "_fetch", fetch)
    fetch.frames, fetch.asked = frames, asked
    return fetch


# ---------- what was paid ----------
@pytest.mark.parametrize("ratio", [4.0, 1.5, 0.1])
def test_split_is_undone_and_adjusted_prices_stay_continuous(ratio):
    day, traded = DAYS[60], after(ROWS, DAYS[60], ratio)
    bars = rebuilt(yahoo(traded, {day: ratio}))
    assert [(b["open"], b["high"], b["low"], b["close"], b["volume"]) for b in bars] == [r[1:] for r in traded]
    assert {b["price_check"] for b in bars} == {"cents"}
    event = bars[60]
    assert (event["split_ratio"], event["event_kind"], event["share_ratio"], event["split_factor"]) == (ratio, "share_split", ratio, ratio)
    assert bars[59]["split_factor"] == 1
    change = event["close"] * event["split_factor"] / bars[59]["close"]
    assert change == pytest.approx(ROWS[60][4] / ROWS[59][4], rel=1e-3)     # no jump of 1/ratio


def test_dividend_is_what_was_paid_and_total_return_reinvests_it():
    split, day = DAYS[60], DAYS[30]
    bars = rebuilt(yahoo(after(ROWS, split, 4), {split: 4.0}, {day: 0.5}))
    assert bars[30]["dividend"] == 0.5                                      # Yahoo says 0.125
    assert bars[29]["total_return_factor"] == 1
    assert bars[30]["total_return_factor"] == pytest.approx(1 / (1 - 0.5 / ROWS[29][4]))
    assert bars[60]["total_return_factor"] == pytest.approx(4 * bars[30]["total_return_factor"])


def test_reverse_split_with_cash_on_the_same_day():
    """The cash was paid for each old share: 10 old shares had 10 x 0.2."""
    day = DAYS[60]
    traded = after(ROWS, day, 0.1)
    bar = rebuilt(yahoo(traded, {day: 0.1}, {day: 0.2}))[60]
    assert bar["dividend"] == pytest.approx(0.2)
    assert bar["total_return_factor"] == pytest.approx(0.1 / (1 - 2 / (ROWS[59][4] * 10)))


def test_spin_off_moves_the_price_and_not_the_share_count(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},spin_off,1,,,made up")
    bar = rebuilt(yahoo(after(ROWS, day, 1.25), {day: 1.25}, {day: 20.0}))[60]
    assert (bar["event_kind"], bar["split_ratio"], bar["share_ratio"]) == ("spin_off", 1.25, 1)
    assert bar["total_return_factor"] == pytest.approx(1.25)                # the value of the spin-off is not counted twice


@pytest.mark.parametrize("applied", [True, False])
def test_spin_off_that_upstream_did_not_apply_to_the_dividends(events, applied):
    """The same cash was paid whether upstream divides the earlier dividends by the spin-off or leaves them."""
    day, split, cash = DAYS[80], DAYS[100], [DAYS[i] for i in (20, 40, 60)]
    events(f"{SYMBOL},{day},spin_off,1,,,made up")
    raw = 0.52 / 2 / (1.324 if applied else 1)
    bars = rebuilt(yahoo(after(after(ROWS, day, 1.324), split, 2.0), {day: 1.324, split: 2.0}, {d: raw * (2.648 if applied else 2) for d in cash}))
    assert [b["dividend"] for b in bars if b["dividend"]] == pytest.approx([0.52] * 3, abs=1e-5)
    assert bars[80]["split_ratio"] == 1.324


def test_stock_dividend_takes_the_listed_ratio(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},stock_dividend,,,,made up")
    bar = rebuilt(yahoo(after(ROWS, day, 1.05), {day: 1.05}))[60]
    assert (bar["event_kind"], bar["share_ratio"]) == ("stock_dividend", 1.05)


def _return(bars, i, factor):
    return bars[i]["close"] * bars[i][factor] / (bars[i - 1]["close"] * bars[i - 1][factor]) - 1


def test_spin_off_listed_as_cash_is_not_called_a_dividend(events):
    day, given = DAYS[60], 40.0
    fallen = [r if r[0] < day else (r[0], *(round(x - given, 2) for x in r[1:5]), r[5]) for r in ROWS]
    events(f"{SYMBOL},{day},spin_off,1,,,made up")
    bars = rebuilt(yahoo(fallen, dividends={day: given}))
    assert (bars[60]["event_kind"], bars[60]["dividend"], bars[60]["split_ratio"], bars[60]["return_status"]) == ("spin_off", given, None, "ok")
    assert abs(_return(bars, 60, "total_return_factor")) < 0.08 and _return(bars, 60, "split_factor") < -0.3


def test_spin_off_as_cash_with_a_reverse_split_on_the_same_day(events):
    """One new share for four old ones, and then a fall by what was given (JCI 2007)."""
    day = DAYS[60]
    moved = [r if r[0] < day else (r[0], *(round(x * 4 - 200, 2) for x in r[1:5]), r[5]) for r in ROWS]
    events(f"{SYMBOL},{day},spin_off,0.25,,,made up")
    bars = rebuilt(yahoo(moved, {day: 0.25}, {day: 50.0}))      # 50 for each old share
    assert (bars[60]["split_ratio"], bars[60]["share_ratio"], bars[60]["return_status"]) == (0.25, 0.25, "ok")
    assert abs(_return(bars, 60, "total_return_factor")) < 0.15 and _return(bars, 60, "split_factor") < -0.3


def test_spin_off_without_a_value_is_marked_and_not_estimated(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},spin_off,1,,,made up")
    bars = rebuilt(yahoo(after(ROWS, day, 1.25)))
    assert [b["return_status"] for b in bars].count("value_missing") == 1 and bars[60]["return_status"] == "value_missing"
    assert bars[60]["total_return_factor"] == bars[59]["total_return_factor"] and bars[60]["dividend"] is None


def test_split_that_yahoo_neither_lists_nor_applies(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},share_split,2,unadjusted,,made up")
    traded = after(ROWS, day, 2)
    bars = rebuilt(yahoo(traded))
    assert [b["close"] for b in bars] == [r[4] for r in traded]     # what was paid stays
    assert (bars[60]["split_ratio"], bars[60]["share_ratio"]) == (2, 2) and abs(_return(bars, 60, "split_factor")) < 0.05


def test_doubtful_dividend_is_kept_and_not_reinvested(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},doubtful_dividend,1,,,made up")
    bar = rebuilt(yahoo(ROWS, dividends={day: 9.0}))[60]
    assert (bar["dividend"], bar["return_status"], bar["total_return_factor"]) == (9.0, "dividend_doubtful", 1.0)


@pytest.mark.parametrize("listed", [{}, {60: 9.0}])
def test_corrected_dividend_replaces_a_wrong_or_missing_amount(events, listed):
    """The amount is what was paid on that day: a later split must not change it."""
    split = DAYS[100]
    events(f"{SYMBOL},{DAYS[60]},corrected_dividend,1,,0.5,made up")
    bars = rebuilt(yahoo(ROWS, splits={split: 2.0}, dividends={DAYS[i]: cash for i, cash in listed.items()}))
    bar = bars[60]
    assert (bar["dividend"], bar["event_kind"], bar["split_ratio"], bar["return_status"]) == (0.5, "corrected_dividend", None, "ok")
    assert bar["total_return_factor"] == pytest.approx(1 / (1 - 0.5 / bars[59]["close"]))


def test_corrected_dividend_counts_from_the_day_it_was_obtained(upstream, clock, events):
    events()
    upstream.frames[SYMBOL] = yahoo(ROWS, dividends={DAYS[60]: 9.0})
    src.download(SYMBOL)
    clock("2020-08-01T00:00:00")
    events(f"{SYMBOL},{DAYS[60]},corrected_dividend,1,,0.5,made up")
    assert src.download(SYMBOL) == len(ROWS) - 60          # that day and every later total return factor
    items = src.get_update(SYMBOL, date(2020, 8, 1))["items"]
    assert (items[0]["dividend"], items[0]["change_type"], items[0]["available_date"]) == (0.5, "revised", "2020-08-01")


def _filler(rows, first, last, price):
    return [(r[0], price, price, price, price, 0) if first <= i < last else r for i, r in enumerate(rows)]


def test_long_stretch_without_trades_is_left_out(upstream):
    upstream.frames[SYMBOL] = yahoo(_filler(ROWS, 0, 40, 9.0), dividends={DAYS[10]: 5.0})
    src.download(SYMBOL)
    body = src.get_prices(SYMBOL, date(2020, 7, 1), 500)
    assert body["count"] == len(ROWS) - 40 and body["coverage"]["first_date"] == DAYS[40].isoformat()
    assert body["coverage"]["excluded_ranges"] == [{"first_date": DAYS[0].isoformat(), "last_date": DAYS[39].isoformat()}]
    assert body["items"][-1]["total_return_factor"] == 1            # the dividend before the first real day does not count


def test_event_inside_a_stretch_without_trades_moves_to_the_next_day():
    split = DAYS[50]
    rows = _filler(after(ROWS, split, 2), 45, 70, 50.0)
    kept, ranges = src.drop_placeholders(src.parse_history(yahoo(rows, {split: 2.0}, {DAYS[55]: 0.4}), SYMBOL)[0])
    assert ranges == [[DAYS[45].isoformat(), DAYS[69].isoformat()]] and [r["day"] for r in kept[44:46]] == [DAYS[44], DAYS[70]]
    assert (kept[45]["split"], kept[45]["dividend"]) == (2.0, 0.4)


def test_short_stretch_without_trades_stays():
    kept, ranges = src.drop_placeholders(src.parse_history(yahoo(_filler(ROWS, 30, 30 + src.PLACEHOLDER_DAYS - 1, 80.0)), SYMBOL)[0])
    assert len(kept) == len(ROWS) and not ranges


def test_review_lists_a_missing_event_and_not_a_market_fall(upstream, events):
    fall, market, cash = DAYS[60], DAYS[80], DAYS[100]
    events()
    upstream.frames[SYMBOL] = yahoo(after(after(ROWS, fall, 1.25), market, 1.25), dividends={cash: 9.0})
    other = paid(price=300, seed=2)
    for etf in src.ETFS[:3]:                                    # they fall on `market` only
        upstream.frames[etf] = yahoo(after(other, market, 1.25))
    for symbol in upstream.frames:
        src.download(symbol)
    found = [(x["symbol"], x["trade_date"], x["reason"]) for x in src.review(START_REVIEW)]
    assert found == [(SYMBOL, fall.isoformat(), "fall"), (SYMBOL, cash.isoformat(), "distribution")]
    assert [x["reason"] for x in src.review(fall)] == ["distribution"]      # falls only after the day given
    events(f"{SYMBOL},{fall},spin_off,1,,,made up", f"{SYMBOL},{cash},special_dividend,1,,,made up")
    src.download(SYMBOL)
    assert src.review(START_REVIEW) == []


def _quarters(skip=()):
    rows = paid(count=760)
    days = [rows[i][0] for i in range(20, 760, 63)]
    return rows, days, {d: 0.5 for i, d in enumerate(days) if i not in skip}


@pytest.mark.parametrize("skip, found", [((), []), ((7,), [8]), ((10, 11), [-1])])
def test_review_lists_a_quarter_without_a_dividend(upstream, clock, events, skip, found):
    """A missing one is seen on the day of the next one, or at the end of the history."""
    clock("2024-01-01T00:00:00")
    events()
    rows, days, cash = _quarters(skip)
    upstream.frames[SYMBOL] = yahoo(rows, dividends=cash)
    src.download(SYMBOL)
    late = [x["trade_date"] for x in src.review(START_REVIEW) if x["reason"] == "cash_late"]
    assert late == [(rows[-1][0] if i == -1 else days[i]).isoformat() for i in found]
    assert not [x for x in src.review(rows[-1][0]) if x["reason"] == "cash_late"]


def test_odd_ratio_that_nobody_classified_is_reported():
    day = DAYS[60]
    bar = rebuilt(yahoo(after(ROWS, day, 1.037), {day: 1.037}))[60]
    assert (bar["event_kind"], bar["share_ratio"]) == ("unclassified", None)


def test_adjustment_that_yahoo_does_not_list_is_found_from_whole_cents(events):
    day = DAYS[60]
    events(f"{SYMBOL},{day},stock_dividend,1.1,fit,,made up")
    traded = after(ROWS, day, 1.1)
    bars = rebuilt(yahoo(traded, hidden={day: 1.1}))
    assert bars[60]["split_ratio"] == pytest.approx(1.1, abs=1e-4)
    assert [b["close"] for b in bars] == pytest.approx([r[4] for r in traded], abs=0.011)


def test_unknown_adjustment_is_marked_and_not_hidden():
    bars = rebuilt(yahoo(ROWS, hidden={DAYS[60]: 1.0937}))
    assert {b["price_check"] for b in bars} == {"failed"}


def test_listed_event_that_the_prices_do_not_have():
    day, traded = DAYS[60], after(ROWS, DAYS[60], 1.25)
    bars = rebuilt(yahoo(traded, {day: 1.25}, unapplied={day}))
    assert [b["close"] for b in bars] == [r[4] for r in traded]
    assert bars[60]["split_ratio"] == 1.25


def test_prices_before_2001_cannot_be_tested():
    assert {b["price_check"] for b in rebuilt(yahoo(paid(date(1990, 1, 2))))} == {"not_testable"}


# ---------- what the upstream may give ----------
def test_day_without_a_price_is_listed_and_its_split_moves_to_the_next_day():
    day = DAYS[60]
    frame = yahoo(after(ROWS, day, 2), {day: 2.0})
    frame.iloc[60, frame.columns.get_loc("Close")] = float("nan")
    rows, incomplete = src.parse_history(frame, SYMBOL)
    assert incomplete == [day.isoformat()] and len(rows) == len(ROWS) - 1
    bars = src.rebuild(SYMBOL, rows)
    assert bars[59]["close"] == ROWS[59][4] and bars[60]["split_ratio"] == 2


def test_running_day_is_left_out(clock):
    clock(f"{DAYS[-1]}T18:00:00")                                            # early afternoon in New York
    assert src.parse_history(yahoo(ROWS), SYMBOL)[0][-1]["day"] == DAYS[-2]
    clock(f"{DAYS[-1] + timedelta(days=1)}T00:30:00")                        # the same evening
    assert src.parse_history(yahoo(ROWS), SYMBOL)[0][-1]["day"] == DAYS[-1]


def _broken(column, value):
    frame = yahoo(ROWS)
    frame.iloc[5, frame.columns.get_loc(column)] = value
    return frame


@pytest.mark.parametrize("frame, text", [
    (yahoo(ROWS).drop(columns="Stock Splits"), "columns are missing"),
    (yahoo(ROWS).iloc[:0], "no complete day"),
    (yahoo(ROWS).iloc[::-1], "not in order"),
    (_broken("Close", -1.0), "impossible"),
    (_broken("Volume", -5.0), "impossible"),
    (_broken("Low", 1e6), "impossible"),
])
def test_unusable_answers_are_errors(frame, text):
    with pytest.raises(UpstreamFetchError, match=text):
        src.parse_history(frame, SYMBOL)


@pytest.mark.parametrize("meta", [{"currency": "CAD"}, {"symbol": "OTHER"}, {"currency": None}])
def test_another_listing_is_refused(meta, monkeypatch, clock):
    monkeypatch.setattr(src, "_fetch", lambda symbol: (yahoo(ROWS), {**META, **meta}))
    with pytest.raises(UpstreamFetchError, match="US listing"):
        src.download(SYMBOL)
    assert src.list_updates()["count"] == 0


# ---------- store and point in time ----------
def test_later_split_does_not_change_stored_rows(upstream, clock):
    """The prices Yahoo gives for the past are all different after a split; ours are not."""
    split = DAYS[100]
    clock(f"{DAYS[80]}T23:30:00")
    upstream.frames[SYMBOL] = yahoo(ROWS[:80])
    assert src.download(SYMBOL) == 80
    clock("2020-07-01T00:00:00")
    upstream.frames[SYMBOL] = yahoo(after(ROWS, split, 4), {split: 4.0})
    assert src.download(SYMBOL) == len(ROWS) - 80
    assert src.download(SYMBOL) == 0

    before, later = src.get_prices(SYMBOL, split, 1), src.get_prices(SYMBOL, split + timedelta(days=1), 2)
    assert before["items"][0]["split_adjusted_close"] == before["items"][0]["close"] == ROWS[99][4]     # the split was not known yet
    assert [i["close"] for i in later["items"]] == [round(ROWS[100][4] / 4, 2), ROWS[99][4]]
    assert later["items"][1]["split_adjusted_close"] == pytest.approx(ROWS[99][4] / 4)


def test_a_day_counts_from_the_next_day_in_taipei(upstream):
    upstream.frames[SYMBOL] = yahoo(ROWS)
    src.download(SYMBOL)
    assert src.get_prices(SYMBOL, DAYS[50])["data_date"] == DAYS[49].isoformat()
    row = src.get_prices(SYMBOL, DAYS[50] + timedelta(days=1), 1)["items"][0]
    assert (row["trade_date"], row["available_date"], row["available_basis"]) == (
        DAYS[50].isoformat(), (DAYS[50] + timedelta(days=1)).isoformat(), "us_close")
    with pytest.raises(src.NoData, match="history starts"):
        src.get_prices(SYMBOL, DAYS[0])


def test_correction_counts_from_the_day_it_was_obtained(upstream, clock):
    upstream.frames[SYMBOL] = yahoo(ROWS)
    src.download(SYMBOL)
    clock("2020-08-01T00:00:00")
    corrected = [*ROWS[:10], (*ROWS[10][:4], ROWS[10][4] - 0.05, ROWS[10][5]), *ROWS[11:]]
    upstream.frames[SYMBOL] = yahoo(corrected)
    assert src.download(SYMBOL) == 1
    row = src.get_update(SYMBOL, date(2020, 8, 1))["items"][0]
    assert (row["change_type"], row["available_date"], row["available_basis"]) == ("revised", "2020-08-01", "obtained")
    close = lambda day: src.get_prices(SYMBOL, day, 200)["items"][-11]["close"]  # noqa: E731
    assert (close(date(2020, 7, 31)), close(date(2020, 8, 1))) == (ROWS[10][4], round(ROWS[10][4] - 0.05, 2))


def test_history_that_upstream_dropped_stays_here(upstream, clock):
    upstream.frames[SYMBOL] = yahoo(ROWS)
    src.download(SYMBOL)
    clock("2020-08-01T00:00:00")
    upstream.frames[SYMBOL] = yahoo(ROWS[-1:])
    assert src.download(SYMBOL) == 0
    coverage = src.get_prices(SYMBOL, date(2020, 8, 1))["coverage"]
    assert (coverage["day_count"], coverage["status"]) == (len(ROWS), "ok")


def test_short_history_is_marked(upstream):
    upstream.frames[ETF] = yahoo(ROWS[:1])
    src.download(ETF)
    assert src.get_update(ETF, date(2020, 7, 1))["coverage"][0]["status"] == "short_history"
    assert SYMBOL in src.list_updates()["not_downloaded"] and ETF not in src.list_updates()["not_downloaded"]


# ---------- refusals ----------
class YFRateLimitError(Exception):
    pass


@pytest.mark.parametrize("error", [YFRateLimitError("slow down"), RuntimeError("HTTP Error 403: Forbidden"), RuntimeError("429 Too Many Requests")])
def test_refusal_stops_everything_until_a_person_clears_it(upstream, error):
    names = src.symbols()[:3]
    upstream.frames.update({names[0]: yahoo(ROWS), names[1]: error})
    with pytest.raises(src.YahooRefused):
        src.download_all(names, lambda s: None)
    assert upstream.asked == names[:2]
    with pytest.raises(src.YahooRefused, match="earlier"):
        src.download(names[2])
    assert upstream.asked == names[:2]                                       # not asked again
    src.clear_block()
    upstream.frames[names[2]] = yahoo(ROWS)
    assert src.download(names[2]) == len(ROWS)


def test_failures_in_a_row_stop_and_single_ones_are_reported(upstream):
    names, slept = src.symbols()[:6], []
    upstream.frames.update({n: RuntimeError("timeout") for n in names})
    upstream.frames[names[1]] = yahoo(ROWS)
    with pytest.raises(src.YahooRefused, match="3 failures in a row"):
        src.download_all(names, slept.append)
    assert upstream.asked == names[:5]                                       # 1 failed, 1 fine, 3 failed
    assert slept == [src.PAUSE_S] * 4
    src.clear_block()
    result = src.download_all(names[:2], slept.append)
    assert result == {"changed": 0, "failed": [names[0]]}


def test_only_the_list_is_downloaded(upstream):
    with pytest.raises(ValueError):
        src.download("NOTINLIST")
    assert upstream.asked == []


def test_event_file_is_complete():
    names, seen = set(src.symbols()), set()
    kinds = {"share_split", "stock_dividend", "spin_off", "recapitalization", "different_security", "share_issue",
             "special_dividend", "doubtful_dividend", "corrected_dividend"}
    for symbol, found in src._read_events(src.EVENTS_FILE, 0).items():
        assert symbol in names, symbol
        for day, event in found.items():
            assert event.kind in kinds and (symbol, day) not in seen
            assert (event.kind == "corrected_dividend") == (event.dividend is not None) and (event.dividend is None or event.dividend > 0)
            assert event.kind != "spin_off" or event.share_ratio is not None    # 1, or a reverse split on the same day (MSI 2011)
            seen.add((symbol, day))
    assert len(seen) > 100
