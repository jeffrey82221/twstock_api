"""app/sec_edgar_source.py: periods, concepts, versions, point in time, updates. Made-up data; nothing is sent."""
import asyncio
import copy
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app import pit, sec_client
from app import sec_edgar_source as src
from app.errors import UpstreamFetchError
from tests.source import sec_data as d

D = date.fromisoformat


class Upstream:
    def __init__(self):
        self.now = datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8)))
        self.submissions = d.submissions(d.FILINGS)
        self.facts = d.company_facts(Revenues=copy.deepcopy(d.REVENUE))
        self.calls = []

    async def fetch_json(self, url, **kwargs):
        self.calls.append(url)
        if url == src.TICKERS_URL:
            return {"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "Example", "EXDV", "Nasdaq"]]}
        answer = self.facts if url.startswith(src.FACTS_URL) else self.submissions
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


@pytest.fixture
def upstream(monkeypatch):
    fake = Upstream()
    monkeypatch.setattr(src, "index_companies", tuple)
    src.companies.cache_clear()
    monkeypatch.setattr(sec_client, "fetch_json", fake.fetch_json)
    monkeypatch.setattr(src, "_now", lambda: fake.now)
    return fake


def get(as_of="2026-12-26", company="EXDV", **kwargs):
    return asyncio.run(src.get_financials(company, D(as_of), **kwargs))["items"]


def rows(items, *fields):
    return [tuple(i[f] for f in fields) for i in items]


# ---------- fiscal years ----------
A = [d.accession(n) for n in range(20, 26)]


def _build(filings, facts):
    known = {f[0]: {"accession_number": f[0], "form": f[1], "filing_date": f[2], "report_date": f[3], "available_at": f[2],
                    "available_date": f[2], "available_basis": "acceptance"} for f in filings}
    stored = {"us-gaap:" + name: {"USD": [[*r[:4], known[r[3]]["filing_date"], known[r[3]]["form"]] for r in found]} for name, found in facts.items()}
    return src.build_versions(stored, list(known.values()))


def test_twelve_months_of_a_10q_are_not_a_fiscal_year():
    """I073: Amazon gives its trailing twelve months in every 10-Q."""
    items = _build([(A[0], "10-Q", "2025-05-01", "2025-03-31"), (A[1], "10-Q", "2025-08-01", "2025-06-30")], {"NetIncomeLoss": [
        ("2025-01-01", "2025-03-31", 10, A[0]), ("2024-04-01", "2025-03-31", 50, A[0]), ("2023-04-01", "2024-03-31", 40, A[0]),
        ("2024-01-01", "2024-03-31", 9, A[0]), ("2025-04-01", "2025-06-30", 12, A[1]), ("2025-01-01", "2025-06-30", 22, A[1]),
        ("2024-07-01", "2025-06-30", 55, A[1])]})
    twelve = [r for r in items if r["value"] in (40, 50, 55)]
    assert {r["period_type"] for r in twelve} == {"trailing_12m"} and {r["calendar_period"] for r in twelve} == {None}
    assert rows([r for r in items if r["value"] == 12], "fiscal_year_start", "fiscal_quarter") == [("2025-01-01", 2)]


def test_the_last_fiscal_year_in_a_10q_stays_a_year():
    items = _build([(A[0], "10-Q", "2025-05-01", "2025-03-31")],
                   {"NetIncomeLoss": [("2025-01-01", "2025-03-31", 10, A[0]), ("2024-01-01", "2024-12-31", 50, A[0])]})
    assert rows([r for r in items if r["value"] == 50], "period_type", "calendar_period") == [("annual", "2024")]


def test_a_year_of_another_company_in_a_10q_does_not_move_the_fiscal_year():
    """I073: Emerson (year from October) gave a calendar year of a company it bought."""
    items = _build([(A[0], "10-K", "2024-11-10", "2024-09-30"), (A[1], "10-Q", "2025-08-01", "2025-06-30")], {"NetIncomeLoss": [
        ("2023-10-01", "2024-09-30", 70, A[0]), ("2024-01-01", "2024-12-31", 5, A[1]), ("2025-04-01", "2025-06-30", 20, A[1])]})
    assert rows([r for r in items if r["value"] == 20], "fiscal_year_start", "fiscal_quarter") == [("2024-10-01", 3)]


def test_a_10k_on_less_than_a_year_ends_the_fiscal_year():
    """I073: Wolfspeed counted from the end of its bankruptcy."""
    items = _build([(A[0], "10-K", "2025-08-20", "2025-06-30"), (A[1], "10-K", "2026-08-20", "2026-06-30"),
                    (A[2], "10-Q", "2026-11-05", "2026-09-30")], {"NetIncomeLoss": [
        ("2024-07-01", "2025-06-30", 1, A[0]), ("2025-10-01", "2026-06-30", 2, A[1]), ("2026-07-01", "2026-09-30", 3, A[2])]})
    assert rows([r for r in items if r["value"] == 3], "fiscal_year_start", "fiscal_quarter") == [("2026-07-01", 1)]


# ---------- availability ----------
@pytest.mark.parametrize("accepted, filed, available, basis", [
    ("2026-12-09T21:41:29+00:00", "2026-12-09", "2026-12-10T05:41:29", "acceptance"),     # winter: UTC-5
    ("2026-08-26T20:36:00+00:00", "2026-08-26", "2026-08-27T04:36:00", "acceptance"),     # summer: UTC-4
    ("2026-11-03T13:05:15+00:00", "2026-11-03", "2026-11-03T21:05:15", "acceptance"),     # before the US opens
    ("2026-12-10T01:30:00+00:00", "2026-12-10", "2026-12-10T19:00:00", "dissemination"),  # 20:30 on the 9th in the US
    ("2026-06-05T22:30:00+00:00", "2026-06-08", "2026-06-08T18:00:00", "dissemination"),  # Friday evening
    ("2026-06-09T20:00:00+00:00", "2026-06-08", "2026-06-10T04:00:00", "acceptance"),     # filing date set back
    (None, "2026-12-09", "2026-12-10T11:00:00", "filing_date")])
def test_sec_available_at(accepted, filed, available, basis):
    moment, got = pit.sec_available_at(accepted and datetime.fromisoformat(accepted), D(filed))
    assert (moment.replace(tzinfo=None).isoformat(), got) == (available, basis)


# ---------- periods ----------
@pytest.mark.parametrize("start, end, kind, calendar", [
    ("2025-07-28", "2025-10-26", "quarter", "2025Q3"), ("2025-01-01", "2025-03-31", "quarter", "2025Q1"),
    ("2024-12-29", "2025-03-29", "quarter", "2025Q1"), ("2025-09-01", "2025-11-23", "quarter", "2025Q4"),   # 12 weeks
    ("2025-05-12", "2025-08-31", "quarter", "2025Q3"), ("2025-01-27", "2025-07-27", "ytd_6m", None),        # 16 weeks
    ("2025-01-27", "2025-10-26", "ytd_9m", None), ("2025-09-01", "2026-05-10", "ytd_9m", None),
    ("2025-01-27", "2026-01-25", "annual", "2025"), ("2022-01-31", "2023-02-05", "annual", "2022"),         # 53 weeks
    ("2025-01-01", "2025-01-31", "other", None), ("2020-01-01", "2024-12-31", "other", None),
    (None, "2025-09-30", "instant", "2025Q3"), (None, "2026-01-25", "instant", "2025Q4"), (None, "2025-12-27", "instant", "2025Q4")])
def test_period_type_and_calendar_period(start, end, kind, calendar):
    first = start and D(start)
    assert src.period_type(first, D(end)) == kind and src.calendar_period(first, D(end), kind) == calendar


@pytest.mark.parametrize("end, expected", [
    ("2018-12-31", ("2018-01-01", 4)),      # the filing also has a year that starts on 2018-12-30
    ("2018-12-30", ("2018-01-01", 4)), ("2019-03-31", ("2018-12-30", 1)), ("2019-03-19", ("2018-12-30", 1)),   # 80 days
    ("2018-01-02", (None, None)), ("2017-12-31", (None, None))])          # no year known that began a quarter before
def test_a_year_that_starts_days_before_the_period_end_is_the_next_one(end, expected):
    assert src._fiscal({D("2018-01-01"), D("2018-12-30")}, D(end)) == expected


def test_upstream_fy_and_fp_are_never_used(upstream):
    assert "1999" not in json.dumps(get(), default=str)          # every made-up fact says fy 1999, fp FY


def test_quarters_and_the_derived_fourth(upstream):
    items = get(metrics=["revenue"], period_types=["quarter"])
    assert rows(items, "period_start", "period_end", "fiscal_quarter", "value", "is_derived", "derivation") == [
        ("2026-01-26", "2026-04-26", 1, 250, False, None), ("2025-10-27", "2026-01-25", 4, 210, True, "FY - 9M"),
        ("2025-07-28", "2025-10-26", 3, 160, False, None), ("2025-04-28", "2025-07-27", 2, 130, False, None),
        (d.S, "2025-04-27", None, 100, False, None)]           # the very first report: the year is not known yet
    fourth = items[1]
    assert (fourth["derived_from_accession"], fourth["accession_number"]) == (d.Q3, d.FY)
    assert fourth["available_at"] == "2026-02-26T05:30:00" and fourth["fiscal_year_start"] == d.S


def test_cash_flow_quarters_come_from_cumulative_values(upstream):
    upstream.facts = d.company_facts(NetCashProvidedByUsedInOperatingActivities=[
        d.fact(d.S, "2025-04-27", -5, d.Q1, "2025-05-28"), d.fact(d.S, "2025-07-27", 20, d.Q2, "2025-08-27"),
        d.fact(d.S, "2025-10-26", 20, d.Q3, "2025-11-19")])
    assert rows(get(period_types=["quarter"]), "value", "derivation") == [(0, "9M - 6M"), (25, "6M - 3M"), (-5, None)]


def test_nothing_is_derived_for_eps_or_across_concepts(upstream):
    nine, year = (d.S, "2025-10-26"), (d.S, "2026-01-25")
    upstream.facts = d.company_facts(
        EarningsPerShareDiluted__USD_shares=[d.fact(*nine, 3, d.Q3, "2025-11-19"), d.fact(*year, 5, d.FY, "2026-02-25")],
        CostOfRevenue=[d.fact(*nine, 30, d.Q3, "2025-11-19")], CostOfGoodsSold=[d.fact(*year, 50, d.FY, "2026-02-25")])
    items = get()
    assert len(items) == 4 and not any(i["is_derived"] for i in items)


def test_a_quarter_is_derived_when_the_year_is_also_given_under_the_earlier_concept(upstream):
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    year = [d.fact(d.S, "2026-01-25", 600, d.FY, "2026-02-25", "10-K")]
    upstream.facts = d.company_facts(Revenues=year, **{contract: [d.fact(d.S, "2025-10-26", 390, d.Q3, "2025-11-19"), *year]})
    fourth, = get(period_types=["quarter"])
    assert (fourth["value"], fourth["concept"]) == (210, "us-gaap:Revenues")


CONTRACT = "RevenueFromContractWithCustomerExcludingAssessedTax"
LAST = d.accession(0)
LAST_10K = (LAST, "10-K", "2025-02-26", "2025-01-26", "2025-02-26T21:30:00.000Z", "")


@pytest.mark.parametrize("year_before, year, expected", [
    (400, 600, [210]),          # the 10-K gives last year's number under its own concept, unchanged: the same thing
    (401, 600, []),             # a different number: not the same thing
    (400, 391, []),             # the same last year, but the new number is only a part (39.5 of 115 at Palo Alto Networks)
])
def test_a_quarter_is_derived_across_concepts_that_gave_the_same_number(upstream, year_before, year, expected):
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(
        Revenues=[d.fact(*PRIOR, 400, LAST, "2025-02-26", "10-K"), d.fact(d.S, "2025-10-26", 390, d.Q3, "2025-11-19")],
        **{CONTRACT: [d.fact(*PRIOR, year_before, d.FY, "2026-02-25", "10-K"), d.fact(d.S, "2026-01-25", year, d.FY, "2026-02-25", "10-K")]})
    assert [i["value"] for i in get() if (i["period_type"], i["period_end"]) == ("quarter", "2026-01-25")] == expected


@pytest.mark.parametrize("again, expected", [(400, [210]), (410, [])])
def test_an_earlier_10k_can_show_that_two_concepts_are_the_same(upstream, again, expected):
    """As at NVIDIA: the 10-K a year before used the new concept already. The newest filing that repeats a number counts."""
    first, before = d.accession(8), ("2023-01-30", "2024-01-28")
    upstream.submissions = d.submissions([(first, "10-K", "2024-02-26", "2024-01-28", "2024-02-26T21:30:00.000Z", ""), LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(
        Revenues=[d.fact(*before, 300, first, "2024-02-26", "10-K"), d.fact(*PRIOR, 400, LAST, "2025-02-26", "10-K"),
                  d.fact(d.S, "2025-10-26", 390, d.Q3, "2025-11-19")],
        **{CONTRACT: [d.fact(*before, 300, LAST, "2025-02-26", "10-K"), d.fact(*PRIOR, again, d.FY, "2026-02-25", "10-K"),
                      d.fact(d.S, "2026-01-25", 600, d.FY, "2026-02-25", "10-K")]})
    assert [i["value"] for i in get() if (i["period_type"], i["period_end"]) == ("quarter", "2026-01-25")] == expected


def test_the_whole_year_filed_as_its_last_quarter_is_left_out(upstream):
    upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        d.fact("2025-10-27", "2026-01-25", 600, d.FY, "2026-02-25", "10-K"))
    fourth = [i for i in get(period_types=["quarter"]) if i["period_end"] == "2026-01-25"]
    assert rows(fourth, "value", "is_derived") == [(210, True)]


@pytest.mark.parametrize("nine_months", [None, 0])
def test_a_last_quarter_with_the_first_sales_of_the_year_stays(upstream, nine_months):
    """Insmed's first product came in the last quarter of 2018; VICI Properties began in that of 2017."""
    upstream.submissions = d.submissions([LAST_10K])
    upstream.facts = d.company_facts(Revenues=[d.fact(start, "2025-01-26", 9_835_000, LAST, "2025-02-26", "10-K") for start in ("2024-01-29", "2024-10-28")]
                                     + ([] if nine_months is None else [d.fact("2024-01-29", "2024-10-27", 0, LAST, "2025-02-26", "10-K")]))
    assert rows([i for i in get(period_types=["quarter"]) if i["value"]], "value", "is_derived") == [(9_835_000, False)]


def test_a_last_quarter_that_earned_as_much_as_the_year_stays(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=[d.fact(d.S, "2026-01-25", 60, d.FY, "2026-02-25", "10-K"),
                                                    d.fact("2025-10-27", "2026-01-25", 60, d.FY, "2026-02-25", "10-K")])
    assert rows(get(period_types=["quarter"]), "value", "is_derived") == [(60, False)]


@pytest.mark.parametrize("this_year, again, known, expected", [
    (669, 669, 526, 526),       # Micron, 2015-01: this year's quarter filed as last year's as well
    (240, 235, 100, 235),       # a restatement
    (170, 170, 182, 170),       # one that meets the number of this year by chance (International Flavors, 2026-08)
    (101, 101, 100, 101),       # (Intel, 2018-04)
])
def test_a_quarter_filed_under_the_year_before_is_left_out(upstream, this_year, again, known, expected):
    """In millions, as filed: how far a number moved is counted in units of its last digit."""
    upstream.facts = d.company_facts(Revenues=[
        d.fact(d.S, "2025-04-27", known * 10**6, d.Q1, "2025-05-28"), d.fact("2026-01-26", "2026-04-26", this_year * 10**6, d.NEXT, "2026-05-20"),
        d.fact(d.S, "2025-04-27", again * 10**6, d.NEXT, "2026-05-20")])
    first, = [i for i in get(period_types=["quarter"]) if i["period_end"] == "2025-04-27"]
    assert first["value"] == expected * 10**6


LAST_QUARTERS = [("2024-01-29", "2024-04-28", 90), ("2024-04-29", "2024-07-28", 95), ("2024-07-29", "2024-10-27", 105), ("2024-10-28", "2025-01-26", 110)]


def two_years(upstream, *later):
    """400 = 90 + 95 + 105 + 110 last year, 100 + 130 + 160 so far this year; `later` is what the 10-K of this year adds."""
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(Revenues=[
        d.fact(*PRIOR, 400, LAST, "2025-02-26", "10-K"), *(d.fact(*q, LAST, "2025-02-26", "10-K") for q in LAST_QUARTERS),
        *d.REVENUE[:-2], *(d.fact(*q, d.FY, "2026-02-25", "10-K") for q in later)])
    return {i["period_end"]: i["value"] for i in get(period_types=["quarter"])}


def test_the_quarters_of_last_year_filed_as_those_of_this_year_are_left_out(upstream):
    """As in Amazon's 10-K for 2012, also a fourth quarter that was not known before."""
    found = two_years(upstream, (d.S, "2025-04-27", 90), ("2025-04-28", "2025-07-27", 95), ("2025-07-28", "2025-10-26", 105), ("2025-10-27", "2026-01-25", 110))
    assert [found[e] for e in ("2025-04-27", "2025-07-27", "2025-10-26", "2026-01-25")] == [100, 130, 160, 210]


def test_one_quarter_restated_to_the_number_of_last_year_stays(upstream):
    assert two_years(upstream, (d.S, "2025-04-27", 90))["2025-04-27"] == 90


@pytest.mark.parametrize("changed, kept", [
    ({0: 115, 1: 141, 2: 172}, False),          # Stanley Black & Decker, 2017-02
    ({3: 210}, False),                          # 600 - 390, the last quarter of this year (Mercury Systems, 2019-08)
    ({3: 140}, True),                           # else a restatement (Charter, 2015-02)
    ({2: 210}, True),
])
def test_quarters_that_no_longer_add_up_to_their_year(upstream, changed, kept):
    quarters = [(*LAST_QUARTERS[n][:2], value) for n, value in changed.items()]
    found = two_years(upstream, (*PRIOR, 400), *quarters)
    for n, value in changed.items():
        assert found[LAST_QUARTERS[n][1]] == (value if kept else LAST_QUARTERS[n][2])


def test_quarters_restated_without_their_year_stay(upstream):
    """A new definition may have changed both (Zimmer Biomet's gross profit, 2016-02)."""
    changed = (115, 141, 172)
    found = two_years(upstream, *((*q[:2], v) for q, v in zip(LAST_QUARTERS, changed)))
    assert [found[q[1]] for q in LAST_QUARTERS[:3]] == list(changed)


@pytest.mark.parametrize("later, before, kept", [
    ([(0, 101_000)], 100_000, True),                    # one small change may meet the number of the next year by chance
    ([(0, 101_000), (1, 131_000)], 100_000, True),      # nor are two that moved by one step a proof (XPLR, 2015-08)
    ([(0, 101_200), (1, 131_500)], 100_000, False),     # two that moved by 12 and 15 are (Stanley Black & Decker, 2017-02)
    ([(0, 100_123)], 100_000, False),                   # as is one of 123 (Itron, 2017-03)
])
def test_a_small_change_to_the_numbers_of_the_next_year(upstream, later, before, kept):
    """The 10-K of this year gives the quarters of last year the numbers of this year, up to 1% above the known ones."""
    this_year = [(d.S, "2025-04-27"), ("2025-04-28", "2025-07-27")]
    known = [before, 130_000]
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(Revenues=[
        *(d.fact(*LAST_QUARTERS[n][:2], known[n], LAST, "2025-02-26", "10-K") for n in range(2)),
        *(d.fact(*this_year[n], value, d.Q2, "2025-08-27") for n, value in later),
        *(d.fact(*LAST_QUARTERS[n][:2], value, d.FY, "2026-02-25", "10-K") for n, value in later)])
    found = {i["period_end"]: i["value"] for i in get(period_types=["quarter"])}
    for n, value in later:
        assert found[LAST_QUARTERS[n][1]] == (value if kept else known[n])


def test_the_known_numbers_with_fewer_digits_are_no_change(upstream):
    """DXP, 2018-03: a 10-K gives the quarters of the year before in tenths of a million; they no longer add up to the year."""
    known = [-5_112_000, 5_170_000, 263_000, 7_381_000]
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(NetIncomeLoss=[
        d.fact(*PRIOR, sum(known), LAST, "2025-02-26", "10-K"),
        *(d.fact(*q[:2], v, LAST, "2025-02-26", "10-K") for q, v in zip(LAST_QUARTERS, known)),
        *(d.fact(*q[:2], v, d.FY, "2026-02-25", "10-K") for q, v in zip(LAST_QUARTERS, [-5_100_000, 5_100_000, 200_000, 7_300_000]))])
    assert sorted(i["value"] for i in get(period_types=["quarter"])) == [-5_100_000, 200_000, 5_100_000, 7_300_000]


def test_quarters_restated_together_with_their_year_stay(upstream):
    found = two_years(upstream, (*PRIOR, 480), *((a, b, v + 20) for a, b, v in LAST_QUARTERS))
    assert [found[b] for _, b, _ in LAST_QUARTERS] == [110, 115, 125, 130]


def test_a_small_restatement_that_meets_the_number_of_this_year_stays(upstream):
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    usd[-2:] = [d.fact("2026-01-26", "2026-04-26", 101, d.NEXT, "2026-05-20"), d.fact(d.S, "2025-04-27", 101, d.NEXT, "2026-05-20")]
    first, = [i for i in get(period_types=["quarter"]) if i["period_end"] == "2025-04-27"]
    assert first["value"] == 101


@pytest.mark.parametrize("part, expected", [(270, 600), (0.6, 0.6), (550, 550)])
def test_a_part_of_the_sales_filed_as_revenues_gives_way(upstream, part, expected):
    """Without a gross profit to check against. A thousandth is a wrong scale; a few percent apart is other income."""
    year = (d.S, "2026-01-25")
    upstream.facts = d.company_facts(Revenues=[d.fact(*year, part, d.FY, "2026-02-25", "10-K")],
                                     SalesRevenueNet=[d.fact(*year, 600, d.FY, "2026-02-25", "10-K")])
    assert [i["value"] for i in get()] == [expected]


def test_a_fourth_quarter_the_company_reports_wins(upstream):
    upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        d.fact("2025-10-27", "2026-01-25", 211, d.FY, "2026-02-25", "10-K"))
    fourth = [i for i in get(period_types=["quarter"]) if i["period_end"] == "2026-01-25"]
    assert rows(fourth, "value", "is_derived") == [(211, False)]


PRIOR = ("2024-01-29", "2025-01-26")


def test_no_quarter_is_derived_across_a_restatement(upstream):
    """The year without a discontinued business minus nine months with it would be nonsense."""
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    usd += [d.fact(*PRIOR, 400, d.accession(0), "2025-02-26", "10-K"), d.fact(*PRIOR, 350, d.FY, "2026-02-25", "10-K")]
    upstream.submissions = d.submissions([(d.accession(0), "10-K", "2025-02-26", "2025-01-26", "2025-02-26T21:30:00.000Z", ""),
                                          *d.FILINGS])
    assert not [i for i in get(period_types=["quarter"]) if i["period_end"] == "2026-01-25"]
    usd.append(d.fact(d.S, "2025-10-26", 370, d.FY, "2026-02-25", "10-K"))            # both on the new basis
    upstream.now += timedelta(days=1)
    fourth, = [i for i in get("2026-12-27", period_types=["quarter"]) if i["period_end"] == "2026-01-25"]
    assert (fourth["value"], fourth["is_derived"]) == (230, True)


def test_a_restatement_that_both_filings_share_does_not_stop_the_derivation(upstream):
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    nine = ("2024-01-29", "2024-10-27")
    usd += [d.fact(*nine, 300, d.accession(8), "2024-11-20"), d.fact(*PRIOR, 400, d.accession(0), "2025-02-26", "10-K"),
            d.fact(*nine, 270, d.Q3, "2025-11-19"), d.fact(*PRIOR, 362, d.FY, "2026-02-25", "10-K")]
    upstream.submissions = d.submissions([(d.accession(8), "10-Q", "2024-11-20", "2024-10-27", "2024-11-20T21:30:00.000Z", ""),
                                          (d.accession(0), "10-K", "2025-02-26", "2025-01-26", "2025-02-26T21:30:00.000Z", ""),
                                          *d.FILINGS])
    fourth, = [i for i in get(period_types=["quarter"]) if i["period_end"] == "2026-01-25"]
    assert (fourth["value"], fourth["is_derived"]) == (210, True)


def test_a_year_restated_later_leaves_the_derived_quarter_as_it_was(upstream):
    upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        d.fact(d.S, "2026-01-25", 300, d.NEXT, "2026-05-20"))
    items = {i["period_type"]: i for i in get() if i["period_end"] == "2026-01-25"}
    assert (items["annual"]["value"], items["quarter"]["value"]) == (300, 210)


def test_a_derived_quarter_is_never_negative_revenue(upstream):
    upstream.facts = d.company_facts(Revenues=[d.fact(d.S, "2025-10-26", 390, d.Q3, "2025-11-19"),
                                               d.fact(d.S, "2026-01-25", 300, d.FY, "2026-02-25", "10-K")])
    assert not any(i["is_derived"] for i in get())


# ---------- concepts ----------
def test_the_total_revenue_concept_is_preferred_and_the_other_value_is_kept(upstream):
    upstream.facts = d.company_facts(
        Revenues=[d.fact(d.S, "2025-04-27", 100, d.Q1, "2025-05-28")],
        RevenueFromContractWithCustomerExcludingAssessedTax=[d.fact(d.S, "2025-04-27", 90, d.Q1, "2025-05-28")])
    item, = get()
    assert (item["value"], item["concept"]) == (100, "us-gaap:Revenues")
    assert item["alternatives"] == {"us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax": 90}


def quarter(value, accn=d.Q1, filed="2025-05-28"):
    return [d.fact(d.S, "2025-04-27", value, accn, filed)]


def test_gross_profit_decides_when_the_first_choice_is_smaller_than_another(upstream):
    upstream.facts = d.company_facts(Revenues=quarter(9), SalesRevenueNet=quarter(100), GrossProfit=quarter(40),
                                     CostOfRevenue=quarter(60), CostOfGoodsSold=quarter(50))
    assert {i["metric"]: i["value"] for i in get()} == {"revenue": 100, "cost_of_revenue": 60, "gross_profit": 40}


def test_gross_profit_decides_when_contract_revenue_is_larger_but_total_revenue_stays(upstream):
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    side = dict(SalesRevenueNet=quarter(100), GrossProfit=quarter(40), CostOfRevenue=quarter(60))
    upstream.facts = d.company_facts(**{contract: quarter(110)}, **side)
    assert get(metrics=["revenue"])[0]["value"] == 100
    upstream.facts = d.company_facts(Revenues=quarter(110), **side)
    upstream.now += timedelta(days=1)
    assert get("2026-12-27", metrics=["revenue"])[0]["value"] == 110


def test_a_period_that_ends_after_its_filing_is_left_out(upstream):
    upstream.facts = d.company_facts(Assets=[d.fact(None, "2025-04-27", 7, d.Q1, "2025-05-28"),
                                             d.fact(None, "2026-04-27", 7, d.Q1, "2025-05-28")])
    assert rows(get(), "period_end") == [("2025-04-27",)]


def test_a_cost_that_does_not_give_the_gross_profit_is_left_out(upstream):
    upstream.facts = d.company_facts(Revenues=quarter(100), GrossProfit=quarter(40), CostOfGoodsSold=quarter(50))
    assert {i["metric"] for i in get()} == {"revenue", "gross_profit"}


def test_a_side_number_under_another_concept_does_not_replace_the_known_one(upstream):
    upstream.facts = d.company_facts(
        SalesRevenueNet=[*quarter(100), d.fact("2026-01-26", "2026-04-26", 250, d.NEXT, "2026-05-20")],
        Revenues=quarter(7, d.NEXT, "2026-05-20"))
    assert rows(get(), "period_end", "value") == [("2026-04-26", 250), ("2025-04-27", 100)]


def test_numbers_of_the_wrong_scale_are_marked_and_never_subtracted(upstream):
    upstream.facts = d.company_facts(
        Revenues=[*quarter(100), d.fact(d.S, "2025-04-27", 100_000, d.Q2, "2025-08-27"),
                  d.fact(d.S, "2025-07-27", 230_000, d.Q2, "2025-08-27"), d.fact(d.S, "2025-04-27", 100, d.NEXT, "2026-05-20")])
    assert rows(get("2025-09-30"), "value", "scale_suspect") == [(230_000, False), (100_000, True)]
    assert rows(get(), "value", "scale_suspect")[1:] == [(100, False)]


def test_share_counts_in_thousands_are_marked(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(5_000_000), EarningsPerShareDiluted__USD_shares=quarter(0.5),
                                     WeightedAverageNumberOfDilutedSharesOutstanding__shares=quarter(10_000))
    assert {i["metric"]: i["scale_suspect"] for i in get()} == {"net_income": False, "eps_diluted": False, "diluted_shares": True}


def test_share_counts_in_thousands_are_marked_when_only_the_group_income_is_tagged(upstream):
    upstream.facts = d.company_facts(ProfitLoss=quarter(5_000_000), EarningsPerShareDiluted__USD_shares=quarter(0.5),
                                     WeightedAverageNumberOfDilutedSharesOutstanding__shares=quarter(10_000))
    assert {i["metric"] for i in get() if i["scale_suspect"]} == {"diluted_shares"}


def test_eps_a_thousand_times_too_large_is_marked_and_the_correction_is_not(upstream):
    def both(first, second, second_accn=d.Q2, filed="2025-08-27"):
        return [*quarter(first), d.fact("2025-04-28", "2025-07-27", second, second_accn, filed)]
    upstream.facts = d.company_facts(
        ProfitLoss=both(5_000_000, 6_000_000),
        EarningsPerShareDiluted__USD_shares=[*both(0.5, 600), d.fact("2025-04-28", "2025-07-27", 0.6, d.NEXT, "2026-05-20")],
        WeightedAverageNumberOfDilutedSharesOutstanding__shares=both(10_000_000, 10_000_000))
    before = {(i["metric"], i["value"]) for i in get("2025-09-30") if i["scale_suspect"]}
    assert before == {("eps_diluted", 600)}                     # not the shares, which are right
    assert not any(i["scale_suspect"] for i in get())


def test_a_revenue_of_zero_gives_way_to_the_sales_under_another_concept(upstream):
    upstream.facts = d.company_facts(Revenues=quarter(0), SalesRevenueNet=quarter(100))
    item, = get()
    assert (item["value"], item["concept"]) == (100, "us-gaap:SalesRevenueNet")
    upstream.facts = d.company_facts(Revenues=quarter(0))
    upstream.now += timedelta(days=1)
    assert get("2026-12-27")[0]["value"] == 0                   # a company without revenue


def test_revenue_before_eliminations_between_segments_gives_way_to_the_sales(upstream):
    upstream.facts = d.company_facts(Revenues=quarter(128), SalesRevenueNet=quarter(100), CostOfGoodsSold=quarter(60), GrossProfit=quarter(40))
    assert {i["value"] for i in get() if i["metric"] == "revenue"} == {100}


def test_sales_below_zero_are_marked_with_the_profits_of_the_report_and_the_next_correct_number_is_not(upstream):
    def filed(value):
        return [*quarter(value), *quarter(-value, d.Q2, "2025-08-27"), *quarter(value, d.NEXT, "2026-05-20")]
    upstream.facts = d.company_facts(Revenues=filed(100), CostOfGoodsSold=filed(60), GrossProfit=filed(40), OperatingIncomeLoss=filed(10))
    assert {(i["value"], i["scale_suspect"]) for i in get("2025-09-30") if i["value"] < 0} == {(-v, True) for v in (100, 60, 40, 10)}
    assert not any(i["scale_suspect"] for i in get())


def test_a_loss_with_revenue_below_zero_under_a_side_concept_does_not_mark_a_right_cost(upstream):
    upstream.facts = d.company_facts(Revenues=quarter(-5), CostOfGoodsSold=quarter(60), OperatingIncomeLoss=quarter(10))
    assert {i["metric"] for i in get() if i["scale_suspect"]} == {"revenue"}


@pytest.mark.parametrize("income, eps, marked", [(-5_000_000, 0.5, True), (-5_000_000, -0.5, False), (5_000_000, -0.5, False)])
def test_earnings_per_share_of_a_loss_are_marked_when_positive(upstream, income, eps, marked):
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(income), EarningsPerShareDiluted__USD_shares=quarter(eps),
                                     WeightedAverageNumberOfDilutedSharesOutstanding__shares=quarter(10_000_000))
    assert [i["metric"] for i in get() if i["scale_suspect"]] == ["eps_diluted"] * marked


def test_the_new_number_is_marked_too_when_a_filing_turns_the_known_one_around(upstream):
    upstream.facts = d.company_facts(OperatingIncomeLoss=[
        *quarter(100), *quarter(-100, d.NEXT, "2026-05-20"), d.fact("2026-01-26", "2026-04-26", -120, d.NEXT, "2026-05-20")])
    assert sorted(rows(get(), "value", "scale_suspect")) == [(-120, True), (-100, True)]


def valuation_facts(upstream, **facts):
    upstream.facts = d.company_facts(Revenues=quarter(100), **facts)
    get()
    return {(r["metric"], r["period_start"], r["period_end"]): r["value"] for r in src.valuation_facts(1)}


def test_share_counts_of_the_cover_and_of_the_balance_sheet(upstream):
    end, instant = "2025-04-27", lambda v: [d.fact(None, "2025-04-27", v, d.Q1, "2025-05-28")]
    upstream.facts = d.company_facts(Revenues=quarter(100), CommonStockSharesOutstanding__shares=instant(900))
    upstream.facts["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [d.fact(None, "2025-05-20", 950, d.Q1, "2025-05-28")]}}}
    assert rows([i for i in get() if i["unit"] == "shares"], "metric", "period_end", "value") == [
        ("shares_outstanding_cover", "2025-05-20", 950), ("shares_outstanding_balance", end, 900)]
    found = src.valuation_facts(1)
    assert rows(found, "metric", "period_end", "value") == [("cover_shares", "2025-05-20", 950), ("balance_shares", end, 900)]
    assert {r["available_date"] for r in found} == {"2025-05-29"}


@pytest.mark.parametrize("facts, equity", [
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500}, 500),                                    # no NCI at all
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500, "MinorityInterest": 40}, 460),
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500, "MinorityInterestInJointVentures": 40}, 460),
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500, "NetIncomeLossAttributableToNoncontrollingInterest": 3}, None),
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500, "NetIncomeLossAttributableToNoncontrollingInterest": 3,
      "RedeemableNoncontrollingInterestEquityCarryingAmount": 60}, 500),                                                       # outside the equity
    ({"StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 500, "StockholdersEquity": 470}, None),        # the metric has it
])
def test_equity_of_the_parent_from_the_total(upstream, facts, equity):
    """An amount of noncontrolling interests that is not given is never taken as zero."""
    found = valuation_facts(upstream, **{k: [d.fact(None, "2025-04-27", v, d.Q1, "2025-05-28")] for k, v in facts.items()})
    assert found.get(("equity_from_total", None, "2025-04-27")) == equity


def test_basic_shares_in_thousands_are_put_right(upstream):
    found = valuation_facts(upstream, NetIncomeLoss=quarter(5_000_000), EarningsPerShareBasic__USD_shares=quarter(0.5),
                            WeightedAverageNumberOfSharesOutstandingBasic__shares=quarter(10_000))
    assert found["basic_shares", d.S, "2025-04-27"] == 10_000_000


def test_the_two_net_incomes_never_fill_in_for_each_other(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(90), ProfitLoss=[
        *quarter(100), d.fact("2026-01-26", "2026-04-26", 120, d.NEXT, "2026-05-20")])
    assert rows(get(metrics=["net_income"]), "period_end", "value", "concept", "alternatives") == [
        ("2025-04-27", 90, "us-gaap:NetIncomeLoss", None)]
    assert rows(get(metrics=["net_income_including_nci"]), "period_end", "value", "concept", "alternatives") == [
        ("2026-04-26", 120, "us-gaap:ProfitLoss", None), ("2025-04-27", 100, "us-gaap:ProfitLoss", None)]


@pytest.mark.parametrize("own, group, nci, kept", [
    (90, 100, None, True),              # not every company tags the NCI
    (-40, 547, None, False),            # a segment profit under ProfitLoss
    (50, 100, 50, True),                # a large NCI, reported
    (100, -100, 1, False),              # the wrong sign
])
def test_what_is_not_the_net_income_of_the_group_is_left_out(upstream, own, group, nci, kept):
    more = {"NetIncomeLossAttributableToNoncontrollingInterest": quarter(nci)} if nci else {}
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(own), ProfitLoss=quarter(group), **more)
    assert {i["metric"]: i["value"] for i in get()} == {"net_income": own} | ({"net_income_including_nci": group} if kept else {})


def test_eps_tells_which_net_income_is_the_wrong_one(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(-1250), ProfitLoss=quarter(-1800),
                                     EarningsPerShareDiluted__USD_shares=quarter(-18), WeightedAverageNumberOfDilutedSharesOutstanding__shares=quarter(100))
    assert {i["metric"]: i["value"] for i in get() if "income" in i["metric"]} == {"net_income_including_nci": -1800}


def test_one_period_far_apart_is_not_enough_to_leave_a_filing_out(upstream):
    upstream.facts = d.company_facts(
        NetIncomeLoss=[*quarter(1), d.fact("2024-01-29", "2024-04-28", 100, d.Q1, "2025-05-28")],
        ProfitLoss=[*quarter(5), d.fact("2024-01-29", "2024-04-28", 104, d.Q1, "2025-05-28")])
    assert {i["value"] for i in get(metrics=["net_income_including_nci"])} == {5, 104}


def test_a_quarter_is_never_derived_from_two_kinds_of_net_income(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=quarter(90),
                                     ProfitLoss=[d.fact(d.S, "2025-07-27", 230, d.Q2, "2025-08-27")])
    assert not any(i["is_derived"] for i in get())


def test_the_two_net_incomes_of_ifrs(upstream):
    upstream.facts["facts"] = {"ifrs-full": d.company_facts(
        ProfitLoss=quarter(100), ProfitLossAttributableToOwnersOfParent=quarter(90))["facts"]["us-gaap"]}
    assert {i["metric"]: i["value"] for i in get()} == {"net_income": 90, "net_income_including_nci": 100}


def test_unknown_concepts_are_left_out(upstream):
    upstream.facts = d.company_facts(RevenuesNetOfInterestExpense=[d.fact(d.S, "2025-04-27", 1, d.Q1, "2025-05-28")])
    with pytest.raises(src.NoData):
        get()


# ---------- versions and point in time ----------
def test_a_later_different_value_is_a_new_version(upstream):
    upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"][-1]["val"] = 95
    q1 = dict(metrics=["revenue"], period_types=["quarter"], start=D("2025-04-27"))
    assert get("2026-05-20", **q1)[-1]["value"] == 100
    new = get("2026-05-21", **q1)[-1]
    assert (new["value"], new["previous_value"], new["change_type"], new["accession_number"]) == (95, 100, "revised", d.NEXT)


def test_nothing_is_visible_before_its_filing_was_public(upstream):
    for filing in d.FILINGS[:5]:
        accepted = datetime.fromisoformat(filing[4].replace("Z", "+00:00"))
        public = accepted.astimezone(timezone(timedelta(hours=8))).date()
        seen = lambda day: {i["accession_number"] for i in get(day.isoformat())}  # noqa: E731
        assert filing[0] in seen(public)
        if filing[0] != d.Q1:
            assert filing[0] not in seen(public - timedelta(days=1))
    with pytest.raises(src.NoData):
        get("2025-05-28")


def test_every_as_of_uses_only_public_rows(upstream):
    for n in range(0, 500, 7):
        day = D("2025-05-29") + timedelta(days=n)
        assert all(i["available_date"] <= day.isoformat() for i in get(day.isoformat()))


def test_numbers_of_proxy_statements_are_left_out(upstream):
    upstream.facts = d.company_facts(NetIncomeLoss=[
        *quarter(5_000_000), d.fact(d.S, "2025-04-27", 5, d.accession(90), "2025-06-02", "DEF 14A")])
    item, = get()
    assert (item["value"], item["form"]) == (5_000_000, "10-Q")


# ---------- filings and profile ----------
def test_filings(upstream):
    body = asyncio.run(src.get_filings("exdv", D("2026-06-02"), limit=2))
    assert body["total"] == 6 and body["count"] == 2                              # form 4 is not kept
    newest = body["items"][0]
    assert newest["items"] == ["1.01", "9.01"] and newest["available_at"] == "2026-06-02T18:00:00"
    assert newest["url"].endswith("/data/1/000999999926000006/doc.htm")
    assert asyncio.run(src.get_filings("1", D("2026-06-01"), item="1.01"))["total"] == 0


def test_contact_details_of_the_company_are_not_kept(upstream):
    get()
    text = json.dumps(src._read(next(src.STORE_DIR.rglob("profile/*.json"))))
    assert "555-0100" not in text and "Example St" not in text and "000000000" not in text and "EXDV" in text


def test_the_profile_is_dated_and_an_old_one_is_kept(upstream):
    get()
    upstream.now += timedelta(days=3)
    get("2026-12-29")
    assert src.profile_dates(1) == ["2026-12-26"]
    upstream.now += timedelta(days=3)
    upstream.submissions["sic"] = "7372"
    get("2027-01-01")
    assert src.profile_dates(1) == ["2026-12-26", "2027-01-01"]
    assert src.get_update(1, D("2026-12-26"), "profile")["items"][0]["sic"] == "3674"


# ---------- updates ----------
def test_updates_add_up_to_everything_and_old_ones_do_not_change(upstream, monkeypatch):
    monkeypatch.setattr(src, "scope", lambda: {1: src.ScopeCompany(1, "EXDV", "Example", "test", ""),
                                               2: src.ScopeCompany(2, "NONE", "None", "test", "")})
    full = copy.deepcopy(upstream.facts)
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]
    usd["USD"] = [f for f in usd["USD"] if f["accn"] != d.NEXT]
    upstream.submissions = d.submissions([f for f in d.FILINGS if f[0] < d.NEXT])
    get()
    first = src.get_update(1, D("2026-12-26"), "financials")
    upstream.now += timedelta(days=2)
    upstream.facts, upstream.submissions = full, d.submissions(d.FILINGS)
    get("2026-12-28")
    assert src.get_update(1, D("2026-12-26"), "financials") == first
    second = src.get_update(1, D("2026-12-28"), "financials")
    assert rows(second["items"], "period_end", "value") == [("2026-04-26", 250)]
    assert first["count"] + second["count"] == len(src.versions(1))
    assert src.get_update(1, D("2026-12-28"), "filings")["count"] == 2
    body = src.list_updates()
    assert [str(u["obtained_date"]) for u in body["updates"]] == ["2026-12-26", "2026-12-28"]
    assert body["not_downloaded"] == ["NONE"]
    with pytest.raises(src.NoData):
        src.get_update(1, D("2026-12-27"), "filings")


def test_numbers_that_upstream_adds_late_are_an_update_of_their_own(upstream):
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]
    everything, usd["USD"] = usd["USD"], [f for f in usd["USD"] if f["accn"] != d.NEXT]
    get()
    assert d.NEXT in {f["accession_number"] for f in src.stored_filings(1)}
    usd["USD"] = everything
    upstream.now += timedelta(days=4)
    assert get("2026-12-30")[0]["accession_number"] == d.NEXT
    late = src.get_update(1, D("2026-12-30"), "financials")["items"]
    assert rows(late, "value", "available_date") == [(250, "2026-05-21")]       # public since then, whenever upstream added it
    assert src.get_update(1, D("2026-12-30"), "filings")["count"] == 0


# ---------- reading upstream ----------
def test_the_past_is_answered_from_disk(upstream):
    get()
    calls = len(upstream.calls)
    upstream.now += timedelta(days=30)
    get("2026-06-01", company="1")
    assert len(upstream.calls) == calls
    get("2027-01-25", company="1")
    assert len(upstream.calls) == calls + 2


@pytest.mark.parametrize("change, text", [
    (lambda s, f: s["filings"]["recent"]["form"].pop(), "different lengths"),
    (lambda s, f: s["filings"]["recent"].pop("items"), "KeyError"),
    (lambda s, f: s["filings"]["recent"]["acceptanceDateTime"].__setitem__(0, "2025-05-28T20:30:00"), "time zone"),
    (lambda s, f: s["filings"]["recent"]["filingDate"].__setitem__(0, "28/05/2025"), "ValueError"),
    (lambda s, f: s["filings"].__setitem__("files", [{"name": "../x.json", "filingCount": 1}]), "page name"),
    (lambda s, f: f["facts"]["us-gaap"]["Revenues"].pop("units"), "KeyError"),
    (lambda s, f: f.pop("facts"), "KeyError")])
def test_a_changed_layout_is_an_error_and_stores_nothing(upstream, change, text):
    change(upstream.submissions, upstream.facts)
    with pytest.raises(UpstreamFetchError, match=text):
        get()
    assert not src.STORE_DIR.exists()


def test_a_filing_list_that_lost_its_history_is_rejected(upstream):
    many = [(d.accession(n), "8-K", "2025-01-02", "", "2025-01-02T20:30:00.000Z", "") for n in range(100, 130)]
    upstream.submissions = d.submissions([*many, *d.FILINGS])
    get()
    upstream.now += timedelta(days=1)
    upstream.submissions = d.submissions(d.FILINGS)
    with pytest.raises(UpstreamFetchError, match="missing upstream"):
        get("2026-12-27")


def test_unknown_companies(upstream):
    with pytest.raises(src.NoData, match="NOPE"):
        get(company="NOPE")
    upstream.submissions = sec_client.SecNotFound("404")
    with pytest.raises(src.NoData, match="CIK 5"):
        get(company="5")


def test_a_filer_without_numbers_still_has_filings(upstream):
    upstream.facts = sec_client.SecNotFound("404")
    assert asyncio.run(src.get_filings("EXDV", D("2026-12-26")))["total"] == 6


# ---------- what is missing, and why ----------
def gaps(*fields):
    get()
    return rows(src.get_update(1, D("2026-12-26"), "financials")["missing"], *fields)


def test_reports_in_a_row_without_an_item_are_one_row(upstream):
    instant = lambda accn, filed: d.fact(None, "2025-04-27", 5, accn, filed)  # noqa: E731
    upstream.facts["facts"]["us-gaap"] |= d.company_facts(Assets=[instant(a, f) for a, _, f, *_ in d.FILINGS[:5]],
                                                         OperatingIncomeLoss=[instant(d.Q3, "2025-11-19")])["facts"]["us-gaap"]
    found = gaps("metric", "reason", "first_filing_date", "last_filing_date", "report_count")
    assert [r for r in found if r[0] in ("operating_income", "total_assets")] == [
        ("operating_income", "not_tagged", "2025-05-28", "2025-08-27", 2), ("operating_income", "not_tagged", "2026-02-25", "2026-05-20", 2)]


def test_another_metric_is_named_but_its_number_is_not_taken(upstream):
    upstream.facts["facts"]["us-gaap"] |= d.company_facts(
        StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest=[d.fact(None, "2025-04-27", 9, d.Q1, "2025-05-28")])["facts"]["us-gaap"]
    assert ("equity", "other_metric", "equity_including_nci", "2025-05-28") in gaps("metric", "reason", "alternative", "first_filing_date")
    assert "equity" not in {i["metric"] for i in get()}


@pytest.mark.parametrize("sic, reason", [("6021", "industry"), ("3674", "other_metric")])
def test_a_bank_has_no_operating_income(upstream, sic, reason):
    upstream.submissions["sic"] = sic
    upstream.facts["facts"]["us-gaap"] |= d.company_facts(
        IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest=quarter(7))["facts"]["us-gaap"]
    assert gaps("metric", "reason", "alternative")[0] == ("operating_income", reason, "pretax_income")


def test_a_report_without_numbers_and_a_file_from_before_the_item(upstream):
    usd = upstream.facts["facts"]["us-gaap"]["Revenues"]["units"]
    usd["USD"] = [f for f in usd["USD"] if f["accn"] != d.NEXT]
    assert ("total_assets", "no_numbers", "2026-05-20") in gaps("metric", "reason", "first_filing_date")
    path = src._folder(1) / "last_check.json"
    src._write(path, src._read(path) | {"concepts": ",".join(src.CONCEPTS - set(src.METRICS["interest_expense"]))})
    found = src.get_update(1, D("2026-12-26"), "financials")["missing"]
    assert ("interest_expense", "not_downloaded", "2025-05-28") in rows(found, "metric", "reason", "first_filing_date")


def test_an_alternative_that_was_not_downloaded_is_unknown(upstream):
    get()
    path = src._folder(1) / "last_check.json"
    src._write(path, src._read(path) | {"concepts": ",".join(src.CONCEPTS - set(src.METRICS["pretax_income"]))})
    found = {r["metric"]: r["reason"] for r in src.get_update(1, D("2026-12-26"), "financials")["missing"]}
    assert found["operating_income"] == "not_downloaded" and found["total_assets"] == "not_tagged"


@pytest.mark.parametrize("facts, expected", [
    ({"InterestExpenseOperating": 1248, "InterestAndDebtExpense": 2}, [("interest_expense", 1248, False)]),     # Fifth Third, 2024
    ({"InterestExpenseDebt": 12, "InterestIncomeExpenseNonoperatingNet": -416}, [("interest_expense_debt", 12, False), ("net_interest_income", -416, False)]),
    ({"InterestExpenseNonoperating": 6, "InterestIncomeExpenseNonoperatingNet": -171}, [("interest_expense", 6, True), ("net_interest_income", -171, False)]),
    ({"InterestExpense": 180, "InterestIncomeExpenseNet": -171}, [("interest_expense", 180, False), ("net_interest_income", -171, False)]),
    ({"InterestExpense": 180, "InterestIncomeExpenseNet": 900}, [("interest_expense", 180, False), ("net_interest_income", 900, False)]),       # a bank
    ({"InterestPaidNet": 90, "InterestPaid": 100}, [("interest_paid", 90, False), ("interest_paid_gross", 100, False)])])
def test_a_part_of_the_interest_is_not_taken_for_all_of_it(upstream, facts, expected):
    upstream.facts = d.company_facts(**{name: quarter(value) for name, value in facts.items()})
    assert sorted(rows(get(), "metric", "value", "scale_suspect")) == expected


@pytest.mark.parametrize("name, metric", [("InterestExpense", "interest_expense"), ("InterestExpenseDebt", "interest_expense_debt"),
                                          ("InterestPaidNet", "interest_paid"), ("InterestPaid", "interest_paid_gross")])
def test_interest_filed_below_zero_is_marked_and_not_used_for_a_quarter(upstream, name, metric):
    """Disney's 10-Ks for 2024 to 2026: the quarters above zero, the year below."""
    nine, year = d.fact(d.S, "2025-10-26", 1379, d.Q3, "2025-11-19"), lambda v: d.fact(d.S, "2026-01-25", v, d.FY, "2026-02-25", "10-K")
    upstream.facts = d.company_facts(**{name: [nine, year(-1906)]})
    assert rows(get(metrics=[metric]), "value", "is_derived", "scale_suspect") == [(-1906, False, True), (1379, False, False)]
    upstream.facts = d.company_facts(**{name: [nine, year(1906)]})
    upstream.now += timedelta(days=1)
    assert (527, True, False) in rows(get("2026-12-27", metrics=[metric]), "value", "is_derived", "scale_suspect")


def test_new_items_do_not_move_the_fiscal_year(upstream):
    """Fortune Brands dates its interest from the first of January, its sales from the last Sunday of December."""
    before = rows(get(), "metric", "period_end", "fiscal_year_start", "fiscal_quarter")
    upstream.now += timedelta(days=1)
    upstream.facts["facts"]["us-gaap"]["InterestPaidNet"] = {"units": {"USD": [d.fact("2025-02-01", "2026-01-31", 3, d.FY, "2026-02-25", "10-K")]}}
    assert before == [r for r in rows(get("2026-12-27"), "metric", "period_end", "fiscal_year_start", "fiscal_quarter") if r[0] == "revenue"]


# ---------- the company list ----------
def test_members_of_the_index_have_one_company_on_every_day():
    found = src.index_companies.__wrapped__()
    assert len(found) == len({(r.symbol, r.cik, r.valid_from) for r in found}) > 650
    assert {r.basis for r in found} == {"ticker_and_name", "name", "delisting_notice", "predecessor", "not_at_sec"}
    for row in found:
        assert row.evidence and (row.cik is None) == (row.basis == "not_at_sec") and not (row.valid_to and row.valid_from) or row.valid_from < row.valid_to
        assert row.valid_from or row.basis == "predecessor"
        others = [o for o in found if o.symbol == row.symbol and o is not row]
        assert not any((o.valid_from or "") < (row.valid_to or "9") and (row.valid_from or "") < (o.valid_to or "9") for o in others), row
    on = lambda symbol, day: [r.cik for r in found if r.symbol == symbol and (r.valid_from or "") <= day < (r.valid_to or "9")]  # noqa: E731
    assert on("IR", "2019-06-03") == [1466258] and on("IR", "2021-06-01") == [1699150]              # the ticker went to another company
    assert on("DIS", "2019-02-01") == [1001039] and on("DIS", "2020-02-03") == [1744489]            # a new holding company


def test_index_members_are_companies_of_the_database_but_not_of_the_narrow_list(monkeypatch):
    member = lambda symbol, cik, start, end, basis="name": src.IndexCompany(symbol, cik, symbol, start, end, basis, "x")  # noqa: E731
    monkeypatch.setattr(src, "index_companies", lambda: (
        member("OLD", 7, "2019-01-01", "2021-01-04"), member("NEW", 7, "2021-01-04", None), member("OLD", 8, "2021-02-01", None),
        member("GONE", 9, "2019-01-01", "2020-01-02"), member("BANK", None, "2019-01-01", None, "not_at_sec")))
    src.companies.cache_clear()
    try:
        assert {c: src.companies()[c].ticker for c in (7, 8, 9)} == {7: "NEW", 8: "OLD", 9: "GONE"} and not {7, 8, 9} & set(src.scope())
        nothing = {"fields": ["cik", "ticker"], "data": []}

        async def table(*args, **kwargs):
            return nothing
        monkeypatch.setattr(sec_client, "fetch_json", table)
        assert asyncio.run(src.resolve("gone")) == 9
        with pytest.raises(src.NoData):
            asyncio.run(src.resolve("OLD"))                     # two companies had it
    finally:
        src.companies.cache_clear()


def test_the_company_list_is_clean():
    rows_ = list(src.scope().values())
    text = src.SCOPE_FILE.read_text(encoding="utf-8")
    assert len(rows_) == len(text.splitlines()) - 1 and 150 <= len(rows_) <= 260
    current = [r.ticker for r in rows_ if r.note != "predecessor"]
    assert len(set(current)) == len(current) and "@" not in text
    assert {"NVDA", "AAPL", "AMZN", "TSM"} <= set(current)


@pytest.mark.parametrize("total, concept, sales, expected", [
    ((1032, 832), "SalesRevenueNet", (2339, 2127), 2339),   # Teledyne, 2014-02: a part of the sales in every period
    ((574, 594), CONTRACT, (3710, 3784), 3710),             # C.H. Robinson, 2018-08
    ((336, 2475), CONTRACT, (598, 550), 336),               # Markel, 2020-04: a loss on investments in one of them
    ((553, 380), CONTRACT, (871, 593), 553),                # Murphy Oil, 2022-05: losses on hedges in both
    ((-33, 21), CONTRACT, (456, 157), -33),                 # Northern Oil, 2022-05
])
def test_revenues_below_the_sales_are_a_part_or_a_total_after_a_loss(upstream, total, concept, sales, expected):
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    periods = [(d.S, "2026-01-25"), PRIOR]
    upstream.facts = d.company_facts(**{name: [d.fact(*p, v * 10**6, d.FY, "2026-02-25", "10-K") for p, v in zip(periods, given)]
                                        for name, given in (("Revenues", total), (concept, sales))})
    assert [i["value"] for i in get(period_types=["annual"]) if i["period_end"] == "2026-01-25"] == [expected * 10**6]


EPS, SHARES = "EarningsPerShareBasic", "WeightedAverageNumberOfDilutedSharesOutstanding"


def test_a_column_filed_under_the_year_before_is_left_out_whole(upstream):
    """Qualys, 2019-02: the 10-K gives the year 2016 as 2015 too, with its earnings per share and its shares."""
    year, last = (d.S, "2026-01-25"), PRIOR
    given = {"Revenues": (197_925_000, 164_284_000), "NetIncomeLoss": (19_224_000, 15_865_000)}
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(**{name: [d.fact(*last, old, LAST, "2025-02-26", "10-K"), d.fact(*year, new, d.FY, "2026-02-25", "10-K"),
                                               d.fact(*last, new, d.FY, "2026-02-25", "10-K")] for name, (new, old) in given.items()})
    upstream.facts["facts"]["us-gaap"] |= {
        EPS: {"units": {"USD/shares": [d.fact(*last, 0.47, LAST, "2025-02-26", "10-K"), d.fact(*year, 0.55, d.FY, "2026-02-25", "10-K"),
                                       d.fact(*last, 0.55, d.FY, "2026-02-25", "10-K")]}},
        SHARES: {"units": {"shares": [d.fact(*last, 38_184_000, LAST, "2025-02-26", "10-K"), d.fact(*year, 38_369_000, d.FY, "2026-02-25", "10-K"),
                                      d.fact(*last, 38_369_000, d.FY, "2026-02-25", "10-K")]}}}
    found = {i["metric"]: i["value"] for i in get(period_types=["annual"]) if i["period_end"] == last[1]}
    assert found == {"revenue": 164_284_000, "net_income": 15_865_000, "eps_basic": 0.47, "diluted_shares": 38_184_000}


def test_an_amendment_a_year_off_is_left_out(upstream):
    """Ligand, 2014-12-01: every number of the 10-K/A is a year late; the next one, eleven days later, is right again."""
    off, right = d.accession(8), d.accession(9)
    ends = [("2024-01-29", "2024-04-28"), ("2024-04-29", "2024-07-28")]
    before = [("2023-01-30", "2023-04-30"), ("2023-05-01", "2023-07-30")]
    upstream.submissions = d.submissions([
        LAST_10K, (off, "10-K/A", "2025-12-01", "2025-01-26", "2025-12-01T21:30:00.000Z", ""),
        (right, "10-K/A", "2025-12-12", "2025-01-26", "2025-12-12T21:30:00.000Z", "")])
    old, new = [5_636_000, 5_742_000], [11_651_000, 9_580_000]
    upstream.facts = d.company_facts(Revenues=[
        *(d.fact(*p, v, acc, day, "10-K") for acc, day in ((LAST, "2025-02-26"), (right, "2025-12-12")) for p, v in zip(before + ends, old + new)),
        *(d.fact(*p, v, off, "2025-12-01", "10-K/A") for p, v in zip(ends, old))])
    assert [i["value"] for i in sorted(get(period_types=["quarter"]), key=lambda i: i["period_end"])] == old + new
    assert {i["accession_number"] for i in get(period_types=["quarter"])} == {LAST}


def test_a_third_concept_confirms_the_revenues(upstream):
    """AST SpaceMobile, 2025-03: one concept repeats the sales of two years before."""
    upstream.facts = d.company_facts(**{name: [d.fact(d.S, "2026-01-25", v, d.FY, "2026-02-25", "10-K")] for name, v in (
        ("Revenues", 4_400_000), (CONTRACT, 13_825_000), ("RevenueFromContractWithCustomerIncludingAssessedTax", 4_418_000))})
    assert [i["value"] for i in get(period_types=["annual"])] == [4_400_000]


def test_a_restated_year_is_not_checked_against_four_quarters_that_are_no_year(upstream):
    """Seneca, 2018-06: the 10-K restates the year before and its quarters; the 10-Qs had given the twelve months up to theirs."""
    q = LAST_QUARTERS
    known, again = [90, 95, 105, 110], [80, 99, 120, 130]
    this_year = ("2025-01-27", "2025-04-27", 100, 104)
    twelve = d.accession(7)
    upstream.submissions = d.submissions([LAST_10K, (twelve, "10-Q", "2025-05-28", "2025-04-27", "2025-05-28T20:30:00.000Z", ""), *(f for f in d.FILINGS if f[0] == d.FY)])
    upstream.facts = d.company_facts(NetIncomeLoss=[
        d.fact(*PRIOR, 400_000, LAST, "2025-02-26", "10-K"), *(d.fact(*p[:2], v * 1000, LAST, "2025-02-26", "10-K") for p, v in zip(q, known)),
        d.fact("2024-04-29", "2025-04-27", 410_000, twelve, "2025-05-28"), d.fact(*this_year[:2], 100_000, twelve, "2025-05-28"),
        d.fact(*PRIOR, 429_000, d.FY, "2026-02-25", "10-K"),
        *(d.fact(*p[:2], v * 1000, d.FY, "2026-02-25", "10-K") for p, v in zip([*q, this_year], [*again, 104]))])
    found = {i["period_end"]: i["value"] for i in get(period_types=["quarter"])}
    assert [found[p[1]] for p in q] == [v * 1000 for v in again]


def company(upstream, *numbers):
    """`numbers`: (tag, unit, start, end, value, filing). LAST is the first of the filings, d.FY the last."""
    upstream.submissions = d.submissions([LAST_10K, *d.FILINGS])
    upstream.facts = d.company_facts(Revenues=[])
    tags = upstream.facts["facts"]["us-gaap"]
    form = {LAST: ("2025-02-26", "10-K"), d.FY: ("2026-02-25", "10-K")}
    for tag, unit, start, end, value, filing in numbers:
        tags.setdefault(tag, {"units": {}})["units"].setdefault(unit, []).append(d.fact(start, end, value, filing, *form[filing]))


@pytest.mark.parametrize("old, new, kept", [
    (1_910_000, 223_334_000, False),            # Onto, 2023-02: the table of five years gives 2022 as 2019 too
    (4_208_000_000, 2_478_000_000, True),       # Johnson Controls, 2013-01: restated, met by chance three years later
])
def test_a_number_of_three_years_later(upstream, old, new, kept):
    early, year = ("2023-01-27", "2024-01-28"), (d.S, "2026-01-25")
    company(upstream, ("NetIncomeLoss", "USD", *early, old, LAST), ("NetIncomeLoss", "USD", *early, new, d.FY), ("NetIncomeLoss", "USD", *year, new, d.FY))
    found = {i["period_end"]: i["value"] for i in get(period_types=["annual"])}
    assert found == {early[1]: new if kept else old, year[1]: new}


@pytest.mark.parametrize("before, known, again, income, its_income, kept", [
    (0.38, 18_000_000, 0.16, 18_000_000, 7_500_000, False),     # Mercury Systems, 2020-08
    (0.38, 18_000_000, 0.16, 7_600_000, 7_500_000, True),       # with a restated net income (Benchmark Electronics, 2019-02)
    (0.38, 18_000_000, 0.19, 18_000_000, 9_000_000, True),      # after a split of two for one
    (2.42, 113_700_000, 1.94, 113_700_000, 111_000_000, True),  # a new way to count, for the other year too (Cogent Biosciences, 2025-02)
])
def test_earnings_per_share_of_another_year(upstream, before, known, again, income, its_income, kept):
    first, later = LAST_QUARTERS[0][:2], (d.S, "2025-04-27")
    shares = "WeightedAverageNumberOfDilutedSharesOutstanding"
    company(upstream, ("NetIncomeLoss", "USD", *first, known, LAST), (shares, "shares", *first, 47_000_000, LAST),
            ("EarningsPerShareDiluted", "USD/shares", *first, before, LAST), ("NetIncomeLoss", "USD", *first, income, d.FY),
            ("EarningsPerShareDiluted", "USD/shares", *first, again, d.FY), ("EarningsPerShareDiluted", "USD/shares", *later, again, d.FY),
            ("NetIncomeLoss", "USD", *later, its_income, d.FY), (shares, "shares", *later, 47_000_000, d.FY))
    found = {i["period_end"]: i["value"] for i in get(period_types=["quarter"]) if i["metric"] == "eps_diluted"}
    assert found == {first[1]: again if kept else before, later[1]: again}


def test_the_period_a_wrong_number_was_copied_from_stays(upstream):
    """Joint, 2025-08: the amended report gives 2024, restated, as 2022 too."""
    early, year = ("2022-01-31", "2023-01-29"), ("2024-01-29", "2025-01-26")
    company(upstream, ("NetIncomeLoss", "USD", *early, 627_111, LAST), ("NetIncomeLoss", "USD", *year, -5_530_222, LAST),
            ("NetIncomeLoss", "USD", *early, -5_797_333, d.FY), ("NetIncomeLoss", "USD", *year, -5_797_333, d.FY))
    found = {(i["period_end"], i["value"]) for i in get(period_types=["annual"])}
    assert found == {(early[1], 627_111), (year[1], -5_797_333)}
