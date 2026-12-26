"""The SEC text tables flatten stored responses: one row per item, no relation stays NULL, times keep their clock."""
import json
import re

import pytest

REF = {"accession_number": "0009999999-26-000006", "form": "8-K", "filing_date": "2026-06-02",
       "available_at": "2026-06-03T04:30:00", "available_date": "2026-06-03", "available_basis": "acceptance",
       "items": ["1.01", "9.01"], "url": "https://example.test/doc.htm"}
MENTION = {**REF, "stock_id": "9901", "company_name": "甲", "document": "a.htm", "document_type": "EX-10.1", "evidence_number": 2,
           "relation": None, "relation_rule": None, "evidence": "It's Exampletek.", "alias": "Exampletek", "alias_kind": "short",
           "matched_text": "Exampletek", "section": None, "paragraph_number": 7, "paragraph_count": 90, "mention_count": 3,
           "sentence_count": 2}
AGREEMENT = {**REF, "status": "extracted", "agreement_type": "supply", "agreement_term": "Supply Agreement", "excerpt": "On…",
             "section_length": 1500}
SCAN = {**REF, "candidate_documents": 1, "unread_documents": 0, "companies_named": 0}
OLD = {**REF, "report_date": None, "items": ["5", "12"], "accession_number": "0009999999-03-000001"}


def flat(pipeline, view, raw, column, item, select):
    schema, tool = f"test_{view}", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.{raw} (cik INT, obtained_date DATE, {column} JSONB);")
        for day, body in (("2026-12-26", {"items": [item]}), ("2026-12-27", {"items": []}), ("2026-12-28", None)):
            value = "NULL" if body is None else "'" + json.dumps(body).replace("'", "''") + "'"
            tool.execute_query(f"INSERT INTO {schema}.{raw} VALUES (1, DATE '{day}', {value});")
        sql = pipeline._get_view_create_sql(schema, f"{view}.sql", target_schema=schema)
        tool.execute_query(sql)
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count(f"{column}->") == 1 and "::TIMESTAMP" not in code.upper()
        return [tuple(r) for r in tool.fetch_all(f"SELECT cik, obtained_date::text, available_at::text, {select} FROM {schema}.{view} ORDER BY 4;")]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


@pytest.mark.parametrize("view, item, select, expected", [
    ("sec_tw_mention", MENTION, "stock_id, relation, evidence, item_codes ? '1.01', paragraph_number, section",
     ("9901", None, "It's Exampletek.", True, 7, None)),
    ("sec_agreement", AGREEMENT, "status, agreement_type, section_length", ("extracted", "supply", 1500)),
    ("sec_filing_scan", SCAN, "companies_named, unread_documents, candidate_documents", (0, 0, 1))])
def test_each_item_is_one_row(pipeline, view, item, select, expected):
    assert flat(pipeline, view, f"raw_{view}", view, item, select) == [(1, "2026-12-26", "2026-06-03 04:30:00", *expected)]


def test_events_are_one_row_per_item_code_and_old_codes_keep_their_own_meaning(pipeline):
    read = lambda item: flat(pipeline, "sec_event", "raw_sec_filing", "sec_filing", item, "item_code, item_name, item_scheme")  # noqa: E731
    head = (1, "2026-12-26", "2026-06-03 04:30:00")
    assert read(REF) == [(*head, "1.01", "簽訂重大契約", "since_2004"), (*head, "9.01", "財務報表與附件", "since_2004")]
    assert read(OLD) == [(*head, "12", "營運結果與財務狀況", "before_2004"), (*head, "5", "其他事件", "before_2004")]


def test_the_name_seed_has_no_null(pipeline):
    """A seed table allows no NULL, and most names have no note."""
    body = json.dumps({"obtained_date": "2026-12-26", "items": [
        {"stock_id": "9901", "company_name": "甲", "alias": "Exampletek", "kind": "legal", "source": "trade_registry", "note": None,
         "valid_from": None, "valid_to": "2018-12-31"}]})
    sql = pipeline._get_view_create_sql("test_sec_alias", "sec_tw_alias_list.sql", target_schema="test_sec_alias")
    sql, changed = re.subn(r"custom\.http_get_content\('[^']+'\)", lambda _: "'" + body + "'", sql)
    assert changed == 1
    tool = pipeline._db_tool
    tool.execute_query("DROP SCHEMA IF EXISTS test_sec_alias CASCADE;")
    tool.execute_query("CREATE SCHEMA test_sec_alias;")
    try:
        tool.execute_query(sql)
        rows = [tuple(r) for r in tool.fetch_all("SELECT stock_id, alias_kind, note, obtained_date::text, valid_from::text, valid_to::text FROM test_sec_alias.sec_tw_alias_list;")]
        assert rows == [("9901", "legal", "", "2026-12-26", "0001-01-01", "2018-12-31")]
    finally:
        tool.execute_query("DROP SCHEMA IF EXISTS test_sec_alias CASCADE;")
