"""MOPS IFRS quarterly operating analysis and EPS data source."""
from __future__ import annotations

import asyncio
import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from bs4 import BeautifulSoup

from . import mopsov_client, pit
from .sources import (
    SourceError,
    UpstreamBudgetExceeded,
    _classify_http_exc,
    _record_source_error,
    load_basic_table,
    run_within_budget,
)

MOPS_OPERATING_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb06"
MOPS_INCOME_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04"
# Earliest quarter MOPS t163sb06 serves (IFRS 2013 Q1), and the earliest as_of on which any
# quarter was public: that quarter's filing deadline (point-in-time rule, app/pit.py).
QUARTERLY_MIN_PERIOD = date(2013, 3, 31)
QUARTERLY_MIN_DATE = pit.quarterly_available_date(2013, 1)
CACHE_ROOT = mopsov_client.CACHE_DIR / "quarterly"
# Quarters examined per request (the requested one + 3 earlier). Each step
# costs two full-market MOPS downloads; a year covers the filing lag of any
# listed company, and an unbounded walk back to 2013 turned a single miss
# into dozens of requests.
MAX_LOOKBACK_QUARTERS = 4
# I019: a full-market table cached before a late filer shows up would hide that company forever.
# A table saved within 180 days of the period end is re-downloaded after the TTL (mopsov_client.is_stale).
RECENT_CACHE_TTL_S = mopsov_client.RECENT_TTL_S

_OPERATING_COLUMNS = (
    "stock_id", "company_name", "revenue_millions", "gross_margin_pct",
    "operating_margin_pct", "pretax_margin_pct", "net_margin_pct",
)
_INCOME_COLUMNS = (
    "stock_id", "company_name", "revenue", "cost", "operating_expenses",
    "operating_income", "non_operating_income_expense", "pretax_income",
    "income_tax", "continuing_net_income", "discontinued_net_income",
    "pre_control_net_income", "net_income", "other_comprehensive_income",
    "pre_control_comprehensive_income", "comprehensive_income",
    "parent_net_income", "common_control_net_income", "non_controlling_net_income",
    "parent_comprehensive_income", "common_control_comprehensive_income",
    "non_controlling_comprehensive_income", "eps",
)


def _parse_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).replace(",", "").replace("\u3000", "").strip()
    if text in {"", "-", "--", "—", "－", "N/A", "不適用"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_table_rows(html: str) -> list[list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows: list[list[str]] = []
    for table in soup.find_all("table", class_="hasBorder"):
        for tr in table.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            if cells and cells[0].isdigit():
                rows.append(cells)
    return rows


def parse_operating_analysis_html(html: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for cells in _parse_table_rows(html):
        if len(cells) < len(_OPERATING_COLUMNS):
            continue
        row: dict[str, Any] = {"stock_id": cells[0], "company_name": cells[1]}
        for index, column in enumerate(_OPERATING_COLUMNS[2:], start=2):
            row[column] = _parse_number(cells[index])
        result[cells[0]] = row
    return result


def parse_income_statement_html(html: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table", class_="hasBorder"):
        table_rows = table.find_all("tr")
        if not table_rows:
            continue
        headers = [cell.get_text(" ", strip=True) for cell in table_rows[0].find_all(["th", "td"])]
        eps_index = next((index for index, header in enumerate(headers) if "每股盈餘" in header), None)
        if eps_index is None:
            continue
        for tr in table_rows[1:]:
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
            if len(cells) <= eps_index or not cells or not cells[0].isdigit():
                continue
            result[cells[0]] = {
                "stock_id": cells[0],
                "company_name": cells[1] if len(cells) > 1 else None,
                "eps": _parse_number(cells[eps_index]),
            }
    return result


def _quarter_end(year: int, quarter: int) -> date:
    return pit.quarter_end(year, quarter)


def _period_for(as_of: date) -> tuple[int, int, date]:
    """(民國年, 季, 季末日) of the latest quarter already public on `as_of`.

    Uses the general-company deadlines; `_scan_quarters` steps back one more quarter
    for a financial company whose longer Q2 deadline has not passed yet.
    """
    if as_of < QUARTERLY_MIN_DATE:
        raise ValueError(f"as_of must be >= {QUARTERLY_MIN_DATE.isoformat()}")
    year, quarter = pit.latest_available_quarter(as_of, financial=False)
    return year - 1911, quarter, _quarter_end(year, quarter)


def _previous_period(year_tw: int, quarter: int) -> tuple[int, int, date]:
    year, quarter = pit.previous_quarter(year_tw + 1911, quarter)
    return year - 1911, quarter, _quarter_end(year, quarter)


def _cache_path(kind: str, market: str, year_tw: int, quarter: int) -> Path:
    return CACHE_ROOT / f"{kind}_{market}_{year_tw}Q{quarter}.json.gz"


def _cache_read(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def _cache_stale(path: Path, year_tw: int, quarter: int) -> bool:
    """True for a table saved before late filers were in (I019) and older than RECENT_CACHE_TTL_S."""
    return mopsov_client.is_stale(path, mopsov_client.fiscal_final_on(pit.quarter_end(year_tw + 1911, quarter)))


def _cache_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    temporary.replace(path)


async def _fetch(kind: str, market: str, year_tw: int, quarter: int) -> Optional[dict[str, dict[str, Any]]]:
    """Full-market table for one period, or `None` when the download failed.

    `{}` means MOPS answered but has no rows (e.g. not filed yet) and is
    cached; `None` is a transient failure and is not cached, so callers must
    not treat it as "stock absent" and keep scanning further back.
    A block or the API deadline raises `mopsov_client.MopsovStop`.
    """
    async with mopsov_client.page_lock("quarterly", kind, market, year_tw, quarter):
        return await _fetch_page(kind, market, year_tw, quarter)


async def _fetch_page(kind: str, market: str, year_tw: int, quarter: int) -> Optional[dict[str, dict[str, Any]]]:
    path = _cache_path(kind, market, year_tw, quarter)
    cached = _cache_read(path)
    if cached is not None and not _cache_stale(path, year_tw, quarter):
        return cached
    url = MOPS_OPERATING_URL if kind == "operating" else MOPS_INCOME_URL
    form = {"step": "1", "firstin": "1", "off": "1", "TYPEK": market, "year": str(year_tw), "season": str(quarter)}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        "Referer": "https://mopsov.twse.com.tw/mops/web/t163sb06",
    }
    try:
        async with mopsov_client.new_client(timeout=30, headers=headers) as client:
            response = await mopsov_client.send(client, "POST", url, data=form)
            response.raise_for_status()
            response.encoding = "utf-8"
            parser = parse_operating_analysis_html if kind == "operating" else parse_income_statement_html
            payload = parser(response.text)
            mopsov_client.check_table_page(response.text, bool(payload))
    except mopsov_client.MopsovStop:
        raise
    except Exception as exc:
        status, message, rate_limited = _classify_http_exc(exc, url)
        _record_source_error(SourceError(source="MOPS", url=url, status_code=status, message=message, is_rate_limited=rate_limited))
        return None
    _cache_write(path, payload)
    return payload


def _not_found(stock: str, as_of: date, year_tw: int, quarter: int, period_end: date, reason: str) -> dict[str, Any]:
    return {
        "found": False, "stock_id": stock, "as_of": as_of.isoformat(), "data_date": period_end.isoformat(),
        "fiscal_year": period_end.year, "quarter": quarter, "data": None, "reason": reason,
        "source": "MOPS t163sb06 + t163sb04",
    }


_AMOUNT_FIELDS = ("revenue_millions", "eps")
_RATIO_FIELDS = ("gross_margin_pct", "operating_margin_pct", "pretax_margin_pct", "net_margin_pct")


def _ytd_row(stock: str, operating: dict[str, dict[str, Any]], income: Optional[dict[str, dict[str, Any]]]) -> Optional[dict[str, Any]]:
    """One company's year-to-date row from the two MOPS tables, or None if absent from both.

    Financial companies are not in t163sb06 (operating analysis: gross margin
    etc. do not apply to them) but are in t163sb04, so EPS alone still counts.
    """
    op = operating.get(stock)
    inc = (income or {}).get(stock)
    if op is None and inc is None:
        return None
    row: dict[str, Any] = {"stock_id": stock, "company_name": (op or {}).get("company_name") or (inc or {}).get("company_name")}
    for field in _AMOUNT_FIELDS[:1] + _RATIO_FIELDS:
        row[field] = (op or {}).get(field)
    row["eps"] = (inc or {}).get("eps")
    return row


def single_quarter(ytd: dict[str, Any], prev_ytd: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Single-quarter values from two year-to-date rows of the same fiscal year.

    MOPS t163sb06 / t163sb04 report Q2-Q4 cumulatively (Q2 = Jan-Jun). Amounts
    are differenced; ratios are turned back into amounts (ratio x revenue),
    differenced, and divided by the quarter's revenue. A field is None when
    either side is missing -- never the cumulative value in disguise.
    """
    out = {"stock_id": ytd.get("stock_id"), "company_name": ytd.get("company_name")}
    prev = prev_ytd or {}

    def diff(field: str) -> Optional[float]:
        a, b = ytd.get(field), prev.get(field)
        return round(a - b, 2) if a is not None and b is not None else None

    for field in _AMOUNT_FIELDS:
        out[field] = diff(field)
    rev_q, rev, prev_rev = out["revenue_millions"], ytd.get("revenue_millions"), prev.get("revenue_millions")
    for field in _RATIO_FIELDS:
        r, pr = ytd.get(field), prev.get(field)
        if None in (r, pr, rev, prev_rev) or not rev_q:
            out[field] = None
        else:
            out[field] = round((r * rev - pr * prev_rev) / rev_q, 2)
    return out


async def _scan_quarters(stock: str, as_of: date) -> dict[str, Any]:
    year_tw, quarter, period_end = _period_for(as_of)
    basic = await load_basic_table()
    basic_market = (basic.get(stock) or {}).get("market")
    markets = ["sii" if basic_market == "上市" else "otc"] if basic_market in {"上市", "上櫃"} else ["sii", "otc"]
    for _ in range(MAX_LOOKBACK_QUARTERS):
        if period_end < QUARTERLY_MIN_PERIOD:
            break
        for market in markets:
            operating, income = await asyncio.gather(_fetch("operating", market, year_tw, quarter), _fetch("income", market, year_tw, quarter))
            if operating is None:
                return _not_found(stock, as_of, year_tw, quarter, period_end, "upstream_error")
            ytd = _ytd_row(stock, operating, income)
            if ytd is None:
                continue
            # Financial companies are absent from t163sb06 (I009) and have a later Q2 deadline;
            # financial holding companies also have 60 days for Q1 / Q3 (I019).
            financial = stock not in operating
            holding = pit.is_financial_holding(stock)
            available = pit.quarterly_available_date(period_end.year, quarter, financial, holding)
            if available > as_of:
                break  # filed in MOPS now, but not yet public on as_of: try the previous quarter
            # I019: the company files, but the latest quarter already due on as_of is not on MOPS
            # (late filer). Answering with an older quarter would freeze it as a duplicate.
            due_year, due_quarter = pit.latest_available_quarter(as_of, financial, holding)
            if (period_end.year, quarter) < (due_year, due_quarter):
                missing = _not_found(stock, as_of, due_year - 1911, due_quarter,
                                     pit.quarter_end(due_year, due_quarter), "not_yet_published")
                missing["latest_filed_quarter"] = {"fiscal_year": period_end.year, "quarter": quarter}
                return missing
            if quarter == 1:
                data = dict(ytd)
            else:
                prev_op, prev_inc = await asyncio.gather(
                    _fetch("operating", market, year_tw, quarter - 1), _fetch("income", market, year_tw, quarter - 1))
                if prev_op is None or prev_inc is None:
                    return _not_found(stock, as_of, year_tw, quarter, period_end, "upstream_error")
                data = single_quarter(ytd, _ytd_row(stock, prev_op, prev_inc))
            return {
                "found": True, "stock_id": stock, "company_name": ytd.get("company_name"),
                "market": market, "as_of": as_of.isoformat(), "data_date": period_end.isoformat(),
                "available_date": available.isoformat(),
                "fiscal_year": period_end.year, "quarter": quarter, "data": data, "data_ytd": ytd,
                "source": "MOPS t163sb06 + t163sb04",
            }
        year_tw, quarter, period_end = _previous_period(year_tw, quarter)
    return _not_found(stock, as_of, year_tw, quarter, period_end, "not_found")


async def get_quarterly_financials(stock_id: str, as_of: date) -> dict[str, Any]:
    """Most recent quarter already public on `as_of` (filing deadline <= as_of, see
    app/pit.py), looking back at most
    `MAX_LOOKBACK_QUARTERS` quarters, within `UPSTREAM_TOTAL_BUDGET_S`.

    `reason` on a miss: `not_found` (no filing in the lookback window),
    `upstream_error` (MOPS download failed), `upstream_timeout` (budget hit;
    the download keeps running in the background and fills the cache).
    """
    stock = str(stock_id).strip()
    try:
        return await run_within_budget(_scan_quarters(stock, as_of))
    except UpstreamBudgetExceeded:
        year_tw, quarter, period_end = _period_for(as_of)
        return _not_found(stock, as_of, year_tw, quarter, period_end, "upstream_timeout")
