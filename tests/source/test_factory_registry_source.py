"""app/factory_registry_source.py: parsing, matching, snapshots and point in time. Made-up data; nothing is sent."""
import asyncio
import gzip
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

from app import factory_registry_source as src
from app import sources
from app.errors import UpstreamFetchError
from tests.source.factory_registry_data import HEADER, LISTED, PERSON, ROWS, make_csv, make_zip, row

DAY1, DAY2, DAY3 = date(2026, 12, 25), date(2027, 1, 25), date(2027, 2, 25)
BLOCK_PAGE = "<!DOCTYPE html><title>連線已遭阻擋 Access Blocked</title>".encode()


class Upstream:
    def __init__(self, monkeypatch):
        self.answers, self.requests, self.today, self.listed = [], 0, DAY1, LISTED

        async def get(client, url, **_):
            self.requests += 1
            out = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(out, Exception):
                raise out
            status, body = out if isinstance(out, tuple) else (200, out)
            return httpx.Response(status, content=body, request=httpx.Request("GET", url))

        async def listed():
            if isinstance(self.listed, Exception):
                raise self.listed
            return self.listed

        async def no_sleep(_):
            return None

        monkeypatch.setattr(httpx.AsyncClient, "get", get)
        monkeypatch.setattr(sources, "load_basic_table", listed)
        monkeypatch.setattr(src, "taipei_today", lambda: self.today)
        monkeypatch.setattr(src.asyncio, "sleep", no_sleep)

    def on(self, day, *answers):
        self.today, self.answers = day, list(answers)


@pytest.fixture
def upstream(monkeypatch):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MIN_MATCHED_COMPANIES", 1)
    return Upstream(monkeypatch)


def ask(stock_id, day):
    return asyncio.run(src.get_company_factories(stock_id, day))


# ---- parsing ----

@pytest.mark.parametrize("raw, expected", [
    ("1000105", "2011-01-05"), ("0370831", "1948-08-31"), ("1151225", "2026-12-25"),
    ("1151226", None), ("7701101", None),        # after the day the file was obtained
    ("0010101", None), ("0990230", None), ("", None), ("-", None), ("0", None), ("20260101", None)])
def test_roc_dates(raw, expected):
    assert src.parse_roc_date(raw, DAY1) == expected


@pytest.mark.parametrize("raw, expected", [
    ("22塑膠製品製造業  ", [("22", "塑膠製品製造業")]),
    ("26電子零組件製造業  、27電腦、電子產品及光學製品製造業、26電子零組件製造業、",
     [("26", "電子零組件製造業"), ("27", "電腦、電子產品及光學製品製造業")]),
    ("2912990、276導航、測量、控制設備及鐘錶  ", [("2912990", None), ("276", "導航、測量、控制設備及鐘錶")]),
    ("其他", [(None, "其他")]), ("  ", [])])
def test_categories(raw, expected):
    assert [(c["code"], c["name"]) for c in src.parse_categories(raw)] == expected


@pytest.mark.parametrize("name, expected", [("11511.csv", "2026-11"), ("dir/11401.CSV", "2025-01"),
                                            ("11513.csv", None), ("list.csv", None), ("2026-11511.csv", "2026-11")])
def test_data_month(name, expected):
    assert src.data_month(name) == expected


def test_snapshot_matches_by_tax_id_only(monkeypatch):
    monkeypatch.setattr(src, "MIN_ROWS", 5)
    monkeypatch.setattr(src, "MIN_MATCHED_COMPANIES", 1)
    snapshot = src.build_snapshot("11511.csv", make_csv(), LISTED, DAY1)
    assert [(f["stock_id"], f["factory_id"]) for f in snapshot["factories"]] == [("0001", "99000001"), ("0001", "99000002")]
    assert {c["stock_id"]: c["factory_count"] for c in snapshot["companies"]} == {"0001": 2, "0002": 0, "9001": None}
    second = snapshot["factories"][1]
    assert second["factory_name"] == "虛構甲 二廠" and second["address"] == "虛構市虛構路１號"
    assert second["establishment_approval_date"] is None and second["registration_approval_date"] is None
    assert snapshot["factories"][0]["registration_approval_date"] == "2011-01-05"
    assert snapshot["registry_rows"] == 5 and snapshot["data_month"] == "2026-11"


def test_escaped_characters_are_read_also_from_an_older_file(monkeypatch, tmp_path):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MIN_MATCHED_COMPANIES", 1)
    snapshot = src.build_snapshot("11511.csv", make_csv([row("99000001", "10000001", address="&#34395;構路1號")]), LISTED, DAY1)
    assert snapshot["factories"][0]["address"] == "虛構路1號"
    path = tmp_path / "2026-12-25.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write('{"factories": [{"factory_name": "&#34395;構甲", "address": ""}]}')
    assert src._read(path)["factories"] == [{"factory_name": "虛構甲", "address": ""}]


@pytest.mark.parametrize("content, message", [
    (make_csv(header=["名稱", *HEADER[1:]]), "columns changed"),
    (make_csv([ROWS[1][:-1]]), "has 12 columns"),
    (make_csv([row("99000001", "10000001"), row("99000001", "10000001", address="另一個地址")]), "different content"),
    (make_csv([row("", "10000001")]), "no factory id"),
    (b"", "columns changed"),
])
def test_changed_file_is_an_error(monkeypatch, content, message):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MIN_MATCHED_COMPANIES", 1)
    with pytest.raises(ValueError, match=message):
        src.build_snapshot("11511.csv", content, LISTED, DAY1)


def test_too_few_rows_or_companies_is_an_error(monkeypatch):
    with pytest.raises(ValueError, match="only 5 factories"):
        src.build_snapshot("11511.csv", make_csv(), LISTED, DAY1)
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    with pytest.raises(ValueError, match="only 1 listed companies"):
        src.build_snapshot("11511.csv", make_csv(), LISTED, DAY1)


# ---- answers ----

def test_company_with_factories_without_and_unknown(upstream):
    upstream.on(DAY1, make_zip())
    found = ask("0001", DAY1)
    assert found["found"] and found["count"] == 2 and found["reason"] is None and found["available_date"] == "2026-12-25"
    none = ask("0002", DAY1)
    assert not none["found"] and none["items"] == [] and none["reason"] == "no_registered_factory"
    assert ask("9001", DAY1)["reason"] == "no_tax_id"
    with pytest.raises(src.NoSnapshot, match="not a listed company"):
        ask("9999", DAY1)
    assert upstream.requests == 1                                   # one download a day


@pytest.mark.parametrize("answer, requests", [
    (BLOCK_PAGE, 1), ((403, b""), 1), ((429, b""), 1), ((404, b""), 1), (make_zip()[:200], 1),
    (make_zip(extra=("other.csv",)), 1), ((503, b""), 2), (httpx.ConnectTimeout("t"), 2)],
    ids=["block-page", "403", "429", "404", "cut", "two-files", "503", "timeout"])
def test_failed_download_is_an_error_not_no_factory(upstream, answer, requests):
    upstream.on(DAY1, answer)
    with pytest.raises(UpstreamFetchError):
        ask("0002", DAY1)
    assert upstream.requests == requests and src.snapshot_dates() == [] and src.last_checked() is None
    upstream.on(DAY1, make_zip())
    assert ask("0002", DAY1)["reason"] == "no_registered_factory"   # the next call tries again


def test_failed_company_list_stores_nothing(upstream):
    upstream.on(DAY1, make_zip())
    upstream.listed = UpstreamFetchError("TWSE listed-company list failed")
    with pytest.raises(UpstreamFetchError, match="TWSE"):
        ask("0001", DAY1)
    assert src.snapshot_dates() == [] and src.last_checked() is None


# ---- snapshots and point in time ----

def test_as_of_reads_the_version_known_then(upstream):
    upstream.on(DAY1, make_zip())
    ask("0001", DAY1)
    upstream.on(DAY2, make_zip([ROWS[1], row("99000009", "10000002", registered="1000105")], name="11512.csv"))
    ask("0001", DAY2)
    upstream.on(DAY3, httpx.ConnectTimeout("a past as_of must not need upstream"))
    before = upstream.requests
    assert ask("0001", DAY1)["count"] == 2 and ask("0001", date(2027, 1, 24))["available_date"] == "2026-12-25"
    assert ask("0001", DAY2)["count"] == 1
    # Approved in 2011, but this system learned of it on DAY2.
    assert ask("0002", date(2027, 1, 24))["found"] is False and ask("0002", DAY2)["found"] is True
    with pytest.raises(src.NoSnapshot, match="first snapshot was obtained on 2026-12-25"):
        ask("0001", date(2026, 12, 24))
    assert upstream.requests == before


def test_no_snapshot_at_all_says_so(upstream):
    upstream.on(DAY1, make_zip())
    with pytest.raises(src.NoSnapshot, match="no snapshot has been obtained yet"):
        ask("0001", date(2026, 1, 1))
    assert upstream.requests == 0


def test_same_version_is_not_stored_again(upstream):
    for day in (DAY1, DAY2):
        upstream.on(day, make_zip())
        listing = asyncio.run(src.list_snapshots())
    assert [s["available_date"] for s in listing["snapshots"]] == ["2026-12-25"] and listing["last_checked"] == DAY2
    assert upstream.requests == 2 and ask("0001", DAY2)["available_date"] == "2026-12-25"


def test_stored_snapshot_is_never_changed(upstream):
    upstream.on(DAY1, make_zip())
    ask("0001", DAY1)
    path = src.STORE_DIR / "2026-12-25.json.gz"
    original = path.read_bytes()
    (src.STORE_DIR / "last_check.json").unlink()
    upstream.on(DAY1, make_zip([ROWS[1]]))
    ask("0001", DAY1)
    assert path.read_bytes() == original and sorted(p.name for p in src.STORE_DIR.iterdir()) == [path.name, "last_check.json"]


def test_simultaneous_queries_download_once(upstream):
    upstream.on(DAY1, make_zip())

    async def many():
        return await asyncio.gather(*[src.get_company_factories("0001", DAY1) for _ in range(5)])

    assert all(r["count"] == 2 for r in asyncio.run(many())) and upstream.requests == 1


def test_person_names_are_not_kept(upstream):
    upstream.on(DAY1, make_zip())
    listing = asyncio.run(src.list_snapshots())
    stored = "".join(gzip.decompress(p.read_bytes()).decode() for p in src.STORE_DIR.glob("*.gz"))
    assert "虛構甲一廠" in stored
    for text in (stored, str(listing), str(src.get_snapshot(DAY1)), str(ask("0001", DAY1))):
        assert PERSON not in text and "負責人" not in text


def test_default_store_is_outside_the_repo_and_tmp():
    root = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if k != "FACTORY_REGISTRY_DIR"}
    out = subprocess.run([sys.executable, "-W", "ignore", "-c", "from app import factory_registry_source as f; print(f.STORE_DIR)"],
                         cwd=root, env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert root not in Path(out).parents and not out.startswith(("/tmp", "/private/tmp"))
