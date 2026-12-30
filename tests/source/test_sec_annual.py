"""app/sec_annual_report.py, app/sec_annual_filings.py, app/sec_places.py: Item 1 and Exhibit 21. Invented data; nothing is sent."""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from app import sec_annual_filings as annual, sec_annual_report as report, sec_client, sec_edgar_source as edgar, sec_places
from app.errors import UpstreamFetchError
from tests.source import sec_data as d

ORIGINAL, AMENDED, OLD = d.accession(1), d.accession(2), d.accession(3)
LONG = "We design example parts in many places. " * 60
TOC = "<p>PART I</p><table><tr><td>Item 1.</td><td>Business</td><td>3</td></tr><tr><td>Item 1A.</td><td>Risk Factors</td><td>9</td></tr></table>"


def page(body: str) -> bytes:
    return f"<html><body>{body}</body></html>".encode()


ANNUAL = page(TOC + f"<p>Item 1. Business</p><p>{LONG}</p><p>7</p><p>Table of Contents</p><p>As Item 1A says, risks exist.</p>"
              f"<p>Item 1. Business (Continued)</p><p>The end.</p><p>Item 1A. Risk Factors</p><p>Risky.</p>")
LIST = page("<p>Exhibit 21</p><p>SUBSIDIARIES OF EXAMPLE DEVICES, INC.</p><table><tr><td>Name</td><td>Jurisdiction</td></tr>"
            "<tr><td>Exampledev Taiwan Ltd. (1)</td><td>(a)</td><td>Taiwan, R.O.C.</td><td>100%</td></tr>"
            "<tr><td>Exampledev GmbH</td><td>Munich, Germany</td></tr></table>")


# ---------- Item 1 ----------
def test_the_section_not_the_table_of_contents():
    found = report.business_section(ANNUAL)
    assert (found["status"], found["heading"], found["next_heading"]) == ("extracted", "Item 1. Business", "Item 1A. Risk Factors")
    assert found["text"].splitlines() == [LONG.strip(), "As Item 1A says, risks exist.", "The end."]


@pytest.mark.parametrize("start, end, status", [
    ("<p>ITEM 1</p><p>BUSINESS</p>", "<p>ITEM 2</p><p>PROPERTIES</p>", "extracted"),
    ("<p>PART I. ITEM I. BUSINESS.</p>", "<p>PART II</p>", "extracted"),
    ("<p>Item 1 — Description of Business</p>", "<p>Item 1B — Unresolved Staff Comments</p>", "extracted"),
    ("<p>Items 1 and 2. Business and Properties</p><p>Item 2. Properties are shown above.</p>", "<p>Item 3. Legal Proceedings</p>", "combined")])
def test_headings(start, end, status):
    found = report.business_section(page(f"{start}<p>{LONG}</p>{end}<p>more</p>"))
    assert found["status"] == status and LONG.strip() in found["text"] and "more" not in found["text"]


@pytest.mark.parametrize("body, status", [
    (TOC, "index_only"), ("<p>We amend Part III only.</p>", "not_found"),
    ("<p>Item 1. Business</p><p>The information is incorporated by reference to pages 3 to 20 of the annual report to shareholders.</p><p>Item 2. Properties</p>",
     "refers_elsewhere"),
    (f"<p>Item 1. Business</p><p>{LONG}</p>", "not_found")])                       # no end: how far it goes is unknown
def test_what_cannot_be_cut_out_has_a_reason_and_no_text(body, status):
    found = report.business_section(page(body))
    assert (found["status"], found["text"], found["text_length"]) == (status, None, 0)


def test_plain_text_with_the_tags_of_old_filings():
    raw = f"<PAGE> 3\n\nITEM 1.  BUSINESS\n{LONG}\n<TABLE><S><C>\nA   1\n</TABLE>\nITEM 2.  PROPERTIES\nNone.\n".encode()
    assert not report.is_html(raw)
    found = report.business_section(raw)
    assert found["status"] == "extracted" and "None." not in found["text"]


# ---------- Exhibit 21 ----------
def names(raw: bytes) -> list[tuple]:
    return [(i["name"], i["country"]) for i in report.subsidiaries(raw)["items"]]


def test_a_table():
    found = report.subsidiaries(LIST)
    assert names(LIST) == [("Exampledev Taiwan Ltd.", "Taiwan"), ("Exampledev GmbH", "Germany")]
    assert (found["status"], found["without_place"], found["partial_list"]) == ("extracted", 0, False)
    assert found["items"][0]["place_text"] == "Taiwan, R.O.C."


@pytest.mark.parametrize("raw, expected", [
    (page("<table><tr><td>COUNTRY</td><td>SUBSIDIARY</td></tr><tr><td>TAIWAN</td><td>Alpha Ltd.</td></tr><tr><td>Beta Ltd., Taiwan Branch</td></tr>"
          "<tr><td>THAILAND</td><td>Gamma Limited</td></tr></table>"), [("Alpha Ltd.", "Taiwan"), ("Beta Ltd., Taiwan Branch", "Taiwan"), ("Gamma Limited", "Thailand")]),
    (page("<p>Delaware</p><p>Alpha, Inc.</p><p>Beta LLC</p><p>Japan</p><p>Gamma K.K.</p>"), [("Alpha, Inc.", "United States"), ("Beta LLC", "United States"), ("Gamma K.K.", "Japan")]),
    (page("<p>Alpha, Inc.</p><p>Delaware</p><p>Gamma K.K.</p><p>Japan</p>"), [("Alpha, Inc.", "United States"), ("Gamma K.K.", "Japan")]),
    (page("<p>1. Alpha GmbH, a German limited liability company, is a subsidiary of Delta.</p><p>Beta Co., Ltd., a corporation organized under the laws of the Republic of China</p>"
          "<p>Gamma Inc. {Delaware}</p>"), [("Alpha GmbH", "Germany"), ("Beta Co., Ltd.", "Taiwan"), ("Gamma Inc.", "United States")]),
    (b"SUBSIDIARIES\n\n  Alpha, Inc. ......... Delaware\n  Beta Company Limited     Hong Kong   51%\n  Unknown Place Ltd.       Atlantis\n",
     [("Alpha, Inc.", "United States"), ("Beta Company Limited", "Hong Kong"), ("Unknown Place Ltd.", None)]),
    (page("<p>Alpha Pte Ltd Singapore</p><p>Beta (Holdings) Pty. Ltd. New Zealand</p>"), [("Alpha Pte Ltd", "Singapore"), ("Beta (Holdings) Pty. Ltd.", "New Zealand")]),
    (b"  Alpha Power Semiconductor     Taiwan    100%\n  Corporation\n  Beta International     France\n  Services, Inc.\n  Gamma Operations Netherlands,\n  Inc.     Delaware\n  Delta Co., Ltd.   Japan\n  Epsilon Ltd.\n",
     [("Alpha Power Semiconductor Corporation", "Taiwan"), ("Beta International Services, Inc.", "France"), ("Gamma Operations Netherlands, Inc.", "United States"),
      ("Delta Co., Ltd.", "Japan"), ("Epsilon Ltd.", None)]),
    (page("<p>Alpha Ltd.Korea</p><p>Owned 50% by Alpha Ltd.</p>"), [("Alpha Ltd.", "South Korea")]),
    (page("<table><tr><td>Alpha, LLC</td><td>a Delaware limited liability company (Parent)</td></tr></table>"), [("Alpha, LLC", "United States")]),
    (page("<table><tr><td>Alpha Corporation 12 Any Street</td><td>Beta Limited 3 Other Road</td></tr></table>"), [("Alpha Corporation", None), ("Beta Limited", None)]),
    (page("<table><tr><td>Alpha GmbH (Germany) (50%)</td><td>Beta S.A. (France)</td></tr></table>"), [("Alpha GmbH", "Germany"), ("Beta S.A.", "France")])])
def test_other_layouts(raw, expected):
    assert names(raw) == expected


def test_an_empty_answer_says_why():
    assert report.subsidiaries(page("<p>The registrant has no subsidiaries.</p>"))["status"] == "no_subsidiaries"
    assert report.subsidiaries(page("<p>See the chart.</p>"))["status"] == "no_names"
    assert report.subsidiaries(page("<p>The names have been omitted.</p>"))["status"] == "names_omitted"
    block = "Alpha Holdings International Company Limited Hong Kong " * 9
    assert report.subsidiaries(page(f"<p>{block}</p>"))["status"] == "no_names"
    assert report.subsidiaries(page(f"<p>First, Inc.</p><p>{block}</p>"))["status"] == "partly_read"
    assert report.subsidiaries(page("<p>Alpha, Inc. (Delaware)</p><p>Names are omitted under Item 601(b)(21).</p>"))["partial_list"]


@pytest.mark.parametrize("written, country", [
    ("Taiwan", "Taiwan"), ("Republic of China", "Taiwan"), ("People’s Republic of China", "China"), ("P.R.C.", "China"), ("DE", "United States"), ("de", None),
    ("State of Delaware", "United States"), ("Georgia", ""), ("USA (Delaware)", "United States"), ("UK - Scotland", "United Kingdom"),
    ("(Organized in Mexico)", "Mexico"), ("(Hefei, P.R.C.)", "China"), ("United States – Georgia", "United States"), ("Durban, South Africa", "South Africa"), ("Alpha Ltd.", None)])
def test_places(written, country):
    found = sec_places.find(written)
    assert (found and found[1]) == country


# ---------- documents ----------
def index(*documents) -> bytes:
    rows = "".join(f'<tr><td>1</td><td>{kind}</td><td><a href="{href}">x</a></td><td>{kind}</td><td>10</td></tr>' for kind, href in documents)
    return page(f"<table>{rows}</table>")


def test_both_forms_of_the_index_page():
    html = index(("10-K", "/ix?doc=/Archives/edgar/data/1/2/a.htm"), ("EX-21", "/Archives/edgar/data/1/2/"))
    xml = (b'<?xml version="1.0" encoding="UTF-8"?><files><file><seq>1</seq><type>10-K</type><doc>a.htm</doc>'
           b"<doc-href>https://www.sec.gov/ix?doc=/Archives/edgar/data/0000000001/2/a.htm</doc-href></file></files>")
    expected = [{"type": "10-K", "document": "a.htm", "url": "https://www.sec.gov/Archives/edgar/data/1/2/a.htm"}]
    assert report.filing_documents(html) == report.filing_documents(xml) == expected
    with pytest.raises(ValueError):
        report.filing_documents(page("<p>Try again later</p>"))


@pytest.fixture
def site(monkeypatch, tmp_path):
    pages: dict = {}

    async def fetch(url, **kwargs):
        name = url.rsplit("/", 1)[1]
        if isinstance(pages[name], Exception):
            raise pages[name]
        return pages[name]

    folder = "/Archives/edgar/data/1/x/"
    pages |= {f"{ORIGINAL}-index.htm": index(("10-K", folder + "a.htm"), ("EX-21.1", folder + "ex21.htm")), "a.htm": ANNUAL, "ex21.htm": LIST,
              f"{AMENDED}-index.htm": index(("10-K/A", folder + "b.htm")), "b.htm": page("<p>We amend Part III only.</p>"),
              f"{OLD}-index.htm": index(("EX-21", folder), ("", f"{folder}{OLD}.txt")),
              f"{OLD}.txt": (f"<DOCUMENT>\n<TYPE>10-K405\n<TEXT>\nITEM 1. BUSINESS\n\n{LONG}\n\nITEM 2. PROPERTIES\n</TEXT>\n</DOCUMENT>\n"
                             "<DOCUMENT>\n<TYPE>EX-21\n<TEXT>\nAlpha, Inc.    Delaware\n</TEXT>\n</DOCUMENT>\n").encode()}
    monkeypatch.setattr(sec_client, "fetch", fetch)
    monkeypatch.setattr(edgar, "_now", lambda: datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8))))
    monkeypatch.setattr(edgar, "STORE_DIR", tmp_path / "store")
    company = lambda cik, ticker: edgar.ScopeCompany(cik, ticker, ticker, "g", "n")  # noqa: E731
    companies = {1: company(1, "EXDV"), 2: company(2, "FRGN"), 3: company(3, "WAIT")}
    for module in (edgar, annual):
        monkeypatch.setattr(module, "scope", lambda: companies)
    store = lambda cik, rows: (lambda body: edgar._store(cik, edgar.parse_profile(body), edgar.parse_filings([body["filings"]["recent"]]), {}))(d.submissions(rows))  # noqa: E731
    store(1, [(ORIGINAL, "10-K", "2026-02-25", "2026-01-25", "2026-02-25T21:30:00.000Z", ""), (AMENDED, "10-K/A", "2026-04-01", "2026-01-25", "2026-04-01T20:30:00.000Z", ""),
              (OLD, "10-K405", "1998-03-02", "1997-12-31", "1998-03-02T20:30:00.000Z", "")])
    store(2, [(d.accession(9), "20-F", "2026-03-01", "2025-12-31", "2026-03-01T20:30:00.000Z", "")])
    return pages


def read_all(day: str = "2026-12-26") -> None:
    async def run():
        for cik, accession in annual.plan():
            annual.store(cik, {accession: annual.read_parts(await annual.read_filing(cik, accession))}, date.fromisoformat(day))
    asyncio.run(run())


def statuses(part: str) -> dict:
    return {r["accession_number"]: r["status"] for r in annual._rows(1, part)}


def test_every_filing_has_an_answer(site):
    assert annual.list_updates() == {"count": 0, "updates": [], "companies_in_scope": 3, "not_read": ["EXDV", "WAIT"], "no_10k": ["FRGN"]}
    read_all()
    assert statuses("business") == {OLD: "extracted", ORIGINAL: "extracted", AMENDED: "not_found"}
    assert statuses("subsidiaries") == {OLD: "extracted", ORIGINAL: "extracted", AMENDED: "no_exhibit"}
    assert annual.plan() == []


def test_an_amendment_never_replaces_the_original(site):
    read_all()
    ask = lambda day, **kw: annual.get_report(1, date.fromisoformat(day), "business", **kw)  # noqa: E731
    # Accepted 2026-02-25 16:30 in New York: public in Taipei on the 26th.
    assert ask("2026-02-25")["report"]["accession_number"] == OLD and ask("2026-02-26")["report"]["accession_number"] == ORIGINAL
    assert ask("2026-03-31")["amendments"] == []
    later = ask("2026-12-26")
    assert later["report"]["accession_number"] == ORIGINAL and [a["accession_number"] for a in later["amendments"]] == [AMENDED]
    assert ask("2026-12-26", accession=AMENDED)["report"]["status"] == "not_found"
    with pytest.raises(edgar.NoData):
        ask("2026-03-01", accession=AMENDED)


def test_a_failed_download_is_not_a_missing_exhibit_and_is_tried_again(site):
    good = site["ex21.htm"]
    site["ex21.htm"] = UpstreamFetchError("SEC: HTTP 500")
    read_all()
    assert statuses("subsidiaries")[ORIGINAL] == "download_failed"
    assert annual.plan() == [(1, ORIGINAL)]
    site["ex21.htm"] = good
    read_all("2026-12-27")
    assert statuses("subsidiaries")[ORIGINAL] == "extracted"
    assert {r["accession_number"]: r["obtained_date"] for r in annual._rows(1, "business")}[OLD] == "2026-12-26"


def test_an_index_page_that_cannot_be_read_is_a_failure(site):
    site[f"{ORIGINAL}-index.htm"] = page("<p>Try again later</p>")
    read_all()
    assert statuses("subsidiaries")[ORIGINAL] == statuses("business")[ORIGINAL] == "download_failed"


def test_a_refusal_stops_the_scan(site):
    site["a.htm"] = sec_client.SecBlocked("SEC: refused")
    with pytest.raises(sec_client.SecBlocked):
        asyncio.run(annual.read_filing(1, ORIGINAL))


def test_new_rules_read_everything_again_and_keep_the_day_of_what_did_not_change(site, monkeypatch):
    read_all()
    monkeypatch.setattr(annual, "RULES_VERSION", 99)
    assert len(annual.plan()) == 3
    read_all("2026-12-27")
    assert annual.plan() == [] and {r["obtained_date"] for r in annual._rows(1, "business")} == {"2026-12-26"}


def test_an_address_below_a_name_is_not_the_place_of_the_next_company():
    raw = b"  Alpha Taiwan Ltd.\n  30F-1, No. 8\n  Any 2nd Road\n  Kaohsiung, Taiwan\n  Republic of China\n\n  Beta Ltd.\n  505 Some Road\n  United Kingdom\n\n  Gamma B.V.\n"
    assert names(raw) == [("Alpha Taiwan Ltd.", None), ("Beta Ltd.", None), ("Gamma B.V.", None)]


def test_business_without_an_item_number():
    text = "\n\n".join(["Item 1. Business .... 1", "Item 2. Properties .... 9", "BUSINESS", "The company makes things. " * 90, "PROPERTIES", "It rents an office."])
    section = report.business_section(text.encode())
    assert section["status"] == "extracted" and section["text"].startswith("The company makes") and "office" not in section["text"]


@pytest.mark.parametrize("line, expected", [
    ("Alpha, Inc., a wholly owned Delaware corporation", ("Alpha, Inc.", "United States")), ("Alpha Circuit SDN BHD, (Malaysia)", ("Alpha Circuit SDN BHD", "Malaysia")),
    ("PT Alpha Indonesia (Indonesia) (51%)", ("PT Alpha Indonesia", "Indonesia")), ("41.6% of Alpha Taiwan Corp., organized under the laws of the Republic of China", ("Alpha Taiwan Corp.", "Taiwan"))])
def test_one_line_descriptions(line, expected):
    assert names(page(f"<p>{line}</p>")) == [expected]


@pytest.mark.parametrize("lines, expected", [
    (["Alpha GmbH", "(Incorporated in Germany)", "Alpha Australia | Ltd", "(Incorporated in Australia)", "Alpha FSC", "(Incorporated in Barbados)", "Beta B.V.", "(Incorporated in the Netherlands)"],
     [("Alpha GmbH", "Germany"), ("Alpha Australia Ltd", "Australia"), ("Alpha FSC", "Barbados"), ("Beta B.V.", "Netherlands")]),
    (["Registrant, Inc.", "Taiwan", "Alpha Ltd.", "Beta Ltd.", "Japan", "Gamma K.K."], [("Alpha Ltd.", "Taiwan"), ("Beta Ltd.", "Taiwan"), ("Gamma K.K.", "Japan")]),
    (["Alpha Inc.,", "a Delaware corporation", "Alpha Pty Ltd", "Alpha K.K."], [("Alpha Inc.", "United States"), ("Alpha Pty Ltd", None), ("Alpha K.K.", None)]),
    (["Cayman Islands | Alpha Finance Ltd.", "Chile | Alpha Security S.A. (Chile)", "Beta S.A.", "China | Gamma Co. Ltd"],
     [("Alpha Finance Ltd.", "Cayman Islands"), ("Alpha Security S.A.", "Chile"), ("Beta S.A.", "Chile"), ("Gamma Co. Ltd", "China")]),
    (["Australia cont. | Alpha Pty Limited", "Beta Pty Limited", "Austria | Alpha GesmbH", "Gamma Ltd.", "Chile | Delta Servicios", "Epsilon S.A.", "Peru | Zeta S.A."],
     [("Alpha Pty Limited", "Australia"), ("Beta Pty Limited", "Australia"), ("Alpha GesmbH", "Austria"), ("Gamma Ltd.", "Austria"),
      ("Delta Servicios", "Chile"), ("Epsilon S.A.", "Chile"), ("Zeta S.A.", "Peru")]),
    (["Alpha, Inc.", "1 Example Road", "Austin, TX 78701", "Beta, Inc."], [("Alpha, Inc.", None), ("Beta, Inc.", None)]),
    (["JAPAN", "Alpha K.K.", "Beta K.K.", "MACAO SPECIAL ADMINISTRATIVE REGION", "Gamma Ltd.", "KINGDOM OF NOWHERE", "Delta Ltd.", "GERMANY", "Epsilon GmbH"],
     [("Alpha K.K.", "Japan"), ("Beta K.K.", "Japan"), ("Gamma Ltd.", "Macau"), ("Delta Ltd.", None), ("Epsilon GmbH", "Germany")]),
    (["Alpha One, LLC | DE", "Alpha of the South, Inc. | CO"], [("Alpha One, LLC", "United States"), ("Alpha of the South, Inc.", "United States")]),
    (["Alpha Ltd.", "Canada", "Gamma Ltd.", "Japan", "Delta Ltd."], [("Alpha Ltd.", None), ("Gamma Ltd.", None), ("Delta Ltd.", None)])])
def test_places_on_their_own_lines_are_never_moved_by_one(lines, expected):
    rows = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in line.split(" | ")) + "</tr>" for line in lines)
    assert names(page(f"<table>{rows}</table>")) == expected


def test_companies_in_a_paragraph():
    first = "Alpha Trading, Inc. (AT), a British Virgin Islands corporation, is a wholly-owned subsidiary of the Company. AT and its subsidiaries, "
    last = " do business under their own names. The Company consolidates AT in its financial statements."
    listed = ("Alpha Asia Pte. Ltd., incorporated in Singapore, Alpha (UK) Limited, incorporated in the United Kingdom; Beta LLC, registered under the laws of the State of California; "
              "Alpha Technologies, T.Y.K., incorporated in Japan, Alpha Communication Ltd., incorporated in Taiwan and Alpha GmbH, incorporated in Germany,")
    answer = report.subsidiaries(page(f"<p>Exhibit 21</p><p>{first}{listed}{last}</p>"))
    assert [(i["name"], i["place"]) for i in answer["items"]] == [
        ("Alpha Trading, Inc. (AT)", "British Virgin Islands"), ("Alpha Asia Pte. Ltd.", "Singapore"), ("Alpha (UK) Limited", "United Kingdom"), ("Beta LLC", "California"),
        ("Alpha Technologies, T.Y.K.", "Japan"), ("Alpha Communication Ltd.", "Taiwan"), ("Alpha GmbH", "Germany")]
    assert answer["status"] == "extracted"
    unknown = report.subsidiaries(page(f"<p>{first}{listed.replace('Taiwan', 'Nowhereland')}{last}</p>"))
    assert (unknown["status"], unknown["count"]) == ("partly_read", 6)


def test_far_fewer_rows_than_companies_is_not_a_full_list():
    text = "The Company holds shares in " + ", ".join(f"Alpha {n} Ltd. of the {n}th group" for n in range(1, 13)) + ", which are described elsewhere."
    answer = report.subsidiaries(page(f"<p>Beta, Inc., a Delaware corporation</p><p>{text}</p>"))
    assert (answer["status"], answer["count"]) == ("partly_read", 1)


def test_several_companies_in_one_cell_is_not_a_full_list():
    table = "<table><tr><td>Name</td><td>Jurisdiction</td></tr><tr><td>Alpha, Inc.</td><td>Delaware</td></tr><tr><td>{}</td><td>{}</td></tr></table>"
    joined = report.subsidiaries(page(table.format("Beta, Inc. Gamma Corporation Delta GmbH", "Delaware Delaware Germany")))
    assert (joined["status"], joined["count"]) == ("partly_read", 2)
    for name in ("Beta (Hong Kong) Limited Taiwan Branch (f/k/a Beta Limited Gamma Limited Taiwan Branch)", "Beta Corporation Ukraine Limited Liability Company", "Beta-Technik GmbH Verwaltungs GmbH"):
        assert report.subsidiaries(page(table.format(name, "Taiwan")))["status"] == "extracted", name


def test_the_owner_on_every_line_is_not_a_missing_company():
    rows = "".join(f"<p>Alpha {n} Ltd., a Taiwan corporation, is a subsidiary 50% owned by Beta Corporation and 50% owned by Beta Holdings, Inc.</p>" for n in "ABCD")
    answer = report.subsidiaries(page(rows))
    assert (answer["status"], answer["count"]) == ("extracted", 4)


def test_an_owner_with_one_subsidiary_in_a_paragraph():
    text = ("Alpha, Inc. (Alpha), a California corporation, is a wholly-owned subsidiary of the Company. Alpha and its subsidiary, Alpha Japan, Inc., incorporated in Japan, "
            "do business under their own names. The Company consolidates Alpha in its financial statements.")
    assert [(i["name"], i["place"]) for i in report.subsidiaries(page(f"<p>{text}</p>"))["items"]] == [("Alpha, Inc. (Alpha)", "California"), ("Alpha Japan, Inc.", "Japan")]


def test_names_tell_which_way_places_on_their_own_lines_are_read():
    lines = ["Alpha Holding Inc.", "Canada", "Alpha Canada Ltd.", "Beta Canada Ltd.", "Germany", "Alpha GmbH", "Japan", "Alpha K.K.", "Beta K.K."]
    assert names(page("".join(f"<p>{x}</p>" for x in lines)))[-5:] == [
        ("Alpha Canada Ltd.", "Canada"), ("Beta Canada Ltd.", "Canada"), ("Alpha GmbH", "Germany"), ("Alpha K.K.", "Japan"), ("Beta K.K.", "Japan")]
    wrong = ["Italy", "Alpha GmbH", "France", "Beta K.K.", "Chile", "Gamma Sdn. Bhd.", "Peru", "Delta Oy"]     # neither way fits: no place at all
    assert {place for _, place in names(page("".join(f"<p>{x}</p>" for x in wrong)))} == {None}


def test_two_filer_categories_are_joined_as_text_even_in_files_stored_earlier(site):
    path = edgar._folder(1) / "profile" / "2026-12-26.json"
    edgar._write(path, {**edgar._read(path), "filer_category": "Accelerated filer<br>Smaller reporting company"})
    assert edgar.get_update(1, date(2026, 12, 26), "profile")["items"][0]["filer_category"] == "Accelerated filer; Smaller reporting company"
