"""app/sec_statement_pages.py with invented pages in the layout of sec.gov: only the newest year, in the currency of the column."""
import asyncio

import pytest

from app import sec_edgar_source as edgar, sec_statement_pages as src
from app.sec_client import SecNotFound


def row(concept, *cells):
    label = f"""<td class="pl"><a onclick="Show.showAR( this, 'defref_{concept}', window );">x</a></td>"""
    return f"<tr>{label}{''.join(f'<td class=\"nump\">{c}<span></span></td>' for c in cells)}</tr>"


def page(title, columns, *rows, months="12 Months Ended"):
    head = f'<tr><th class="tl" colspan="1"><div><strong>{title}</strong></div></th><th class="th" colspan="2">{months}</th></tr>' if months else \
        f'<tr><th class="tl"><div>{title}</div></th></tr>'
    return f'<table class="report">{head}<tr>{"".join(f"<th class=\"th\"><div>{c}</div></th>" for c in columns)}</tr>{"".join(rows)}</table>'


COLUMNS = ("Dec. 31, 2019<br> TWD ($)<br> $ / shares", "Dec. 31, 2019<br> USD ($)<br> $ / shares", "Dec. 31, 2018<br> TWD ($)<br> $ / shares")
INCOME = page("INCOME - TWD ($) $ in Millions", COLUMNS, row("ifrs-full_Revenue", "$ 1,000", "$ 33", "900"),
              row("ifrs-full_ProfitLossAttributableToOwnersOfParent", "$ (200)", "(7)", "100"),
              row("ifrs-full_DilutedEarningsLossPerShare", "$ (2.50)", "(0.08)", "1.2"), row("ifrs-full_DilutedEarningsLossPerShare", "$ (12.5)", "(0.4)", "6"))
BALANCE = page("BALANCE - TWD ($) $ in Thousands", COLUMNS, row("ifrs-full_EquityAttributableToOwnersOfParent", "$ 5,000", "$ 160", "4"), months=None)


def test_income_statement():
    got = {(r["metric"], r["unit"]): (r["start"], r["end"], r["value"]) for r in src.parse(INCOME)}
    year = ("2019-01-01", "2019-12-31")
    assert got == {("revenue", "TWD"): (*year, 1000e6), ("revenue", "USD"): (*year, 33e6), ("net_income", "TWD"): (*year, -200e6),
                   ("net_income", "USD"): (*year, -7e6), ("eps_diluted", "TWD/shares"): (*year, -2.5), ("eps_diluted", "USD/shares"): (*year, -0.08)}


def test_balance_sheet():
    assert [(r["metric"], r["unit"], r["start"], r["value"]) for r in src.parse(BALANCE)] == [
        ("equity", "TWD", None, 5e6), ("equity", "USD", None, 160e3)]


@pytest.mark.parametrize("text", ["", "<html>no table</html>", page("Audit", ("Dec. 31, 2019",), row("dei_AuditorName", "x"))])
def test_other_pages_give_nothing(text):
    assert src.parse(text) == []


def test_read_stops_when_it_has_everything(monkeypatch):
    pages, asked = {"R2.htm": BALANCE, "R3.htm": INCOME}, []

    async def fetch(url, cache_key):
        asked.append(url.rsplit("/", 1)[1])
        if asked[-1] not in pages:
            raise SecNotFound(url)
        return pages[asked[-1]].encode()

    monkeypatch.setattr(src.sec_client, "fetch", fetch)
    assert {r["metric"] for r in asyncio.run(src.read(1, "0001-20-1"))} == {"equity", "revenue", "net_income", "eps_diluted"}
    assert asked == ["R2.htm", "R3.htm"]
    del pages["R3.htm"]
    assert {r["metric"] for r in asyncio.run(src.read(1, "0001-20-1"))} == {"equity"}


def test_only_annual_reports_without_numbers_upstream(monkeypatch, tmp_path):
    monkeypatch.setattr(edgar, "STORE_DIR", tmp_path)
    folder = edgar._folder(1)
    folder.mkdir(parents=True)
    concept = edgar.METRICS["net_income"][0]
    edgar._write(folder / "facts.json.gz", {concept: {"USD": [["2018-01-01", "2018-12-31", 5, "has", "2019-04-01", "20-F"]]}})
    filings = [{"accession_number": a, "form": form, "filing_date": "2020-04-01", "is_xbrl": True}
               for a, form in (("has", "20-F"), ("lacks", "20-F"), ("interim", "6-K"))]
    edgar._write(folder / "filings.json.gz", filings)
    monkeypatch.setattr(edgar, "stored_filings", lambda cik: filings)
    assert src.plan(1) == ["lacks"]
    src.store(1, {"lacks": src.parse(BALANCE)})
    assert src.plan(1) == [] and list(src.stored(1)) == ["lacks"]
    edgar._write(folder / "facts.json.gz", {concept: {"USD": [["2019-01-01", "2019-12-31", 5, "lacks", "2020-04-01", "20-F"]]}})
    assert src.stored(1) == {}                                                 # upstream has the numbers now
