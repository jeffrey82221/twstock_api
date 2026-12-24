"""MOPS 財務分析彙整表資料源（`t51sb02`）。

提供 `get_annual_financial_analysis(stock_id, year)` — 從公開資訊觀測站
「財務分析資料」（t51sb02）年報彙整表抓取單一上市 / 上櫃公司的年度財務比率。

上游 endpoint（每次回全市場所有公司當年度資料；沒有單股 filter 也沒有季報）：

    POST https://mopsov.twse.com.tw/mops/web/t51sb02

**網域說明**：自 2025-02-23 起 MOPS 新網域為 `mops.twse.com.tw`（SPA），
舊 REST endpoint 保留於 `mopsov.twse.com.tw`（原網站網址）。
    (application/x-www-form-urlencoded)

    Form fields:
      encodeURIComponent=1 run=Y step=1 firstin=1 off=1 ifrs=Y
      TYPEK  ∈ {sii, otc, rotc}   (上市 / 上櫃 / 興櫃)
      year   = 民國年 (=西元年 - 1911; IFRS 後 >= 民國 101 / 2012)

回傳 HTML `<table class="hasBorder">`，欄位順序（21 欄）：

    0  stock_id                          11 fixed_asset_turnover
    1  company_name                       12 total_asset_turnover
    2  debt_ratio                         13 roa
    3  lt_fund_to_ppe_ratio               14 roe
    4  current_ratio                      15 pretax_profit_to_capital_ratio
    5  quick_ratio                        16 net_profit_margin
    6  interest_coverage                  17 eps
    7  ar_turnover                        18 cash_flow_ratio
    8  avg_collection_days                19 cash_flow_adequacy_ratio
    9  inventory_turnover                 20 cash_reinvestment_ratio
    10 avg_sales_days

金融 / 保險 / 金控業：流動比率 / 速動比率 / 存貨週轉率 / 平均售貨日數 等
不適用欄位可能空白，統一以 `_parse_float` 解為 None。

**磁碟 cache**：`~/.cache/twstock_api/mopsov/t51sb02/{market}_{year_tw}.json.gz`（`app/mopsov_client.py`）
（gzip JSON, atomic 寫 tmp then rename）。key = (market, 民國年)。
以整批市場資料為 cache 粒度（一次抓 ~1700 檔，適合放檔案），同一年重複查
不同 stock_id 只會打上游一次。

**Fallback 策略**：`get_annual_financial_analysis` 先依 TWSE/TPEx 基本資料
判斷目前市場（上櫃 → 先試 `otc`，其餘先試 `sii`），找不到 stock_id 時再試另一個
市場（公司可能曾轉換上市 / 上櫃）。客戶端不需知道股票是上市或上櫃。

**總時限**：整個查詢受 `sources.UPSTREAM_TOTAL_BUDGET_S` 限制（低於 Postgres
`http.timeout_msec`），逾時回 `reason="upstream_timeout"`，背景下載仍會完成並寫 cache。

**資料起始年**：民國 101 (2012) — IFRSs 導入首年。早於此回 400。

**自填值與查核值並列（I041、I046）**：t51sb02 的 21 個比率是公司自行申報、未經查核的值，
原樣回傳、不改值。其中 6 個（`AUDITED_FIELDS`）另用會計師查核過的年報彙總表
（`mops_annual_statements`：t163sb04 綜合損益表、t163sb05 資產負債表）依證券發行人
財務報告編製準則的公式重算，回傳在 `<field>_audited`；兩者差超過捨入時列在
`audited_mismatch_fields`。決策請用 `_audited` 欄。查核財報下載失敗時整筆回
`reason="upstream_error"`（502，不快取、之後重試），不會回一筆查核欄空白的資料。

**Endpoint 官方頁面**：https://mops.twse.com.tw/mops/web/t05st22
"""
from __future__ import annotations

import gzip
import json
import logging
from datetime import date
from pathlib import Path
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup

from . import mops_annual_statements, mopsov_client
from .errors import UpstreamFetchError
from .sources import (
    SourceError,
    UpstreamBudgetExceeded,
    _classify_http_exc,
    _record_source_error,
    load_basic_table,
    run_within_budget,
)

logger = logging.getLogger("twstock_api.mops_financial_analysis")

CACHE_ROOT = mopsov_client.CACHE_DIR / "t51sb02"

# 2025-02-23 後 mops.twse.com.tw 改為 SPA，舊 REST endpoint 保留在 mopsov.twse.com.tw
MOPS_T51SB02_URL = "https://mopsov.twse.com.tw/mops/web/t51sb02"

# IFRSs 導入首年 = 民國 101 = 西元 2012
FA_MIN_YEAR = 2012

# 上市 → 上櫃 fallback（找不到 stock_id 才會試第二個）
MARKETS_FALLBACK_ORDER = ("sii", "otc")

# 欄位順序（21 欄，t51sb02 HTML table 由左至右）
_COLUMNS = (
    "stock_id",
    "company_name",
    "debt_ratio",
    "lt_fund_to_ppe_ratio",
    "current_ratio",
    "quick_ratio",
    "interest_coverage",
    "ar_turnover",
    "avg_collection_days",
    "inventory_turnover",
    "avg_sales_days",
    "fixed_asset_turnover",
    "total_asset_turnover",
    "roa",
    "roe",
    "pretax_profit_to_capital_ratio",
    "net_profit_margin",
    "eps",
    "cash_flow_ratio",
    "cash_flow_adequacy_ratio",
    "cash_reinvestment_ratio",
)

_NUMERIC_COLUMNS = tuple(c for c in _COLUMNS if c not in ("stock_id", "company_name"))


# =============================================================================
# 磁碟 cache
# =============================================================================

def _cache_path(market: str, year_tw: int) -> Path:
    return CACHE_ROOT / f"{market}_{year_tw}.json.gz"


def _cache_read(market: str, year_tw: int) -> Optional[dict]:
    p = _cache_path(market, year_tw)
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("mops fa cache read failed %s: %s (discarding)", p, e)
        try:
            p.unlink()
        except Exception:
            pass
        return None


def _cache_write(market: str, year_tw: int, payload: dict) -> None:
    p = _cache_path(market, year_tw)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        tmp.replace(p)
    except Exception as e:
        logger.warning("mops fa cache write failed %s: %s", p, e)


# =============================================================================
# 欄位工具
# =============================================================================

def _parse_float(s: Any) -> Optional[float]:
    """t51sb02 儲存格轉 float；空白 / N/A / 全形破折 / 不適用 一律回 None。"""
    if s is None:
        return None
    txt = str(s).replace("\u3000", "").replace(",", "").strip()
    if txt in ("", "-", "--", "—", "－", "N/A", "n/a", "NA", "不適用"):
        return None
    try:
        return float(txt)
    except Exception:
        return None


def parse_t51sb02_html(html: str) -> dict[str, dict]:
    """解析 t51sb02 HTML → stk_code -> row dict（純函式，便於測試）。

    找 class="hasBorder" 的 table，逐 <tr> 抓 <td>，欄位數 >= 18 才收
    （避開 header / summary / empty rows）。
    """
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table", {"class": "hasBorder"})
    if not tables:
        return {}

    result: dict[str, dict] = {}
    for table in tables:
        for tr in table.find_all("tr"):
            cells = [
                td.get_text(strip=True).replace("\u3000", "")
                for td in tr.find_all("td")
            ]
            if len(cells) < 18:
                continue
            stock_id = cells[0].strip()
            # 略過 header / 合計列 / 空白代號
            if not stock_id or not stock_id[0].isdigit():
                continue
            row: dict[str, Any] = {}
            for idx, col in enumerate(_COLUMNS):
                if idx >= len(cells):
                    row[col] = None
                    continue
                raw = cells[idx]
                if col in ("stock_id", "company_name"):
                    row[col] = raw
                else:
                    row[col] = _parse_float(raw)
            result[stock_id] = row
    return result


# =============================================================================
# 上游抓取（純函式，取代 requests 為 httpx.AsyncClient，配合既有專案風格）
# =============================================================================

async def _fetch_mops_t51sb02(market: str, year_tw: int) -> dict[str, dict]:
    """回傳 stk_code -> row dict（該市場該民國年的全上市 / 上櫃資料）。

    cache miss 時打上游、寫磁碟 cache。下載失敗或頁面不完整拋 UpstreamFetchError（→ 503）：
    回 {} 會變成 404「no_market_data」，被 DB http_cache 當成確定沒有資料。
    """
    if market not in ("sii", "otc", "rotc"):
        raise ValueError(f"invalid market: {market!r}")
    async with mopsov_client.page_lock("t51sb02", market, year_tw):
        return await _fetch_page(market, year_tw)


async def _fetch_page(market: str, year_tw: int) -> dict[str, dict]:
    cached = _cache_read(market, year_tw)
    final_on = mops_annual_statements.fiscal_year_final_on(year_tw)
    if cached is not None and not mopsov_client.is_stale(_cache_path(market, year_tw), final_on):
        return cached

    form_data = {
        "encodeURIComponent": "1",
        "run": "Y",
        "step": "1",
        "TYPEK": market,
        "year": str(year_tw),
        "firstin": "1",
        "off": "1",
        "ifrs": "Y",
    }
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8",
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": "https://mopsov.twse.com.tw/mops/web/t05st22",
    }

    for attempt in range(3):
        try:
            async with mopsov_client.new_client(timeout=30.0, headers=headers) as client:
                r = await mopsov_client.send(client, "POST", MOPS_T51SB02_URL, data=form_data)
                r.raise_for_status()
                r.encoding = "utf-8"
                html = r.text
            parsed = parse_t51sb02_html(html)
            # 尚未申報的年度只回查詢頁，沒有表格也沒有「查無資料」；已定案的年度沒有表格就是失敗。
            mopsov_client.check_table_page(html, bool(parsed) or date.today() < final_on)
            break
        except mopsov_client.MopsovStop:
            raise
        except Exception as e:
            status, msg, rl = _classify_http_exc(e, MOPS_T51SB02_URL)
            if attempt < 2 and isinstance(e, httpx.HTTPError) and (status is None or status >= 500):
                continue
            _record_source_error(SourceError(
                source="MOPS", url=MOPS_T51SB02_URL,
                status_code=status, message=msg, is_rate_limited=rl,
            ))
            raise UpstreamFetchError(f"MOPS t51sb02 {market} {year_tw}: {msg}") from e

    _cache_write(market, year_tw, parsed)
    return parsed


# =============================================================================
# 對外主函式
# =============================================================================

async def _market_order(stk: str) -> tuple[str, ...]:
    """Markets to try, current listing market first.

    Each t51sb02 fetch downloads a whole market (~10s from Taiwan, much
    slower from overseas CI runners), so blindly trying `sii` first doubles
    the cold-cache cost for every OTC stock. The other market stays as a
    fallback because a company may have moved between 上櫃 / 上市 since
    the requested year.
    """
    try:
        basic = await load_basic_table()
    except Exception:  # noqa: BLE001 - basic table is only an ordering hint
        basic = {}
    market = (basic.get(stk) or {}).get("market")
    if market == "上櫃":
        return ("otc", "sii")
    return MARKETS_FALLBACK_ORDER


async def _find_in_markets(
    stk: str, year_tw: int
) -> tuple[Optional[str], Optional[dict], bool]:
    """Return (matched_market, matched_row, all_markets_empty)."""
    all_empty = True
    for market in await _market_order(stk):
        payload = await _fetch_mops_t51sb02(market, year_tw)
        if payload:
            all_empty = False
        if stk in payload:
            return market, payload[stk], False
    return None, None, all_empty


async def get_annual_financial_analysis(
    stock_id: str,
    year: int,
) -> dict[str, Any]:
    """取得單一上市 / 上櫃公司於某西元年的年度財務比率。

    Args:
        stock_id: 股票代號（例 "2330"）
        year: 西元年（例 2023）

    Returns:
        dict，欄位參見 `FinancialAnalysisResponse`。行為與其他 valuation
        endpoint 一致：找不到時 `found=False` + `reason` 標籤，交由 route 層決定
        HTTP status。

    Reason enum:
        - `no_market_data`：整個市場當年度 payload 為空（上游尚未申報；下載失敗是 UpstreamFetchError → 503）
        - `stock_id_not_listed`：sii + otc 都找不到該代號
        - `upstream_timeout`：MOPS 未在 `UPSTREAM_TOTAL_BUDGET_S` 內回應
          （送出中的那一頁會下載完並寫入 cache，其餘下次呼叫再抓）
    """
    year_tw = year - 1911
    stk = str(stock_id).strip()

    async def _lookup():
        market, row, empty = await _find_in_markets(stk, year_tw)
        audited = None
        if row is not None:
            audited = await mops_annual_statements.get_audited(stk, market, year_tw)
        return market, row, empty, audited

    try:
        matched_market, matched_row, all_empty, audited = await run_within_budget(_lookup())
    except UpstreamBudgetExceeded:
        return {
            "found": False,
            "year": year,
            "stock_id": stk,
            "reason": "upstream_timeout",
            "data": None,
            "source": (
                "MOPS t51sb02 (https://mops.twse.com.tw/mops/web/t51sb02)"
            ),
        }

    if matched_row is None:
        if all_empty:
            return {
                "found": False,
                "year": year,
                "stock_id": stk,
                "reason": "no_market_data",
                "data": None,
                "source": (
                    "MOPS t51sb02 (https://mops.twse.com.tw/mops/web/t51sb02)"
                ),
            }
        return {
            "found": False,
            "year": year,
            "stock_id": stk,
            "reason": "stock_id_not_listed",
            "data": None,
            "source": (
                "MOPS t51sb02 (https://mops.twse.com.tw/mops/web/t51sb02)"
            ),
        }

    if audited["status"] == "upstream_error":
        return {
            "found": False,
            "year": year,
            "stock_id": stk,
            "reason": "upstream_error",
            "data": None,
            "source": SOURCE,
        }

    # 組回應（欄位順序固定，方便前端渲染）
    data: dict[str, Any] = {
        "stock_id": matched_row.get("stock_id", stk),
        "company_name": matched_row.get("company_name"),
        "year": year,
        "market": matched_market,
    }
    for col in _NUMERIC_COLUMNS:
        data[col] = matched_row.get(col)
    data.update(_audited_fields(matched_row, audited))

    return {
        "found": True,
        "year": year,
        "stock_id": stk,
        "reason": None,
        "data": data,
        "source": SOURCE,
    }


SOURCE = (
    "MOPS t51sb02 財務分析（公司自填、未經查核） + "
    "t163sb04／t163sb05 年報彙總（會計師查核）"
)


def _audited_fields(filed: dict, audited: dict) -> dict[str, Any]:
    """`<field>_audited`、`audited_mismatch_fields`、`eps_matches_audited` 等欄（I041、I046）。"""
    values = audited.get("values") or {}
    out: dict[str, Any] = {}
    for field in mops_annual_statements.AUDITED_FIELDS:
        out[f"{field}_audited"] = values.get(field)
    out["audited_status"] = audited["status"]
    out["audited_mismatch_fields"] = [
        f for f in mops_annual_statements.AUDITED_FIELDS
        if mops_annual_statements.differs(f, filed.get(f), values.get(f))
    ]
    if filed.get("eps") is None or values.get("eps") is None:
        out["eps_matches_audited"] = None
    else:
        out["eps_matches_audited"] = not mops_annual_statements.differs("eps", filed["eps"], values["eps"])
    out["audited_inputs"] = audited.get("inputs")
    out["audited_source"] = mops_annual_statements.SOURCE
    return out
