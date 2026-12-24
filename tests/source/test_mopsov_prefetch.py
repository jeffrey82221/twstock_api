"""tools/mopsov_prefetch.py: plan only by default, resume, stop on a block. Made-up pages; nothing is sent."""
import asyncio
import gzip
import json
import os
import re
import time
from datetime import date

import httpx
import pytest

from app import mops_quarterly_financials as quarterly
from app import mopsov_client as mc
from app import sources
from tests.source.test_mopsov_client import BLOCK_PAGE, NO_DATA, revenue_page
from tools import mopsov_prefetch as tool

TODAY = date(2026, 12, 25)
YEAR = ["revenue", "--from", "2024-01", "--to", "2024-06", "--market", "sii"]


@pytest.fixture
def site(monkeypatch):
    """Install `answer(url)`; returns the list of requested URLs. The interval itself is tested in test_mopsov_client."""
    def install(answer):
        urls = []

        async def request(self, url, **kwargs):
            urls.append(url)
            out = answer(url)
            if isinstance(out, BaseException):
                raise out
            return httpx.Response(200, content=out.encode("big5" if "/nas/t21/" in url else "utf-8"),
                                  request=httpx.Request("GET", url))

        monkeypatch.setattr(httpx.AsyncClient, "get", request)
        monkeypatch.setattr(httpx.AsyncClient, "post", request)
        return urls
    return install


def test_shows_the_plan_and_sends_nothing_by_default(site, capsys, monkeypatch):
    monkeypatch.setattr(mc, "MIN_REQUEST_INTERVAL_S", 3.0)
    urls = site(lambda url: revenue_page())
    assert tool.main(["revenue", "--from", "2024", "--to", "2024"], TODAY) == 0
    out = capsys.readouterr().out
    assert urls == [] and "24 to download = 24 requests, about 2 min" in out and "Add --download" in out


def test_interrupted_download_continues_where_it_stopped(site, capsys):
    count = iter(range(100))
    urls = site(lambda url: KeyboardInterrupt() if next(count) == 3 else revenue_page())
    assert tool.main([*YEAR, "--download"], TODAY) == 130
    assert len(urls) == 4
    urls = site(lambda url: revenue_page())
    assert tool.main([*YEAR, "--download"], TODAY) == 0
    out = capsys.readouterr().out
    assert len(urls) == 3 and "3 already on disk" in out and re.search(r"\[3/3\].* left", out)
    urls = site(lambda url: revenue_page())
    assert tool.main([*YEAR, "--download"], TODAY) == 0 and urls == []


def test_block_stops_the_download_and_the_next_run(site, capsys):
    count = iter(range(100))
    urls = site(lambda url: BLOCK_PAGE if next(count) == 2 else revenue_page())
    assert tool.main([*YEAR, "--download"], TODAY) == tool.EXIT_BLOCKED
    assert len(urls) == 3 and "2 of 6 pages saved" in capsys.readouterr().out
    assert tool.main([*YEAR, "--download"], TODAY) == tool.EXIT_BLOCKED
    assert tool.main(["status"], TODAY) == tool.EXIT_BLOCKED
    assert len(urls) == 3
    assert tool.main(["clear-block"], TODAY) == 0 and tool.main(["status"], TODAY) == 0


def test_one_bad_page_is_listed_and_three_in_a_row_stop(site, capsys):
    site(lambda url: "<html>維護中</html>" if "_113_5_" in url else revenue_page())
    assert tool.main([*YEAR, "--download"], TODAY) == tool.EXIT_FAILED
    out = capsys.readouterr().out
    assert "5 pages saved, 1 failed" in out and "Failed: revenue sii 2024-05" in out
    urls = site(lambda url: "<html>維護中</html>")
    assert tool.main(["revenue", "--from", "2023", "--to", "2023", "--download"], TODAY) == tool.EXIT_FAILED
    assert len(urls) == 3 and "21 not tried" in capsys.readouterr().out


def test_quarterly_failure_is_not_counted_as_saved(site):
    site(lambda url: "<html>維護中</html>")
    assert tool.main(["quarterly", "--from", "2024-03", "--to", "2024-03", "--market", "sii", "--download"], TODAY) == 1


@pytest.mark.parametrize("args, pages, requests", [
    (["revenue", "--from", "2009", "--to", "2027"], 204 + 203, 407),            # to 2026-11, from the first page
    (["quarterly", "--from", "2012", "--to", "2027"], 55 * 4, 220),             # 2013Q1 to 2026Q3
    (["annual", "--from", "2010", "--to", "2027"], 14 * 4 + 15 * 2, 86),        # 2012 to 2025, balance sheets from 2011
    (["material-info", "--from", "2026-12-20", "--to", "2027"], 5, 5),          # not today
    (["product-filers", "--from", "2026-10", "--to", "2027"], 4, 8),
])
def test_full_range_page_counts(args, pages, requests, capsys):
    assert tool.main(args, TODAY) == 0
    assert f"{pages} pages in the period" in (out := capsys.readouterr().out) and f"= {requests} requests" in out


def test_product_detail_needs_the_filer_lists(site, capsys):
    period = ["--from", "2024-01", "--to", "2024-01"]
    assert tool.main(["product-detail", *period], TODAY) == 0
    assert "2 filer lists are not downloaded yet" in capsys.readouterr().out
    for market, stocks in (("sii", ["0001", "0002"]), ("otc", [])):
        mc.write_page(sources._filer_list_path("11301", market), [stocks, {"year": "113", "month": "01"}, None])
    urls = site(lambda url: "<html>外國發行人免申報本項資訊</html>")
    assert tool.main(["product-detail", *period, "--download"], TODAY) == 0
    assert len(urls) == 2 and "NOT COUNTED" not in capsys.readouterr().out


def test_api_reads_the_downloaded_pages_without_a_request(site):
    site(lambda url: revenue_page())
    assert tool.main(["revenue", "--from", "2022-10", "--to", "2024-11", "--market", "sii", "--download"], TODAY) == 0
    urls = site(lambda url: AssertionError(url))
    rows = asyncio.run(sources.get_mops_revenue_history("0001", "L", 2024, 12))
    assert len(rows) == 26 and urls == []


def test_import_copies_old_pages_but_not_empty_ones(tmp_path, monkeypatch, capsys):
    old = tmp_path / "old"
    old.mkdir()
    for name, payload in (("income_sii_113Q1", {"0001": {"eps": 1}}), ("income_otc_113Q1", {})):
        with gzip.open(old / f"{name}.json.gz", "wt", encoding="utf-8") as handle:
            json.dump(payload, handle)
    saved = time.time() - 10 * 86400
    os.utime(old / "income_sii_113Q1.json.gz", (saved, saved))
    monkeypatch.setattr(tool, "OLD_CACHES", {old: lambda: quarterly.CACHE_ROOT})
    assert tool.main(["import-cache"], TODAY) == 0
    copied = list(quarterly.CACHE_ROOT.rglob("*.gz"))
    assert [p.name for p in copied] == ["income_sii_113Q1.json.gz"] and abs(copied[0].stat().st_mtime - saved) < 1
    assert len(list(old.iterdir())) == 2 and "1 pages copied" in capsys.readouterr().out
    assert tool.main(["import-cache"], TODAY) == 0 and "0 pages copied" in capsys.readouterr().out


def test_bad_period_is_refused():
    for text in ("2024-13", "24", "2024-02-30"):
        with pytest.raises(SystemExit):
            tool.main(["revenue", "--from", text, "--to", "2024"], TODAY)
