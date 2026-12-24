"""Audited annual statement summaries from MOPS, used to recompute t51sb02 ratios (I041, I046).

MOPS t51sb02 ("財務分析資料") is typed in by each company and is not checked by MOPS
or an auditor. A 2025 full-market scan found 263 of 1,971 companies with at least one
ratio that differs by more than 1% from their audited statements (diluted EPS entered
as EPS, values 100x too small, flipped signs, parent-only basis; see
verify_questions/issues/I041 and I046). This module reads the audited statements and
recomputes the ratios with the formulas of the 證券發行人財務報告編製準則 (consolidated
basis), so the API can return both values side by side.

Upstream (full-market summary tables, one page per market and period, cached on disk):

    POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb04   綜合損益表彙總表
    POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb05   資產負債表彙總表
      form: step=1 firstin=1 off=1 TYPEK={sii,otc} year=<民國年> season=4

Season 4 of t163sb04 is cumulative (the full year); season 4 of t163sb05 is the
balance at year end. Each industry template has its own columns, so columns are
matched by header text. Amounts are in thousands of NT$.

Disk cache: mopsov_client.CACHE_DIR/annual_statements/{kind}_{market}_{year_tw}Q4.json.gz.
A failed download returns None and is not cached; an answered page with no rows is
cached as {} (the year is not filed yet).
"""
from __future__ import annotations

import asyncio
import gzip
import json
from pathlib import Path
from typing import Any, Callable, Optional

from bs4 import BeautifulSoup

from . import mopsov_client, pit
from .sources import SourceError, _classify_http_exc, _record_source_error

CACHE_ROOT = mopsov_client.CACHE_DIR / "annual_statements"
URLS = {
    "income": "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04",
    "balance": "https://mopsov.twse.com.tw/mops/web/ajax_t163sb05",
}
SOURCE = "MOPS t163sb04 綜合損益表 + t163sb05 資產負債表（年報，Q4）"

# The six t51sb02 fields that the summary statements can reproduce.
AUDITED_FIELDS = (
    "debt_ratio",
    "current_ratio",
    "roe",
    "pretax_profit_to_capital_ratio",
    "net_profit_margin",
    "eps",
)

_Pred = Callable[[str], bool]

_INCOME_COLUMNS: dict[str, tuple[_Pred, ...]] = {
    "revenue": (lambda h: h == "營業收入",),
    "pretax_income": (lambda h: "稅前" in h,),
    "net_income": (lambda h: h.startswith("本期") and ("淨利" in h or "純益" in h) and "綜合" not in h,),
    "parent_net_income": (lambda h: h.startswith("淨利") and "母公司業主" in h,),
    "eps_basic": (lambda h: "基本每股盈餘" in h,),
}
_BALANCE_COLUMNS: dict[str, tuple[_Pred, ...]] = {
    "total_assets": (lambda h: h in ("資產總計", "資產總額"),),
    "total_liabilities": (lambda h: h in ("負債總計", "負債總額"),),
    "current_assets": (lambda h: h == "流動資產",),
    "current_liabilities": (lambda h: h == "流動負債",),
    "share_capital": (lambda h: h == "股本",),
    "total_equity": (lambda h: h in ("權益總計", "權益總額"),),
    "parent_equity": (lambda h: h.startswith("歸屬於母公司業主"),),
}


def _parse_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).replace(",", "").replace("　", "").strip()
    if text in {"", "-", "--", "—", "－", "N/A", "不適用"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_summary(html: str, columns: dict[str, tuple[_Pred, ...]]) -> dict[str, dict[str, Any]]:
    """stock_id -> {column: value} for every industry table on the page."""
    result: dict[str, dict[str, Any]] = {}
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table", class_="hasBorder"):
        rows = table.find_all("tr")
        if not rows:
            continue
        headers = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
        index: dict[str, Optional[int]] = {}
        for name, preds in columns.items():
            index[name] = next((i for p in preds for i, h in enumerate(headers) if p(h)), None)
        for tr in rows[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
            if not cells or not cells[0].isdigit():
                continue
            row: dict[str, Any] = {"stock_id": cells[0], "company_name": cells[1] if len(cells) > 1 else None}
            for name, i in index.items():
                row[name] = _parse_number(cells[i]) if i is not None and i < len(cells) else None
            result[cells[0]] = row
    return result


def parse_income_summary_html(html: str) -> dict[str, dict[str, Any]]:
    return _parse_summary(html, _INCOME_COLUMNS)


def parse_balance_summary_html(html: str) -> dict[str, dict[str, Any]]:
    return _parse_summary(html, _BALANCE_COLUMNS)


def _cache_path(kind: str, market: str, year_tw: int) -> Path:
    return CACHE_ROOT / f"{kind}_{market}_{year_tw}Q4.json.gz"


def _cache_read(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def _cache_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    temporary.replace(path)


def fiscal_year_final_on(year_tw: int):
    return mopsov_client.fiscal_final_on(pit.quarter_end(year_tw + 1911, 4))


async def fetch_summary(kind: str, market: str, year_tw: int) -> Optional[dict[str, dict[str, Any]]]:
    """Full-market Q4 table, `{}` when MOPS has no rows, `None` when the download failed.
    A block or the API deadline raises `mopsov_client.MopsovStop`."""
    async with mopsov_client.page_lock("annual", kind, market, year_tw):
        return await _fetch_page(kind, market, year_tw)


async def _fetch_page(kind: str, market: str, year_tw: int) -> Optional[dict[str, dict[str, Any]]]:
    path = _cache_path(kind, market, year_tw)
    cached = _cache_read(path)
    if cached is not None and not mopsov_client.is_stale(path, fiscal_year_final_on(year_tw)):
        return cached
    url = URLS[kind]
    form = {"step": "1", "firstin": "1", "off": "1", "TYPEK": market, "year": str(year_tw), "season": "4"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        "Referer": url.replace("ajax_", ""),
    }
    try:
        async with mopsov_client.new_client(timeout=30, headers=headers) as client:
            response = await mopsov_client.send(client, "POST", url, data=form)
            response.raise_for_status()
            response.encoding = "utf-8"
            text = response.text
        parser = parse_income_summary_html if kind == "income" else parse_balance_summary_html
        payload = parser(text)
        mopsov_client.check_table_page(text, bool(payload))
    except mopsov_client.MopsovStop:
        raise
    except Exception as exc:  # noqa: BLE001 - every failure is recorded and retried later
        status, message, rate_limited = _classify_http_exc(exc, url)
        _record_source_error(SourceError(source="MOPS", url=url, status_code=status, message=message, is_rate_limited=rate_limited))
        return None
    _cache_write(path, payload)
    return payload


def _pct(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or not denominator:
        return None
    return round(100 * numerator / denominator, 2)


def compute_audited(
    income: Optional[dict[str, Any]],
    balance: Optional[dict[str, Any]],
    balance_prev: Optional[dict[str, Any]],
) -> dict[str, Optional[float]]:
    """The six ratios recomputed from audited statements, rounded like t51sb02 (2 decimals).

    Formulas (證券發行人財務報告編製準則, consolidated basis):
      debt_ratio                      total liabilities / total assets
      current_ratio                   current assets / current liabilities (classified balance sheets only)
      roe                             net income / average total equity (this and last year end)
      pretax_profit_to_capital_ratio  pre-tax income / share capital
      net_profit_margin               net income / operating revenue (general-industry template only)
      eps                             basic EPS as reported on the income statement
    """
    inc, bal, prev = income or {}, balance or {}, balance_prev or {}
    avg_equity = None
    if bal.get("total_equity") is not None and prev.get("total_equity") is not None:
        avg_equity = (bal["total_equity"] + prev["total_equity"]) / 2
    return {
        "debt_ratio": _pct(bal.get("total_liabilities"), bal.get("total_assets")),
        "current_ratio": _pct(bal.get("current_assets"), bal.get("current_liabilities")),
        "roe": _pct(inc.get("net_income"), avg_equity),
        "pretax_profit_to_capital_ratio": _pct(inc.get("pretax_income"), bal.get("share_capital")),
        "net_profit_margin": _pct(inc.get("net_income"), inc.get("revenue")),
        "eps": inc.get("eps_basic"),
    }


def differs(field: str, filed: Optional[float], audited: Optional[float]) -> bool:
    """True when the filed value disagrees with the audited one beyond rounding.

    EPS is reported with 2 decimals on both sides, so any difference counts. Ratios are
    recomputed here from amounts, so up to max(0.02 points, 1% of the audited value) is
    treated as rounding or restatement noise. Missing values never count as a mismatch.
    """
    if filed is None or audited is None:
        return False
    if field == "eps":
        return abs(filed - audited) > 0.005
    return abs(filed - audited) > max(0.02, 0.01 * abs(audited))


async def get_audited(stock_id: str, market: str, year_tw: int) -> dict[str, Any]:
    """Audited values for one company and fiscal year.

    Returns {"status": "ok" | "not_filed" | "upstream_error", "values": {...} | None,
    "inputs": {...} | None}. "not_filed" means MOPS answered but the company has no row
    in either statement (not filed yet, or a template these summaries do not cover).
    """
    # Three full-market pages; fetched together so a cold cache costs one round trip,
    # not three (the caller runs under sources.UPSTREAM_TOTAL_BUDGET_S).
    income, balance, balance_prev = await asyncio.gather(
        fetch_summary("income", market, year_tw),
        fetch_summary("balance", market, year_tw),
        fetch_summary("balance", market, year_tw - 1),
    )
    if income is None or balance is None or balance_prev is None:
        return {"status": "upstream_error", "values": None, "inputs": None}
    inc, bal, prev = income.get(stock_id), balance.get(stock_id), balance_prev.get(stock_id)
    if inc is None and bal is None:
        return {"status": "not_filed", "values": None, "inputs": None}
    inputs = {
        **{k: (inc or {}).get(k) for k in _INCOME_COLUMNS},
        **{k: (bal or {}).get(k) for k in _BALANCE_COLUMNS},
        "total_equity_prev_year_end": (prev or {}).get("total_equity"),
    }
    return {"status": "ok", "values": compute_audited(inc, bal, prev), "inputs": inputs}
