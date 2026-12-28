"""app/sec_cover_pages.py with invented pages in the layouts of sec.gov: the shares of every class, on one day, in single shares."""
import asyncio

import pytest

from app import sec_cover_pages as src, sec_edgar_source as edgar, us_valuation
from app.sec_client import SecNotFound
from tests.source import sec_data as d

LINK = """<td class="pl"><a onclick="Show.showAR( this, 'defref_dei_EntityCommonStockSharesOutstanding', window );">Entity Common Stock, Shares Outstanding</a></td>"""
EMPTY = '<td class="text">&#160;<span></span></td>'
HIDDEN = '<span style="display:none;white-space:normal;">dei_EntityCommonStockSharesOutstanding<br>= us-gaap_CommonClassAMember 7</span>'


def page(*rows, title="Cover page - shares", days=("Mar. 31, 2020", "Apr. 20, 2020")):
    """rows: the cells after the label."""
    head = f'<tr><th class="tl" colspan="1" rowspan="2"><div><strong>{title}</strong></div></th><th class="th" colspan="1">3 Months Ended</th></tr>'
    head += "<tr>" + "".join(f'<th class="th"><div>{day}</div></th>' for day in days) + "</tr>"
    body = "".join(f"<tr>{LINK}{''.join(cells)}</tr>" for cells in rows)
    return f'<table class="report">{head}{body}</table><div style="display: none;">{LINK}<td>99</td></div>'


def cell(text):
    return f'<td class="nump">{text}<span></span></td>'


@pytest.mark.parametrize("body, counts, day", [
    (page([EMPTY, cell("1,200,000")], [EMPTY, cell("300,000")]), [1_200_000, 300_000], "2020-04-20"),
    (page([EMPTY, cell("1,200")], [EMPTY, cell("300")], title="Cover - shares<br> shares in Thousands"), [1_200_000, 300_000], "2020-04-20"),
    (page([EMPTY, cell("1,200")], title="Cover (USD $)<br>In Millions, except Share data"), [1_200], "2020-04-20"),          # only the dollars
    (page([EMPTY, cell("1,500")], [EMPTY, cell("300")], [EMPTY, cell("1,200")]), [300, 1_200], "2020-04-20"),                # the total and its parts
    (page([EMPTY, '<td class="fn"></td>', cell(f"<a>1,200</a>{HIDDEN}")]), [1_200], "2020-04-20"),                           # a footnote column
    (page([cell("1,200")], [cell("300")], title="Cover - Mar. 31, 2020 - shares", days=("Total",)), [1_200, 300], "2020-03-31"),
    (page([cell("900"), cell("1,200")], [EMPTY, cell("300")]), [1_200, 300], "2020-04-20"),                                  # two days
    ("<html>no table</html>", [], None),
])
def test_html(body, counts, day):
    assert src.parse(body) == {"date": day, "counts": counts}


def test_the_layout_until_2011():
    def column(*labels):
        return "<Column>" + "".join(f'<Label Id="{n}" Label="{text}" />' for n, text in enumerate(labels, 1)) + "</Column>"
    cells = "".join(f"<Cell><NumericAmount>{n}</NumericAmount></Cell>" for n in (0, 1200, 300))
    body = ("\ufeff<?xml version='1.0'?>" + column("3 Months Ended", "Mar. 31, 2010") + column("Class A", "4/20/2010") + column("Apr. 20, 2010", "Class B")
            + f"<Row><ElementName>dei_EntityCommonStockSharesOutstanding</ElementName><Cells>{cells}</Cells></Row>")
    assert src.parse(body) == {"date": "2010-04-20", "counts": [1200, 300]}


@pytest.fixture()
def company(tmp_path, monkeypatch):
    """One 10-Q without a share count upstream."""
    monkeypatch.setattr(edgar, "STORE_DIR", tmp_path)
    monkeypatch.setattr(edgar, "stored_filings", lambda cik: [
        {"accession_number": d.Q1, "form": "10-Q", "filing_date": "2020-05-01", "available_at": "2020-05-02T05:00:00", "available_date": "2020-05-02"}])
    facts = {"us-gaap:Assets": {"USD": [[None, "2020-03-31", 5, d.Q1, "2020-05-01", "10-Q"]]}}
    edgar._write(edgar._folder(1) / "facts.json.gz", facts)
    return facts


def test_reads_only_what_upstream_does_not_have(company):
    assert src.plan(1) == [d.Q1]
    src.store(1, {d.Q1: {"date": None, "counts": []}})
    assert src.plan(1) == []                                        # a page without a count is not asked for again
    company[edgar.COVER_SHARES] = {"shares": [[None, "2020-04-20", 9, d.Q1, "2020-05-01", "10-Q"]]}
    (edgar._folder(1) / "covers.json.gz").unlink()
    edgar._write(edgar._folder(1) / "facts.json.gz", company)
    assert src.plan(1) == []


def test_the_sum_of_the_classes_is_the_share_count(company):
    src.store(1, {d.Q1: {"date": "2020-04-20", "counts": [1200, 300]}})
    row, = edgar.valuation_facts(1)
    assert (row["metric"], row["value"], row["classes"], row["period_end"], row["available_date"]) == ("cover_shares", 1500, 2, "2020-04-20", "2020-05-02")


def test_a_report_without_a_page(monkeypatch):
    asked = []

    async def fetch(url, cache_key):
        asked.append(url.rsplit("/", 1)[1])
        raise SecNotFound(url)

    monkeypatch.setattr(src.sec_client, "fetch", fetch)
    assert asyncio.run(src.read(1, d.Q1)) == {"date": None, "counts": []} and asked == ["R1.htm", "R1.xml"]


def test_lists_name_companies_in_scope():
    tickers = {row.ticker for row in edgar.scope().values()}
    assert src.READ_ALWAYS | us_valuation.ONE_CLASS | us_valuation.LIKE_DOMESTIC <= tickers
