"""The SEC annual report tables: one row per filing, whatever its status, and one per subsidiary."""
from tests.sql.test_sec_text_sql import REF, flat

FILING = {**REF, "form": "10-K", "report_date": "2026-01-25"}
HEAD = (1, "2026-12-26", "2026-06-03 04:30:00")
BUSINESS = {**FILING, "status": "not_found", "text": None, "text_length": 0, "heading": None, "next_heading": None, "url": None}
LIST = {**FILING, "status": "extracted", "count": 2, "without_place": 1, "partial_list": True, "items": [
    {"number": 1, "name": "It's Taiwan Ltd.", "place_text": "R.O.C.", "place": "Taiwan", "country": "Taiwan", "document": "ex21.htm"},
    {"number": 2, "name": "Other Ltd.", "place_text": None, "place": None, "country": None, "document": None}]}


def test_a_report_without_text_is_a_row(pipeline):
    assert flat(pipeline, "sec_business", "raw_sec_business", "sec_business", BUSINESS, "status, business_text, report_date::text") == [
        (*HEAD, "not_found", None, "2026-01-25")]


def test_the_exhibit_and_its_companies(pipeline):
    read = lambda view, item, select: flat(pipeline, view, "raw_sec_subsidiary", "sec_subsidiary", item, select)  # noqa: E731
    assert read("sec_subsidiary_exhibit", LIST, "status, subsidiary_count, partial_list, without_place") == [(*HEAD, "extracted", 2, True, 1)]
    assert read("sec_subsidiary", LIST, "subsidiary_number, subsidiary_name, country, document") == [
        (*HEAD, 1, "It's Taiwan Ltd.", "Taiwan", "ex21.htm"), (*HEAD, 2, "Other Ltd.", None, None)]
    missing = {**LIST, "status": "no_exhibit", "count": 0, "items": []}
    assert read("sec_subsidiary_exhibit", missing, "status, subsidiary_count") == [(*HEAD, "no_exhibit", 0)]
    assert read("sec_subsidiary", missing, "subsidiary_number") == []
