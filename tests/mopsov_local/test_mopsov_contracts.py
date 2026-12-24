"""Contract checks against mopsov.twse.com.tw. Run by hand only, never in CI:

    RUN_MOPSOV_LIVE_TESTS=1 pytest tests/mopsov_local -q

The site's robots.txt is "Disallow: /", so nothing here runs automatically and no response may be saved into
the repo (verify_questions/README.md §8.4). Use it before a crawl that a research question needs, or when a
parser looks wrong. About 10 requests. If a page asks for a CAPTCHA or says the client is blocked, stop and
report it; do not retry or work around it.
"""
from __future__ import annotations

import os

import httpx
import pytest

from app.mops_financial_analysis import MOPS_T51SB02_URL
from app.mops_tls import MOPS_SSL_CONTEXT
from app.sources import MOPS_HISTORY_BASE, MOPS_T05ST08_URL

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MOPSOV_LIVE_TESTS") != "1", reason="by hand only: set RUN_MOPSOV_LIVE_TESTS=1")


def test_mops_contracts():
    financial = httpx.post(
        MOPS_T51SB02_URL,
        data={"TYPEK": "sii", "year": "113", "season": "1"},
        timeout=45.0,
        follow_redirects=True,
        verify=MOPS_SSL_CONTEXT,
    )
    product = httpx.post(
        MOPS_T05ST08_URL,
        data={"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "TYPEK": "sii", "co_id": "2330"},
        timeout=45.0,
        follow_redirects=True,
        verify=MOPS_SSL_CONTEXT,
    )
    assert financial.status_code == 200 and len(financial.content) > 1000
    assert product.status_code == 200 and len(product.content) > 1000


def test_mops_mopsov_tls_and_revenue_page():
    """I030: mopsov only offers RSA-key-exchange AES-GCM since 2026-11-30; the shared context must
    still reach it with certificate verification on, and a published t21sc03 page must pass the
    I023 completeness check."""
    from app.sources import _mops_revenue_page_complete

    response = httpx.get(
        f"{MOPS_HISTORY_BASE}/sii/t21sc03_114_1_0.html",
        timeout=45.0, follow_redirects=True, verify=MOPS_SSL_CONTEXT,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert response.status_code == 200
    assert _mops_revenue_page_complete(response.content.decode("big5", errors="replace"))


# ---- MOPS 重大訊息（app/mops_material_info_source.py）------------------------------------------
# t05st02 (one day, whole market) is what the adapter reads. t05st01 (one company, by period) and the TWSE / TPEx
# OpenAPI (latest day only) are separate official outlets of the same filings and are used here as cross-checks.

def _material_info_day(day):
    import asyncio

    from app import mops_material_info_source as source

    return source.parse_day(asyncio.run(source._post_day(day)), day)


def test_material_info_day_page_matches_company_list():
    """2330 on 2024-11-12: the day page and the company list (t05st01) name the same announcements."""
    import re
    from datetime import date

    rows = _material_info_day(date(2024, 11, 12))
    assert len(rows) >= 700, f"t05st02 2024-11-12: only {len(rows)} rows (778 on 2026-12-24)"
    day_page = {(r["spoke_time"].replace(":", ""), r["seq_no"]) for r in rows if r["stock_id"] == "2330"}
    url = "https://mopsov.twse.com.tw/mops/web/ajax_t05st01"
    response = httpx.post(url, timeout=45.0, verify=MOPS_SSL_CONTEXT, headers={"User-Agent": "Mozilla/5.0"}, data={
        "encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "queryName": "co_id", "inpuType": "co_id",
        "TYPEK": "all", "co_id": "2330", "year": "113", "month": "11", "b_date": "", "e_date": ""})
    response.raise_for_status()
    listed = re.findall(
        r"seq_no\.value='(\d+)';[^\n]*?spoke_time\.value='(\d+)';[^\n]*?spoke_date\.value='20241112'", response.text)
    assert listed, f"{url}: no 2024-11-12 rows; {response.text[:200]!r}"
    assert day_page == {(clock.zfill(6), int(seq)) for seq, clock in listed}


def test_material_info_empty_day_is_recognised():
    from datetime import date

    assert _material_info_day(date(1990, 10, 15)) == []


@pytest.mark.parametrize("url, code_field, subject_field, market", [
    ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "公司代號", "主旨 ", "sii"),
    ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "SecuritiesCompanyCode", "主旨", "otc"),
])
def test_material_info_openapi_matches_day_page(url, code_field, subject_field, market):
    """OpenAPI has no date parameter: every row of its latest day must be on the MOPS page of that day."""
    from datetime import datetime

    response = httpx.get(url, timeout=45.0, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    rows = response.json()
    assert isinstance(rows, list) and rows, f"{url}: no rows"
    required = {code_field, subject_field, "發言日期", "發言時間", "符合條款", "事實發生日", "說明"}
    assert required <= set(rows[0]), f"{url}: missing {required - set(rows[0])}; got {sorted(rows[0])}"
    latest = max(r["發言日期"] for r in rows)
    day = datetime.strptime(str(int(latest) + 19110000), "%Y%m%d").date()
    page = {(r["stock_id"], r["spoke_time"].replace(":", "")) for r in _material_info_day(day) if r["market"] == market}
    api = {(r[code_field], r["發言時間"].zfill(6)) for r in rows if r["發言日期"] == latest}
    assert api <= page, f"{url} {day}: not on the MOPS day page: {sorted(api - page)[:5]}"
