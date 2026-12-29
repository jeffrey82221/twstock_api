"""app/sec_aliases.py and app/sec_filing_text.py: names, the two scans and their store. Invented data; nothing is sent."""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app import sec_aliases, sec_client, sec_edgar_source as edgar, sec_filing_text as text, sec_text_search
from app.errors import UpstreamFetchError
from app.sec_aliases import Alias
from tests.source import sec_data as d

D = date.fromisoformat
ANNUAL, EVENT = d.accession(1), d.accession(2)
NAMES = [{"stock_id": "9901", "company_name": "甲", "english_name": "EXAMPLETEK CO., LTD."},
         {"stock_id": "9902", "company_name": "乙", "english_name": "EXAMPLETEK NETWORKS CORPORATION"},
         {"stock_id": "9903", "company_name": "丙", "english_name": "TEAM PART INC."},
         {"stock_id": "9904", "company_name": "丁", "english_name": "OTHERCO LTD."}]
CURATED = (Alias("9901", "甲", "Exampletek", "short", "review"), Alias("9904", "丁", "OTHERCO", "exclude", "review"),
           Alias("9903", "丙", "2", "self", "SEC"))
PAGE = b"""<html><body><p>Item 1. Business</p><p>Our foundries include Exampletek and Alpha.</p>
<p>We license a design from Exampletek Networks Corp. in Taiwan.</p><p>Every team part inc. is checked by Team Part, Inc. staff.</p>
<p>Item 1A. Risk Factors</p><p>Exampletek could fail.</p></body></html>"""
FORM_8K = b"""<html><body><p>Item 1.01</p><p>Entry into a Material Definitive Agreement.</p><p>On June 1, 2026 the Company entered into
a Long-Term Supply Agreement with Alpha.</p><p>Item 9.01 Exhibits</p><p>10.1 Credit Agreement</p><p>SIGNATURE</p></body></html>"""


class Upstream:
    def __init__(self):
        self.now = datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8)))
        self.found = [self.hit(ANNUAL, "a.htm", "10-K", "2026-02-25")]
        self.pages = {"a.htm": PAGE, "doc.htm": FORM_8K}
        self.searches, self.fetched = [], []

    @staticmethod
    def hit(accession, document, kind, filed):
        return {"accession_number": accession, "document": document, "document_type": kind, "form": kind.split("/")[0],
                "filing_date": filed, "ciks": [1, 77], "url": f"https://www.sec.gov/{document}"}

    async def search_all(self, q, start, end, forms, ciks):
        self.searches.append((q, start.isoformat(), end.isoformat(), tuple(ciks)))
        if isinstance(self.found, Exception):
            raise self.found
        return [r for r in self.found if r["filing_date"] >= start.isoformat()]

    async def fetch(self, url, **kwargs):
        name = url.rsplit("/", 1)[1]
        self.fetched.append(name)
        if isinstance(self.pages[name], Exception):
            raise self.pages[name]
        return self.pages[name]


@pytest.fixture
def upstream(monkeypatch, tmp_path):
    fake = Upstream()
    monkeypatch.setattr(sec_text_search, "search_all", fake.search_all)
    monkeypatch.setattr(sec_client, "fetch", fake.fetch)
    monkeypatch.setattr(edgar, "_now", lambda: fake.now)
    monkeypatch.setattr(edgar, "STORE_DIR", tmp_path / "store")
    monkeypatch.setattr(sec_aliases, "curated", lambda: CURATED)
    company = lambda cik, ticker: edgar.ScopeCompany(cik, ticker, ticker, "g", "n")  # noqa: E731
    companies = {1: company(1, "EXDV"), 2: company(2, "SELF")}
    for module in (edgar, text):
        monkeypatch.setattr(module, "scope", lambda: companies)
    text._aliases.cache_clear()
    rows = [(ANNUAL, "10-K", "2026-02-25", "2026-01-25", "2026-02-25T21:30:00.000Z", ""),
            (EVENT, "8-K", "2026-06-02", "2026-06-01", "2026-06-02T20:30:00.000Z", "1.01,9.01"),
            (d.accession(3), "10-Q", "2026-05-20", "2026-04-26", "2026-05-20T20:30:00.000Z", "")]
    body = d.submissions(rows)
    edgar._store(1, edgar.parse_profile(body), edgar.parse_filings([body["filings"]["recent"]]), {})
    sec_aliases.save(text.alias_folder(), "2026-12-26", NAMES)
    return fake


def scan(fake):
    async def work():
        matcher, todo, state = await text.plan_mentions(edgar.taipei_today())
        entries = [await text.read_mentions(row, matcher) for row in todo]
        new = text.store_mentions(entries, edgar.taipei_today())
        text.finish_mentions(state, edgar.taipei_today())
        return len(todo), new

    return asyncio.run(work())


# ---------- names ----------
def test_registry_rows_are_matched_by_tax_number_and_keep_only_names():
    lines = ['"統一編號","廠商中文名稱","廠商英文名稱","代表人","電話號碼"', '"11111111","別家","SOMEBODY INC.","王","1"',
             '"22222222","甲","EXAMPLETEK  CO., LTD.","李","02-1"']
    company = {"22222222": {"stock_id": "9901", "company_name": "甲"}}
    assert sec_aliases.parse_registry(lines, company) == [{"stock_id": "9901", "company_name": "甲", "english_name": "EXAMPLETEK CO., LTD."}]


def test_build_drops_excluded_and_shared_names(monkeypatch):
    monkeypatch.setattr(sec_aliases, "curated", lambda: CURATED)
    rows = NAMES + [{"stock_id": "9905", "company_name": "戊", "english_name": "Team Part Corp."}]
    assert [(a.stock_id, a.alias, a.kind) for a in sec_aliases.build(rows)] == [
        ("9901", "Exampletek", "short"), ("9901", "EXAMPLETEK", "legal"), ("9902", "EXAMPLETEK NETWORKS", "legal")]


@pytest.mark.parametrize("alias, kind, sentence, matched", [
    ("GIGA PART TECHNOLOGY", "legal", "from Giga-Part Technology Co., Ltd. and", "Giga-Part Technology"),
    ("GIGA PART TECHNOLOGY", "legal", "from Giga-Part Technology in", None),
    ("TEAM PART", "legal", "our team part inc", None),
    ("TEAM PART", "legal", "Team Part (Taiwan) Inc.", "Team Part"),
    ("ABCD", "short", "at ABCD’s fab", "ABCD"),
    ("ABCD", "short", "at abcd or XABCD", None),
    ("A&B Power", "short", "A & B Power", "A & B Power"),
])
def test_how_a_name_matches(alias, kind, sentence, matched):
    found = [m.group() for m in sec_aliases.pattern(Alias("1", None, alias, kind, "t")).finditer(sentence)
             if sec_aliases.capitalised(m.group())]
    assert found == ([matched] if matched else [])


def test_the_curated_file_is_valid():
    sec_aliases.curated.cache_clear()
    rows = sec_aliases.curated()
    keys = [(r.stock_id, r.kind, r.alias.lower()) for r in rows]
    assert len(keys) == len(set(keys)) and len(rows) > 100
    assert set(sec_aliases.self_filers()) <= set(edgar.scope())
    assert sec_aliases.self_filers()[1122411] == {"2311", "3711"}        # ASE filed under its old stock_id until 2018


# ---------- mentions ----------
def test_a_scan_keeps_evidence_position_and_relation(upstream):
    assert scan(upstream) == (1, 4)
    rows = text.get_mentions(D("2026-12-26"))["items"]
    first, second = (r for r in rows if r["stock_id"] == "9901")
    third = next(r for r in rows if r["stock_id"] == "9902")            # the longer name wins over 9901's
    assert (first["stock_id"], first["relation"], first["relation_rule"], first["section"]) == ("9901", "supplier", "supplier_noun", "1")
    assert first["evidence"] == "Our foundries include Exampletek and Alpha."
    assert (first["paragraph_number"], first["paragraph_count"], first["mention_count"]) == (2, 6, 2)
    assert (second["section"], second["relation"], second["evidence_number"]) == ("1A", None, 2)
    assert (third["stock_id"], third["matched_text"], third["relation"]) == ("9902", "Exampletek Networks", None)
    assert first["available_date"] == "2026-02-26" and first["url"].endswith("a.htm")


def test_team_part_is_found_only_with_its_legal_suffix(upstream):
    matcher = text.Matcher(text.aliases())
    rows = text.read_document(PAGE, matcher, "10-K", "2026-02-25")
    assert [r["matched_text"] for r in rows if r["stock_id"] == "9903"] == ["Team Part"]


def test_nothing_is_known_before_the_filing(upstream):
    scan(upstream)
    assert text.get_mentions(D("2026-02-25"))["total"] == 0
    assert text.get_mentions(D("2026-02-26"), relations=["unclassified"], stock_id="9901")["total"] == 1


def test_searched_without_a_hit_is_not_the_same_as_not_searched(upstream):
    with pytest.raises(edgar.NoData):
        text.get_mentions(D("2026-12-26"))
    scan(upstream)
    scans = {r["accession_number"]: r for r in text.scans(1)}
    assert set(scans) == {ANNUAL, EVENT}                   # a 10-Q is not searched
    assert (scans[EVENT]["candidate_documents"], scans[EVENT]["companies_named"]) == (0, 0)
    assert scans[ANNUAL]["companies_named"] == 3


def test_a_failed_search_records_nothing(upstream):
    upstream.found = UpstreamFetchError("HTTP 500")
    with pytest.raises(UpstreamFetchError):
        scan(upstream)
    assert text.scans(1) == [] and text.list_updates()["not_searched"] == ["EXDV", "SELF"]


def test_an_unreadable_document_is_reported_and_only_a_failed_download_is_tried_again(upstream):
    upstream.found.append(upstream.hit(EVENT, "b.pdf", "EX-99", "2026-06-02"))
    upstream.pages["a.htm"] = UpstreamFetchError("HTTP 500")
    scan(upstream)
    assert {r["accession_number"]: r["unread_documents"] for r in text.scans(1)} == {ANNUAL: 1, EVENT: 1}
    upstream.pages["a.htm"], upstream.found = PAGE, []
    assert scan(upstream) == (1, 4)
    assert {r["accession_number"]: r["unread_documents"] for r in text.scans(1)} == {ANNUAL: 0, EVENT: 1}


def test_later_scans_search_recent_days_and_keep_the_first_date(upstream):
    scan(upstream)
    upstream.now += timedelta(days=30)
    upstream.searches.clear()
    assert scan(upstream) == (0, 0)
    assert [s[1] for s in upstream.searches] == ["2026-12-16"]
    # A new name: all years are searched for it, and only for it.
    sec_aliases.save(text.alias_folder(), "2027-01-25", [*NAMES, {"stock_id": "9906", "company_name": "己", "english_name": "Alpha Inc."}])
    upstream.searches.clear()
    assert scan(upstream) == (1, 0)
    assert upstream.searches[0][1] == "2001-01-01"
    assert upstream.searches[0][0].split(" OR ")[:2] == ['"Alpha co"', '"Alpha company"']     # one word: only with a suffix
    assert "Exampletek" not in upstream.searches[0][0]
    assert {m["obtained_date"] for m in text.mentions(1)} == {"2026-12-26"}
    assert text.list_updates()["updates"] == [{"cik": 1, "obtained_date": "2026-12-26"}]


def test_a_company_is_not_a_mention_in_its_own_filings(upstream, monkeypatch):
    monkeypatch.setattr(sec_aliases, "curated", lambda: (*CURATED, Alias("9901", "甲", "1", "self", "SEC")))
    scan(upstream)
    assert {m["stock_id"] for m in text.mentions(1)} == {"9902", "9903"}


def test_the_number_of_sentences_is_limited_and_said(upstream):
    page = "<html><body>" + "".join(f"<p>Exampletek note {n}.</p>" for n in range(9)) + "</body></html>"
    rows = text.read_document(page.encode(), text.Matcher(text.aliases()), "10-K", "2026-02-25")
    assert len(rows) == text.MAX_UNCLASSIFIED and {r["sentence_count"] for r in rows} == {9}


def test_contract_exhibits_get_no_relation(upstream):
    matcher = text.Matcher(text.aliases())
    for kind, relation in (("EX-10.2", None), ("EX-2", None), ("EX-13", "supplier"), ("EX-99.1", "supplier")):
        assert text.read_document(PAGE, matcher, kind, "2026-02-25")[0]["relation"] == relation


# ---------- agreements ----------
def test_agreements_follow_the_item_code(upstream):
    todo = text.plan_agreements()
    assert [(cik, f["accession_number"]) for cik, f in todo] == [(1, EVENT)]
    upstream.pages["doc.htm"] = UpstreamFetchError("HTTP 500")
    row = asyncio.run(text.fetch_agreement(todo[0][1]))
    assert row["status"] == "download_failed"
    text.store_agreements(1, {EVENT: row}, D("2026-12-26"))
    upstream.pages["doc.htm"] = FORM_8K
    text.store_agreements(1, {EVENT: asyncio.run(text.fetch_agreement(text.plan_agreements()[0][1]))}, D("2026-12-27"))
    assert text.plan_agreements() == []
    row = text.agreements(1)[0]
    assert (row["status"], row["agreement_type"], row["agreement_term"]) == ("extracted", "supply", "Long-Term Supply Agreement")
    assert row["excerpt"].startswith("On June 1, 2026 the Company") and "Credit" not in row["excerpt"]
    assert (row["available_date"], row["obtained_date"]) == ("2026-06-03", "2026-12-27")


@pytest.mark.parametrize("section, status, kind", [
    ("The information in Item 2.03 is incorporated herein by reference.", "refers_elsewhere", None),
    ("On May 1 the Company entered into an Agreement and Plan of Merger.", "extracted", "merger"),
    ("On May 1 the Company amended its revolving Credit Agreement.", "extracted", "financing"),
    ("The parties signed a memorandum about parts. " * 20, "extracted", None),
    ("", "not_found", None),
])
def test_read_agreement(section, status, kind):
    page = f"<html><body><p>Item 1.01 Entry into a Material Definitive Agreement.</p><p>{section}</p><p>Item 9.01</p></body></html>"
    row = text.read_agreement(page.encode())
    assert (row["status"], row["agreement_type"]) == (status, kind)


def test_updates_are_served_by_day_without_upstream(upstream):
    scan(upstream)
    upstream.searches.clear(), upstream.fetched.clear()
    assert text.list_updates()["count"] == 1
    assert text.get_update(1, D("2026-12-26"), "scans")["count"] == 2
    assert text.get_update(1, D("2026-12-26"), "agreements")["items"] == []
    with pytest.raises(edgar.NoData):
        text.get_update(1, D("2026-12-25"), "mentions")
    assert not upstream.searches and not upstream.fetched
    assert json.dumps(text.list_aliases("9901"))


@pytest.mark.parametrize("html, status, start", [
    ("<p>Item 1.01. Entry into a Material Definitive Agreement.</p><p>Item 2.03. Creation of a Direct Financial Obligation.</p>"
     "<p>On May 1 we signed a Credit Agreement.</p><p>Item 9.01 Exhibits</p><p>10.1</p>", "shared_section", "On May 1"),
    ("<p>Item 1.01 Entry into a Material Definitive Agreement</p><p>Item 9.01 Exhibits</p><p>10.1 Lease</p>", "not_found", None),
    ("<p>Item 1.01 Entry into a Material Definitive Agreement/</p><p>Item 2.03 Creation of a Direct Financial Obligation</p>"
     "<p>On May 2 we signed a Credit Agreement.</p>", "shared_section", "On May 2"),
    ("<p>Item 1.01 Entry into a Material Definitive Agreement and</p><p>Item 5.02 Appointment of Principal Officers</p>"
     "<p>On May 3 the Board met.</p>", "shared_section", "On May 3"),
    ("<p>Item 1.01. Entry into a Definitive Material Agreement.</p><p>Item 5.02. Appointment of Principal Officers.</p>"
     "<p>On May 4 the Board met.</p>", "shared_section", "On May 4"),
    ("<p>Item 1.01. Entry into a Definitive Material Agreement.</p><p>On May 5 the Board met.</p>", "extracted", "On May 5"),
    ("<p>SECTION 1.01 ENTRY INTO A MATERIAL DEFINITIVE AGREEMENT</p><p>On May 12 the Board met.</p>", "extracted", "On May 12"),
    ("<p>TABLE OF CONTENTS Item 1.01 Entry Into a Material Definitive Agreement. SIGNATURES 2</p><p>ITEM 1.01 ENTRY INTO A MATERIAL "
     "DEFINITIVE AGREEMENT. On May 13 the Board met. " + "x " * 200 + "ITEM 9.01 EXHIBITS</p>", "extracted", "On May 13"),
    ("<p>1.01 Entry into a Material Definitive Agreement</p><p>On May 15 the Board met.</p>", "extracted", "On May 15"),
    ("<p>Item 1. 01. Entry into a Material Definitive Agreement</p><p>On May 14 the Board met.</p>", "extracted", "On May 14")])
def test_headings_that_stand_together_or_are_written_differently(html, status, start):
    answer = text.read_agreement(f"<html><body>{html}</body></html>".encode())
    assert answer["status"] == status and (answer["excerpt"] or "").startswith(start or "")
    assert (answer["excerpt"] is None) == (start is None)


@pytest.mark.parametrize("before, longer", [("Rockwell ", True), ("—HPI ", True), ("Samsung-", True), ("The ", False), ("by ", False),
                                            ("Dell Inc. ", False), ("Dell, ", False), ("", False), ("1. ", False)])
def test_a_legal_name_inside_a_longer_name_is_another_company(before, longer):
    assert sec_aliases.part_of_longer_name(before) is longer


@pytest.mark.parametrize("body, status, kind", [
    ("See “Item 8.01. Other Events.”", "refers_elsewhere", None),
    ("See Items 5.02 and 8.01 below.", "refers_elsewhere", None), ("See Section 2.03", "refers_elsewhere", None),
    ("On May 6 the Board met; see Section 4 of the plan.", "extracted", None),
    ("Extension of Vehicle Lease Warehouse Agreements. On May 1 we amended a Loan and Security Agreement.", "extracted", "financing"),
    ("On May 1 we signed a Lease for our building.", "extracted", "lease")])
def test_agreement_types_seen_in_real_reports(body, status, kind):
    answer = text.read_agreement(f"<p>Item 1.01 Entry into a Material Definitive Agreement</p><p>{body}</p>".encode())
    assert (answer["status"], answer["agreement_type"]) == (status, kind)


def test_another_company_with_a_longer_name_is_not_reported(monkeypatch):
    monkeypatch.setattr(sec_aliases, "curated", lambda: (*CURATED, Alias("9901", "甲", "Exampletek Wireless", "other", "review")))
    matcher = text.Matcher(sec_aliases.build([]))
    named = matcher.find_all(["Exampletek Wireless Inc. and Exampletek", "Exampletek (Wireless) Inc."], "2026-02-25")
    assert [[h[2].stock_id for h in hits] for hits in named] == [["9901"], []]
    assert "Exampletek Wireless" not in {a.alias for a, _ in matcher.names}                # not searched, not listed


@pytest.fixture
def renamed(monkeypatch):
    """"Oldname" was 9906 until 2018 and is 9907 from 2020; "Oldname Semiconductor" is always 9906, "Oldname Digital" somebody else."""
    monkeypatch.setattr(sec_aliases, "curated", lambda: (
        Alias("9906", "己", "Oldname", "former", "t", valid_to="2018-12-31"), Alias("9907", "庚", "Oldname", "short", "t", valid_from="2020-01-01"),
        Alias("9906", "己", "Oldname Semiconductor", "former", "t"), Alias("9907", "庚", "Oldname Holdings", "short", "t"),
        Alias("9907", "庚", "Oldname Digital", "other", "t")))
    return text.Matcher(sec_aliases.build([]))


@pytest.mark.parametrize("filed, sentence, stock_ids", [
    ("2010-06-11", "We compete with Oldname.", ["9906"]),
    ("2018-12-31", "We compete with Oldname.", ["9906"]),
    ("2019-06-30", "We compete with Oldname.", []),                                             # not certain which one
    ("2020-01-01", "We compete with Oldname.", ["9907"]),
    ("2024-04-01", "A 2006 agreement with Oldname Semiconductor Corp.", ["9906"]),               # the full name has no dates
    ("2024-04-01", "Oldname Semiconductor Corp. was replaced. Oldname agreed.", ["9906"]),       # the document contradicts the date
    ("2024-04-01", "Oldname Holdings Corp. agreed. Oldname signed.", ["9907", "9907"]),
    ("2010-06-11", "Oldname Digital Corporation (Oldname) sells phones.", []),
])
def test_a_name_that_moved_to_another_company_follows_the_filing_date(renamed, filed, sentence, stock_ids):
    rows = text.read_document(f"<p>{sentence}</p>".encode(), renamed, "10-K", filed)
    assert [r["stock_id"] for r in rows] == stock_ids


def test_a_name_that_two_companies_have_at_the_same_time_is_not_searched(monkeypatch):
    rows = (Alias("9906", "己", "Oldname", "former", "t", valid_to="2020-01-01"), Alias("9907", "庚", "Oldname", "short", "t", valid_from="2020-01-01"))
    monkeypatch.setattr(sec_aliases, "curated", lambda: rows)
    assert sec_aliases.build([]) == []


@pytest.mark.parametrize("filed, sentence, stock_ids", [
    ("2010-06-11", "PowerASE is a joint venture with Powerchip Semiconductor Corp.", {"5346"}),
    ("2004-03-02", "Foundries such as Powerchip and Silterra.", {"5346"}),
    ("2019-04-25", "Foundries such as Powerchip and Silterra.", set()),
    ("2023-04-27", "Foundries such as Powerchip and Silterra.", {"6770"}),
    ("2023-04-27", "Powerchip Semiconductor Manufacturing Corporation is a foundry.", {"6770"}),
    ("2005-03-09", "Mitac International Corp. (“Mitac”) is a competitor.", {"2315"}),
    ("2016-01-01", "MiTAC Holdings Corporation (“MiTAC”) is a stockholder.", {"3706"}),
    ("2016-01-01", "MiTAC Digital Corporation (MiTAC) sells Magellan.", set()),
    ("2021-01-28", "We compete with MiTAC Holdings and its affiliates.", {"3706"}),              # no legal suffix behind the name
    ("2021-01-28", "MiTAC Holdings and MiTAC International own shares.", {"3706", "2315"}),
    ("2021-01-28", "MiTAC International owns shares.", {"2315"}),
    ("2021-01-28", "MiTAC Digital sells Magellan.", set()),
    ("2021-01-28", "The Mitac Group owns shares.", set()),
    ("2024-02-15", "Our distributors are Edom Technology and Uniquest.", {"3048"}),
    ("2010-06-10", "Largest makers: Nanya PCB, Tripod Technology.", {"8046", "3044"}),
    ("2010-06-11", "Substrates come from Nanya Printed Circuit Board Corporation.", {"8046"}),
    ("2009-11-27", "Nanya Plastic Corporation is an affiliate.", {"1303"}),
    ("2009-11-27", "Nanya and Inotera make DRAM.", {"2408", "3474"}),
    ("2006-04-20", "VisEra Holding Company is owned by TSMC Partners.", set()),
    ("2015-04-16", "Displays from BenQ were showcased.", set()),
])
def test_names_that_were_mixed_up_in_real_filings(filed, sentence, stock_ids):
    sec_aliases.curated.cache_clear()
    rows = text.read_document(f"<p>{sentence}</p>".encode(), text.Matcher(sec_aliases.build([])), "10-K", filed)
    assert {r["stock_id"] for r in rows if r["stock_id"] != "2330"} == stock_ids


def test_a_document_that_is_gone_is_marked_unreadable(monkeypatch):
    async def gone(url, **_):
        raise sec_client.SecNotFound(url)
    monkeypatch.setattr(sec_client, "fetch", gone)
    row = {"accession_number": "0000000001-01-000001", "document": "0003.txt", "document_type": "10-K", "form": "10-K",
           "filing_date": "2001-02-01", "url": "https://www.sec.gov/Archives/x/0003.txt", "ciks": [1]}
    entry = asyncio.run(text.read_mentions(row, text.Matcher([])))
    assert entry["problem"] == text.NOT_THERE and entry["problem"] in text.SETTLED and entry["mentions"] == []
