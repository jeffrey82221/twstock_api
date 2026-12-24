"""組裝查詢服務。

本檔將原本「聚合」邏輯拆成 6 個獨立、可單獨呼叫的 query_* 函式，
分別對應 6 個資料源 / 6 個 endpoint。原 `query()` 仍存在，內部直接平行呼叫
這 6 個函式，回傳和過去結構完全相容的聚合 dict（前端 / 既有用戶不需改動）。

6 個函式：
- query_basic                 → TWSE / TPEx OpenAPI 公司基本資料
- query_business_items        → 經濟部商工 GCIS 所營事業
- query_financials            → FinMind TaiwanStockFinancialStatements（EPS / 淨利 / 營業利潤率）
- query_revenue               → FinMind TaiwanStockMonthRevenue（月營收 / YoY / TTM）
- query_revenue_twse          → TWSE/TPEx OpenAPI t187ap05（v0.0.9；與 query_revenue 同 spec）
- query_dividend              → FinMind TaiwanStockDividend
- query_dividend_yfinance     → yfinance Ticker.dividends（v0.0.8；與 query_dividend 同 spec）
- query_value_chain           → 櫃買中心 ic.tpex.org.tw（產業鏈定位 + 鄰居公司）
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Optional

from . import icchain, pit
from .industry import industry_name
from .sources import (
    ensure_source_errors_buffer,
    get_business_scope,
    business_scope_registry_status,
    get_dividend,
    get_financial_statements,
    get_month_revenue,
    get_product_revenue,
    get_product_revenue_at,
    get_product_revenue_filers,
    get_source_errors,
    UpstreamBudgetExceeded,
    UpstreamFetchError,
    get_twse_monthly_revenue_all,
    load_basic_table,
    run_within_budget,
)
from .yfinance_source import get_dividend_yf, get_financial_statements_yf


def with_source_error_tracking(func):
    """Decorator：在進入 query 時 reset，出口時自動裝上 source_errors / 調整 found。

    使用方式：
        @with_source_error_tracking
        async def query_xxx(...): ...
    """
    import functools

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        # 只有最外層初始化 buffer；內層嵌套時不重設，不以免清掉所有來源錯誤
        is_outer = ensure_source_errors_buffer()
        result = await func(*args, **kwargs)
        if is_outer and isinstance(result, dict):
            return _apply_source_errors(result)
        return result

    return wrapper


def _apply_source_errors(result: dict[str, Any]) -> dict[str, Any]:
    """若本次 request 期間累計到來源端錯誤，則強制把 found 設成 False 並附帶診斷。

    設計重點：
    - source_errors 以 list 輸出，保留所有 status / message，供前端與使用者現關。
    - error 文字只描述「什麼來源被拒」，不覆蓋原來 service 內部產生的 error
      （例如「查無基本資料」）。
    - 原計算欄位保留，只動 found 來讓調用者能明確區分「真查無」與「來源取不到」。
    """
    errs = get_source_errors()
    if not errs:
        return result
    result["source_errors"] = [e.to_dict() for e in errs]
    result["found"] = False
    rl = any(e.is_rate_limited for e in errs)
    sources = ", ".join(sorted({e.source for e in errs}))
    if "error" not in result or not result.get("error"):
        if rl:
            result["error"] = f"來源 {sources} 遭反爬​/​限流拒絕，本次取不到資料。"
        else:
            result["error"] = f"來源 {sources} 查詢失敗，本次取不到資料。"
    return result


# =====================================================================
# 共用工具
# =====================================================================
def _parse_date(s: str) -> Optional[date]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _resolve_as_of(as_of_str: Optional[str]) -> date:
    as_of = _parse_date(as_of_str) if as_of_str else date.today()
    return as_of or date.today()


def _format_minguo_date(s: str) -> str:
    """日期格式化：7 位民國 1150508 → 2026-05-08；8 位西元 19870221 → 1987-02-21。"""
    s = (s or "").strip()
    if len(s) == 7 and s.isdigit():
        y = int(s[:3]) + 1911
        return f"{y:04d}-{s[3:5]}-{s[5:7]}"
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _build_quarter_map(rows: list[dict]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        d = r.get("date")
        t = r.get("type")
        v = r.get("value")
        if d and t is not None and v is not None:
            out[d][t] = v
    return out


def _is_quarter_before(quarter_date: str, as_of: date, holding: bool = False) -> bool:
    """True when the quarter ending `quarter_date` was public on `as_of`.

    Point-in-time (app/pit.py): the quarter's filing deadline, not its end date, must be
    <= as_of. The longer financial-company Q2 deadline always applies (never early, at worst
    17 days late for Q2). `holding=True` (上市金控, `pit.is_financial_holding`) also applies the
    60-day Q1 / Q3 deadline (I045: 2882 as_of 11-14 saw Q3, due 11-29).
    """
    qd = _parse_date(quarter_date)
    return qd is not None and pit.quarter_available_on(qd, as_of, holding=holding)


def _quarters_consecutive(dates_desc: list[str]) -> bool:
    """Quarter-end dates (newest first) step back exactly one quarter each (I027)."""
    keys = []
    for d in dates_desc:
        qd = _parse_date(d)
        if qd is None:
            return False
        keys.append(qd.year * 4 + (qd.month - 1) // 3)
    return all(a - b == 1 for a, b in zip(keys, keys[1:]))


def _months_consecutive(rows_desc: list[dict]) -> bool:
    """Revenue rows (newest first) step back exactly one month each (I027／I023)."""
    keys = [r["revenue_year"] * 12 + r["revenue_month"] for r in rows_desc]
    return all(a - b == 1 for a, b in zip(keys, keys[1:]))


# 單季 EPS 上游是 2 位小數；4 個 float 相加會帶出二進位雜訊（13.709999999999999），TTM 捨入回來源位數（I040）。
# 淨利、營收、營業利益是整數元，不受影響；營業利潤率等比率是推導值，不捨入（API 文件寫明）。
_TTM_DECIMALS = {"EPS": 2}


def _sum_ttm(field: str, values) -> float:
    total = sum(values)
    decimals = _TTM_DECIMALS.get(field)
    return round(total, decimals) if decimals is not None else total


def _ttm_value(
    quarter_map: dict[str, dict], as_of: date, field: str, holding: bool = False
) -> tuple[Optional[float], list[str]]:
    eligible = [
        (d, vals[field])
        for d, vals in quarter_map.items()
        if field in vals and _is_quarter_before(d, as_of, holding)
    ]
    eligible.sort(key=lambda x: x[0], reverse=True)
    eligible = eligible[:4]
    if len(eligible) < 4:
        return None, [d for d, _ in eligible]
    # 上游缺一季時不能往前多拿一季湊滿 4 季（I027：1103／2330 2001-01-01 跨 5 季）
    if not _quarters_consecutive([d for d, _ in eligible]):
        return None, [d for d, _ in eligible]
    return _sum_ttm(field, (v for _, v in eligible)), [d for d, _ in eligible]


def _latest_quarter_value(
    quarter_map: dict[str, dict], as_of: date, field: str, holding: bool = False
) -> tuple[Optional[float], Optional[str]]:
    eligible = [
        (d, vals[field])
        for d, vals in quarter_map.items()
        if field in vals and _is_quarter_before(d, as_of, holding)
    ]
    if not eligible:
        return None, None
    eligible.sort(key=lambda x: x[0], reverse=True)
    return eligible[0][1], eligible[0][0]


async def _get_basic(stock_id: str) -> Optional[dict]:
    """共用：取得 TWSE/TPEx 合併後的基本資料。"""
    table = await load_basic_table()
    return table.get(stock_id)


# How far past as_of to fetch TaiwanStockDividend: its `date` (record date) trails the
# ex-dividend date by about 5 days; a month leaves room for holidays and stock-only rows.
FINMIND_DIVIDEND_RECORD_LAG_DAYS = 31


def _finmind_window(as_of: date) -> tuple[str, str]:
    """FinMind 取數窗口：往前 5 年確保 TTM 4 季 + 月營收 24 月皆可得。"""
    return (as_of - timedelta(days=365 * 5)).isoformat(), as_of.isoformat()


# =====================================================================
# 1) /api/company/{stock_id}/basic — TWSE / TPEx 基本資料
# =====================================================================
@with_source_error_tracking
async def query_basic(stock_id: str) -> dict[str, Any]:
    stock_id = stock_id.strip()
    basic = await _get_basic(stock_id)
    if not basic:
        return {
            "found": False,
            "stock_id": stock_id,
            "error": f"查無 {stock_id} 的上市櫃基本資料（可能為興櫃或已下市）",
        }
    return {
        "found": True,
        "stock_id": stock_id,
        "market": basic.get("market"),
        "company_name": basic.get("company_name"),
        "short_name": basic.get("short_name"),
        "english_name": basic.get("english_name"),
        "tax_id": basic.get("tax_id"),
        "paid_in_capital": basic.get("paid_in_capital"),
        "industry_code": basic.get("industry_code"),
        "industry_name": industry_name(basic.get("industry_code", ""), basic.get("market", "上市")),
        "general_manager": basic.get("general_manager"),
        "chairman": basic.get("chairman"),
        "incorporation_date": _format_minguo_date(basic.get("incorporation_date", "")),
        "listing_date": _format_minguo_date(basic.get("listing_date", "")),
        "website": basic.get("website"),
        "address": basic.get("address"),
        "source": "TWSE OpenAPI t187ap03_L / TPEx OpenAPI mopsfin_t187ap03_O",
    }


# =====================================================================
# 2) /api/company/{stock_id}/business-items — 經濟部商工 所營事業
# =====================================================================
@with_source_error_tracking
async def query_business_items(stock_id: str) -> dict[str, Any]:
    stock_id = stock_id.strip()
    basic = await _get_basic(stock_id)
    if not basic:
        return {
            "found": False,
            "stock_id": stock_id,
            "error": f"查無 {stock_id} 的上市櫃基本資料",
        }
    tax_id = basic.get("tax_id", "")
    items = await get_business_scope(tax_id) if tax_id else []
    narrative = [b for b in items if b["is_narrative"]]
    categories = [b for b in items if not b["is_narrative"]]
    out = {
        "found": True,
        "stock_id": stock_id,
        "tax_id": tax_id,
        "narrative": [b["desc"] for b in narrative],
        "categories": [{"code": b["code"], "desc": b["desc"]} for b in categories],
        "source": "經濟部商工登記公示資料 · 公司登記基本資料 (236EE382-...025E7C)",
    }
    # 外國註冊公司（KY、開曼控股）不在經濟部公司登記，或有登記但沒有營業項目：空清單是合法的（I031）
    status = business_scope_registry_status(tax_id) if (not items and tax_id) else None
    if status:
        out["registry_status"] = status
    return out


# =====================================================================
# 3) /api/company/{stock_id}/financials — FinMind 季財報衍生
# =====================================================================
@with_source_error_tracking
async def query_financials(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)
    start, end = _finmind_window(as_of)

    fs_rows = await get_financial_statements(stock_id, start, end)
    qmap = _build_quarter_map(fs_rows)
    holding = pit.is_financial_holding(stock_id)   # 金控 Q1／Q3 期限 60 天（I019、I045）

    eps_ttm, eps_quarters = _ttm_value(qmap, as_of, "EPS", holding)
    revenue_ttm_fs, _ = _ttm_value(qmap, as_of, "Revenue", holding)
    net_income_ttm, ni_quarters = _ttm_value(qmap, as_of, "IncomeAfterTaxes", holding)
    op_income_ttm, _ = _ttm_value(qmap, as_of, "OperatingIncome", holding)

    op_margin: Optional[float] = None
    if op_income_ttm is not None and revenue_ttm_fs and revenue_ttm_fs != 0:
        op_margin = op_income_ttm / revenue_ttm_fs * 100

    latest_eps_q, latest_eps_q_date = _latest_quarter_value(qmap, as_of, "EPS", holding)
    latest_ni_q, latest_ni_q_date = _latest_quarter_value(qmap, as_of, "IncomeAfterTaxes", holding)

    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "eps": {
            "ttm": eps_ttm,
            "ttm_quarters": eps_quarters,
            "latest_quarter_value": latest_eps_q,
            "latest_quarter_date": latest_eps_q_date,
        },
        "net_income": {
            "ttm": net_income_ttm,
            "ttm_quarters": ni_quarters,
            "latest_quarter_value": latest_ni_q,
            "latest_quarter_date": latest_ni_q_date,
        },
        "operating_margin_pct": op_margin,
        "revenue_ttm_from_financial_statements": revenue_ttm_fs,
        "source": "FinMind v4 TaiwanStockFinancialStatements",
    }


# --- I016：yfinance TTM 必須從 as_of 當天應已公告的最新一季起算 ---------------------
# Yahoo 只保留最近約 5 季。若照 `_ttm_value` 取「as_of 之前任意最近 4 季」，Yahoo 還沒更新
# 最新一季時會拿較舊的 4 季冒充 TTM；as_of 早於 Yahoo 窗口時則回 found=true 的全空結果。
YF_MISS_NOT_COVERED = "not_covered_by_yahoo"          # Yahoo 沒有這家公司的季報（I014）
YF_MISS_NOT_YET_ON_YAHOO = "expected_quarter_not_on_yahoo_yet"
YF_MISS_OUTSIDE_WINDOW = "outside_yahoo_window"       # as_of 需要的季度已滾出 Yahoo 窗口
YF_MISS_EPS_NOT_REPORTED = "eps_not_reported_on_yahoo"  # 4 季都在 Yahoo，但有一季沒有 EPS（台股多半沒有單獨的 Q4 EPS，I016）


def _yf_expected_quarter(as_of: date, holding: bool = False) -> str:
    """as_of 當天應已公告的最新一季季末日（ISO）。

    與 `_is_quarter_before` 一致採金融業較長的 Q2 期限（financial=True），
    否則 08-15～08-30 期間預期 Q2、但 Q2 又不被視為已公告，TTM 永遠算不出來。
    `holding=True`（上市金控）Q1／Q3 用 60 天期限（I045）。
    """
    year, quarter = pit.latest_available_quarter(as_of, financial=True, holding=holding)
    return pit.quarter_end(year, quarter).isoformat()


def _yf_quarter_chain(expected: str, n: int = 4) -> list[str]:
    """從 expected 往回連續 n 季的季末日（ISO，新到舊）。"""
    year, quarter = pit.quarter_of(date.fromisoformat(expected))
    chain: list[str] = []
    for _ in range(n):
        chain.append(pit.quarter_end(year, quarter).isoformat())
        year, quarter = pit.previous_quarter(year, quarter)
    return chain


def _yf_anchored_ttm(
    quarter_map: dict[str, dict], as_of: date, field: str, expected: str, holding: bool = False
) -> tuple[Optional[float], list[str]]:
    """以 expected 為錨點的連續 4 季 TTM。

    回傳 (TTM, 從錨點起連續存在的季度)。錨點那季不在、或中間缺季時 TTM 為 None；
    季度清單只列錨點起「連續」有值的部分（下游 financial_quarter_yfinance_list 由它攤出 seed）。
    """
    quarters: list[str] = []
    values: list[float] = []
    for q in _yf_quarter_chain(expected):
        vals = quarter_map.get(q)
        if not vals or field not in vals or not _is_quarter_before(q, as_of, holding):
            break
        quarters.append(q)
        values.append(vals[field])
    if len(values) < 4:
        return None, quarters
    return _sum_ttm(field, values), quarters


def _yf_financials_miss_reason(
    quarter_map: dict[str, dict], expected: str, eps_ttm: Optional[float]
) -> Optional[str]:
    """EPS TTM 算不出來的原因；算得出來時回 None（found=true）。"""
    if eps_ttm is not None:
        return None
    if not quarter_map:
        return YF_MISS_NOT_COVERED
    if expected > max(quarter_map):
        return YF_MISS_NOT_YET_ON_YAHOO
    chain = _yf_quarter_chain(expected)
    if all(q in quarter_map for q in chain):
        # 季度都在窗口內（淨利、營收 TTM 算得出來），只是 Yahoo 沒給其中一季的 EPS：多半是 Q4
        # （台股公司通常只公告全年 EPS，Q4 單季 EPS 要以全年減前三季，Yahoo 不一定提供）。
        return YF_MISS_EPS_NOT_REPORTED
    return YF_MISS_OUTSIDE_WINDOW


# =====================================================================
# 3b) /api/company/{stock_id}/financials/yfinance — yfinance 季財報衍生
# =====================================================================
# 設計理念：與 query_financials 完全相同的 input / output spec（including 欄位、
# 計算流程、TTM 邏輯），只把上游從 FinMind 切換到 yfinance。透過 yfinance_source
# 在抓取時把「年初累計值」差分還原為「單季值」，使 quarter_map / _ttm_value 完全
# 共用而不需新增分支。
@with_source_error_tracking
async def query_financials_yfinance(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)

    # 從 basic 表取得市場別，以決定 .TW vs .TWO
    basic = await _get_basic(stock_id)
    market = basic.get("market") if basic else None

    fs_rows = await get_financial_statements_yf(stock_id, market)
    qmap = _build_quarter_map(fs_rows)

    # TTM「as of as_of」必須從 as_of 當天應已公告的最新一季起算、且 4 季連續（I016）。
    # Yahoo 只保留最近約 5 季：歷史 as_of 湊不滿、或 Yahoo 還沒更新最新一季時，TTM 一律回 null，
    # 不拿較舊或跳季的 4 季冒充。
    holding = pit.is_financial_holding(stock_id)   # 金控 Q1／Q3 期限 60 天（I045）
    expected = _yf_expected_quarter(as_of, holding)
    eps_ttm, eps_quarters = _yf_anchored_ttm(qmap, as_of, "EPS", expected, holding)
    revenue_ttm_fs, _ = _yf_anchored_ttm(qmap, as_of, "Revenue", expected, holding)
    net_income_ttm, ni_quarters = _yf_anchored_ttm(qmap, as_of, "IncomeAfterTaxes", expected, holding)
    op_income_ttm, _ = _yf_anchored_ttm(qmap, as_of, "OperatingIncome", expected, holding)

    op_margin: Optional[float] = None
    if op_income_ttm is not None and revenue_ttm_fs and revenue_ttm_fs != 0:
        op_margin = op_income_ttm / revenue_ttm_fs * 100

    latest_eps_q, latest_eps_q_date = _latest_quarter_value(qmap, as_of, "EPS", holding)
    latest_ni_q, latest_ni_q_date = _latest_quarter_value(qmap, as_of, "IncomeAfterTaxes", holding)

    reason = _yf_financials_miss_reason(qmap, expected, eps_ttm)
    return {
        # found=true 只代表「as_of 當天的 EPS TTM 算得出來」。Yahoo 沒收錄（I014）、as_of 在 Yahoo
        # 季度窗口之外、或最新一季還沒上 Yahoo 時都是 found=false，並以 reason 說明（I016）。
        "found": reason is None,
        "reason": reason,
        "expected_quarter": expected,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "eps": {
            "ttm": eps_ttm,
            "ttm_quarters": eps_quarters,
            "latest_quarter_value": latest_eps_q,
            "latest_quarter_date": latest_eps_q_date,
        },
        "net_income": {
            "ttm": net_income_ttm,
            "ttm_quarters": ni_quarters,
            "latest_quarter_value": latest_ni_q,
            "latest_quarter_date": latest_ni_q_date,
        },
        "operating_margin_pct": op_margin,
        "revenue_ttm_from_financial_statements": revenue_ttm_fs,
        "source": "yfinance Ticker.quarterly_financials (.TW / .TWO); EPS 缺 Basic EPS 時取 Ticker.earnings_history.epsActual",
    }


def _revenue_period_fields(latest: Optional[dict]) -> dict[str, Optional[str]]:
    """`data_date` (month end) and `available_date` (filing deadline) of the latest month."""
    if not latest:
        return {"data_date": None, "available_date": None}
    y, m = latest["revenue_year"], latest["revenue_month"]
    return {"data_date": pit.month_end(y, m).isoformat(),
            "available_date": pit.revenue_available_date(y, m).isoformat()}


# =====================================================================
# 4) /api/company/{stock_id}/revenue — FinMind 月營收
# =====================================================================
@with_source_error_tracking
async def query_revenue(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)
    start, end = _finmind_window(as_of)

    mr_rows = await get_month_revenue(stock_id, start, end)
    # Point-in-time: a month counts once its revenue was due (10th of the next month), not
    # FinMind's `date` (1st of the next month), which is up to 9 days before publication.
    eligible_mr = [
        m for m in mr_rows
        if m.get("revenue_year") and m.get("revenue_month")
        and pit.revenue_available_date(m["revenue_year"], m["revenue_month"]) <= as_of
    ]
    eligible_mr.sort(key=lambda x: (x["revenue_year"], x["revenue_month"]), reverse=True)

    last12 = eligible_mr[:12]
    prev12 = eligible_mr[12:24]
    # 缺月時不能往前多拿一個月湊滿 12 個月（I027）
    if not _months_consecutive(last12):
        last12 = []
    if not _months_consecutive(eligible_mr[:24]):
        prev12 = []
    revenue_ttm = sum(m.get("revenue", 0) for m in last12) if len(last12) == 12 else None

    latest = eligible_mr[0] if eligible_mr else None
    latest_value = latest.get("revenue") if latest else None
    latest_label = f"{latest['revenue_year']}/{latest['revenue_month']:02d}" if latest else None

    # 當月 YoY
    revenue_yoy: Optional[float] = None
    if latest:
        ty = latest["revenue_year"] - 1
        tm = latest["revenue_month"]
        for m in eligible_mr:
            if m.get("revenue_year") == ty and m.get("revenue_month") == tm:
                if m.get("revenue"):
                    revenue_yoy = (latest_value - m["revenue"]) / m["revenue"] * 100
                break

    # TTM YoY
    revenue_ttm_yoy: Optional[float] = None
    if len(last12) == 12 and len(prev12) == 12:
        prev_sum = sum(m.get("revenue", 0) for m in prev12)
        if prev_sum:
            revenue_ttm_yoy = (revenue_ttm - prev_sum) / prev_sum * 100

    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "latest_month_label": latest_label,
        **_revenue_period_fields(latest),
        "latest_month_value": latest_value,
        "latest_month_yoy_pct": revenue_yoy,
        "ttm_value": revenue_ttm,
        "ttm_yoy_pct": revenue_ttm_yoy,
        "source": "FinMind v4 TaiwanStockMonthRevenue",
    }


# =====================================================================
# 4b) /api/company/{stock_id}/revenue/twse — TWSE/MOPS 月營收 (v0.0.9)
# =====================================================================
# 設計理念：保留與 query_revenue 完全相同的 input / output schema，但把上游從 FinMind
# TaiwanStockMonthRevenue 切換為「證交所體系」原始資料來源：
#   1. 「最新一個月」走 TWSE/TPEx OpenAPI t187ap05_L / t187ap05_O（快、低延遲）
#   2. 「歷史多月」走公開資訊觀測站 MOPS t21sc03 公告 HTML 頁
#      (https://mopsov.twse.com.tw/nas/t21/{sii|otc}/t21sc03_{民國YYY}_{M}_0.html)
#
# v0.0.9 原始實作只拿 t187ap05，使 TTM/TTM-YoY 始終為 null；後續 patch 加入 MOPS 歷史來源→
# 現在 ttm_value / ttm_yoy_pct 與 query_revenue (FinMind) 一致可計算。
# 單位換算：證交所體系「當月營收」單位為仟元；FinMind revenue 為元，需 ×1000。
async def _fetch_revenue_twse_upstream(
    stock_id: str, as_of: date, market_codes: tuple[str, ...],
) -> tuple[Optional[dict], Optional[str], list[dict], Optional[str]]:
    """query_revenue_twse 的上游部分：t187ap05 最新月 + MOPS t21sc03 歷史。"""
    from app.sources import get_mops_revenue_history

    # Point-in-time：只取 as_of 當天已到公告期限（次月 10 日）的月份。
    avail_year, avail_month = pit.latest_available_revenue_month(as_of)

    # ---- Step 1: 從 t187ap05 取「最新一個月」（僅當該月在 as_of 已公告時才用）----
    t187ap05_matched: Optional[dict] = None
    t187ap05_code: Optional[str] = None
    for code in market_codes:
        rows = await get_twse_monthly_revenue_all(code)
        for r in rows:
            if str(r.get("公司代號") or "").strip() == stock_id:
                yyymm = str(r.get("資料年月") or "")
                if not yyymm.isdigit() or len(yyymm) not in (5, 6):
                    continue
                roc_year = int(yyymm[:-2])
                month = int(yyymm[-2:])
                year_ce = roc_year + 1911
                if (year_ce, month) <= (avail_year, avail_month):
                    t187ap05_matched = r
                    t187ap05_code = code
                    break
        if t187ap05_matched:
            break

    # 決定 market_code for MOPS：若 t187ap05 拿到就用他的，否則依賴 basic / fallback 依序試
    if t187ap05_code is not None:
        mops_markets: tuple[str, ...] = (t187ap05_code,)
    else:
        mops_markets = market_codes

    # ---- Step 2: 從 MOPS t21sc03 拉 「as_of 為起點」往回 26 個月歷史 ----
    history: list[dict] = []
    matched_mops_market: Optional[str] = None
    for mkt in mops_markets:
        rows_hist = await get_mops_revenue_history(
            stock_id=stock_id,
            market_code=mkt,
            # get_mops_revenue_history 從「基準月的上一個月」開始往回抓，所以基準月 = 最新可得月 + 1。
            as_of_year=avail_year + (avail_month == 12),
            as_of_month=avail_month % 12 + 1,
            months=26,
        )
        if rows_hist:
            history = rows_hist
            matched_mops_market = mkt
            break

    return t187ap05_matched, t187ap05_code, history, matched_mops_market


@with_source_error_tracking
async def query_revenue_twse(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)

    # 依 basic 表的 market 決定走 L 或 O；拿不到則兩個都試
    basic = await _get_basic(stock_id)
    market = (basic or {}).get("market") if basic else None
    if market == "上市":
        market_codes: tuple[str, ...] = ("L",)
    elif market == "上櫃":
        market_codes = ("O",)
    else:
        market_codes = ("L", "O")

    import calendar as _cal

    # Step 1-2 打 t187ap05 + 最多 26 頁 MOPS t21sc03（每頁 30s timeout、重試 3 次），冷啟動時
    # 總時間沒有上限，會超過 Postgres http.timeout_msec（45s），DB 端拿不到任何回應
    # （PR #80 test-live-sql）。限制在 UPSTREAM_TOTAL_BUDGET_S 內；逾時回 reason=upstream_timeout
    # → route 回 504（不被 http_cache 快取），背景下載仍會完成並寫入 cache，下次就快了。
    try:
        t187ap05_matched, t187ap05_code, history, matched_mops_market = await run_within_budget(
            _fetch_revenue_twse_upstream(stock_id, as_of, market_codes)
        )
    except UpstreamBudgetExceeded:
        return {
            "found": False,
            "stock_id": stock_id,
            "as_of": as_of.isoformat(),
            "reason": "upstream_timeout",
            "source": "TWSE/TPEx OpenAPI t187ap05 + MOPS t21sc03",
            "error": "TWSE/MOPS 未在時限內回應，請稍後重試。",
        }

    # ---- Step 3: 合併 t187ap05 最新月（若有）+ MOPS 歷史 ----
    merged: list[dict] = []
    seen_ym: set[tuple[int, int]] = set()

    if t187ap05_matched is not None:
        yyymm = str(t187ap05_matched.get("資料年月") or "")
        roc_year_l = int(yyymm[:-2])
        month_l = int(yyymm[-2:])
        year_ce_l = roc_year_l + 1911
        raw_amount_l = _twse_to_int(t187ap05_matched.get("營業收入-當月營收"))
        latest_value_l = raw_amount_l * 1000 if raw_amount_l is not None else None
        if latest_value_l is not None:
            last_day_l = _cal.monthrange(year_ce_l, month_l)[1]
            merged.append({
                "date": f"{year_ce_l:04d}-{month_l:02d}-{last_day_l:02d}",
                "revenue_year": year_ce_l,
                "revenue_month": month_l,
                "revenue": latest_value_l,
            })
            seen_ym.add((year_ce_l, month_l))

    for row in history:
        ym = (row["revenue_year"], row["revenue_month"])
        if ym in seen_ym:
            continue
        seen_ym.add(ym)
        merged.append(row)

    # Point-in-time 過濾（公告期限 <= as_of）+ 排序（newest first）
    eligible = [
        m for m in merged
        if pit.revenue_available_date(m["revenue_year"], m["revenue_month"]) <= as_of
    ]
    eligible.sort(key=lambda x: x["date"], reverse=True)

    if not eligible:
        return {
            "found": False,
            "stock_id": stock_id,
            "as_of": as_of.isoformat(),
            "latest_month_label": None,
            "latest_month_value": None,
            "latest_month_yoy_pct": None,
            "ttm_value": None,
            "ttm_yoy_pct": None,
            "source": "TWSE/TPEx OpenAPI t187ap05 + MOPS t21sc03",
            "error": "未在 t187ap05 或 MOPS t21sc03 中找到該公司以 as_of 為基準的月營收資料。",
        }

    latest = eligible[0]
    latest_value = latest["revenue"]
    label = f"{latest['revenue_year']}/{latest['revenue_month']:02d}"

    # 今月 YoY：若 t187ap05 本身提供且 latest 正好是 t187ap05 那個月則直接取，否則用 MOPS 歷史計算
    latest_yoy: Optional[float] = None
    if t187ap05_matched is not None and (
        latest["revenue_year"], latest["revenue_month"]
    ) == (
        int(str(t187ap05_matched.get("資料年月"))[:-2]) + 1911,
        int(str(t187ap05_matched.get("資料年月"))[-2:]),
    ):
        latest_yoy = _twse_to_float(t187ap05_matched.get("營業收入-去年同月增減(%)"))
    if latest_yoy is None and latest_value is not None:
        ty = latest["revenue_year"] - 1
        tm = latest["revenue_month"]
        for m_row in eligible:
            if (m_row["revenue_year"], m_row["revenue_month"]) == (ty, tm):
                if m_row["revenue"]:
                    latest_yoy = (latest_value - m_row["revenue"]) / m_row["revenue"] * 100
                break

    last12 = eligible[:12]
    prev12 = eligible[12:24]
    # 缺月時（例：MOPS 彙總頁被截斷，I023）不能往前多拿一個月湊滿 12 個月（I027）
    if not _months_consecutive(last12):
        last12 = []
    if not _months_consecutive(eligible[:24]):
        prev12 = []
    revenue_ttm: Optional[int] = (
        sum(m["revenue"] for m in last12)
        if len(last12) == 12 and all(m["revenue"] is not None for m in last12)
        else None
    )
    revenue_ttm_yoy: Optional[float] = None
    if revenue_ttm is not None and len(prev12) == 12 and all(m["revenue"] is not None for m in prev12):
        prev_sum = sum(m["revenue"] for m in prev12)
        if prev_sum:
            revenue_ttm_yoy = (revenue_ttm - prev_sum) / prev_sum * 100

    matched_market = t187ap05_code or matched_mops_market or "L"
    if t187ap05_matched is not None and (
        latest["revenue_year"], latest["revenue_month"]
    ) == (
        int(str(t187ap05_matched.get("資料年月"))[:-2]) + 1911,
        int(str(t187ap05_matched.get("資料年月"))[-2:]),
    ):
        source_name = (
            "TWSE OpenAPI t187ap05_L + MOPS t21sc03 (history)"
            if matched_market == "L"
            else "TPEx OpenAPI t187ap05_O + MOPS t21sc03 (history)"
        )
    else:
        source_name = "MOPS t21sc03 (history)"

    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "latest_month_label": label,
        **_revenue_period_fields(latest),
        "latest_month_value": latest_value,
        "latest_month_yoy_pct": latest_yoy,
        "ttm_value": revenue_ttm,
        "ttm_yoy_pct": revenue_ttm_yoy,
        "source": source_name,
    }


def _twse_to_int(s: Any) -> Optional[int]:
    """清理 TWSE/TPEx 數字欄位字串 → int。空值 / '-' / 其他異常回 None。"""
    if s is None:
        return None
    s = str(s).strip().replace(",", "")
    if not s or s in ("-", "--"):
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def _twse_to_float(s: Any) -> Optional[float]:
    if s is None:
        return None
    s = str(s).strip().replace(",", "")
    if not s or s in ("-", "--"):
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


# =====================================================================
# 5) /api/company/{stock_id}/dividend — FinMind 股利
# =====================================================================
@with_source_error_tracking
async def query_dividend(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)
    start, _ = _finmind_window(as_of)
    # FinMind filters TaiwanStockDividend by its `date` column, the record date (除權息基準日),
    # which falls ~5 days after the ex-dividend date. end_date=as_of would drop an event whose
    # ex-date is on or just before as_of, so raw_dividend (as_of = each event's ex-date) got
    # the previous event every time. Fetch past as_of; _pick_dividend still keeps only
    # ex-date <= as_of, and the announcement precedes the ex-date, so nothing leaks (I012).
    end = (as_of + timedelta(days=FINMIND_DIVIDEND_RECORD_LAG_DAYS)).isoformat()

    dv_rows = await get_dividend(stock_id, start, end)
    picked = _pick_dividend(dv_rows, as_of)
    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "dividend": picked,
        "source": "FinMind v4 TaiwanStockDividend",
    }


# =====================================================================
# 5b) /api/company/{stock_id}/dividend/yfinance — yfinance 股利 (v0.0.8)
# =====================================================================
# 設計理念：與 query_dividend 完全相同的 input / output spec，只把上游從 FinMind
# TaiwanStockDividend 切換為 yfinance `Ticker.dividends`。透過 yfinance_source.get_dividend_yf
# 在拿 rows 時就轉為與 FinMind 同欄位的形式，使 service 層原有的 `_pick_dividend`
# 計算函式可完全共用（零分支）。
@with_source_error_tracking
async def query_dividend_yfinance(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)
    start, end = _finmind_window(as_of)

    # 從 basic 表取得市場別，以決定 .TW vs .TWO
    basic = await _get_basic(stock_id)
    market = basic.get("market") if basic else None

    dv_rows = await get_dividend_yf(stock_id, market, start, end)
    picked = _pick_dividend(dv_rows, as_of)
    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "dividend": picked,
        "source": "yfinance Ticker.dividends",
    }


def _sum_amounts(a: Optional[float], b: Optional[float]) -> float:
    """股利的盈餘配發＋公積配發。捨入到 8 位小數（TWSE 公告股利的位數）：兩個 float 直接相加會帶出
    二進位雜訊，例：3045 2024 現金 3.6251＋0.6749 = 4.300000000000001（I060，I040 同類）。"""
    return round((a or 0) + (b or 0), 8)


def _is_non_dividend_row(r: dict) -> bool:
    """現金與股票股利都是 0 的 FinMind 列：現金增資／減資除權（year「不適用」），不是股利事件（I024、I048）。"""
    cash = _sum_amounts(r.get("CashEarningsDistribution"), r.get("CashStatutorySurplus"))
    stock = _sum_amounts(r.get("StockEarningsDistribution"), r.get("StockStatutorySurplus"))
    return not cash and not stock


def _pick_dividend(rows: list[dict], as_of: date) -> Optional[dict]:
    candidates = []
    for r in rows:
        # I048：現金增資／減資除權（year「不適用」、金額全 0）不是股利，和事件母體（I024）同一條規則
        if _is_non_dividend_row(r):
            continue
        ex_cash = _parse_date(r.get("CashExDividendTradingDate") or "")
        ex_stock = _parse_date(r.get("StockExDividendTradingDate") or "")
        ann = _parse_date(r.get("date") or "")
        ref = ex_cash or ex_stock or ann
        if ref and ref <= as_of:
            candidates.append((ref, r))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    ref_date, r = candidates[0]
    return {
        "year": r.get("year"),
        "reference_date": ref_date.isoformat(),
        "cash_dividend": _sum_amounts(r.get("CashEarningsDistribution"), r.get("CashStatutorySurplus")),
        "stock_dividend": _sum_amounts(r.get("StockEarningsDistribution"), r.get("StockStatutorySurplus")),
        "cash_ex_dividend_date": r.get("CashExDividendTradingDate"),
        "cash_payment_date": r.get("CashDividendPaymentDate"),
        "stock_ex_dividend_date": r.get("StockExDividendTradingDate"),
        "announcement_date": r.get("AnnouncementDate"),
    }


# =====================================================================
# 5c) /api/company/{stock_id}/dividend/history — 事件母體（v0.0.10）
# =====================================================================
# 設計理念（rule 15）：
#   `_pick_dividend` 只回 as_of 前最後一次除息（單筆）。若要以「歷史除息日」作為
#   下游 view 的 as_of 遍歷母體，就必須有一個 endpoint 直接回歷史所有配息事件的
#   完整 rows；這樣 PoC SQL 可以在 raw layer 一次抓下整包歷史，再在 view 層攤平出
#   每個除息日一列。
#
# spec 決策：
#   - Input：僅 stock_id（不吃 as_of）。回整段歷史。
#   - Output：與 FinMind TaiwanStockDividend row 同欄位（reuse _pick_dividend 結構
#     的每一項），一次回一個 array `events`。events 順序：cash_ex_dividend_date DESC。
#   - 空 array 表示該公司歷史無配息（或上游失敗，另外用 source_errors 表達）。
@with_source_error_tracking
async def query_dividend_history(stock_id: str, today: Optional[date] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    # 用「往前 20 年到今天」當窗，覆蓋 FinMind 可回溯範圍
    today = today or date.today()
    start = (today - timedelta(days=365 * 20)).isoformat()
    # I047：FinMind 以 `date`（除權息基準日，約在除息日後 5 個營業日）過濾 end_date。
    # end=today 會漏掉除息日已過、基準日還沒到的事件，而 raw_dividend_history 一家只抓一次，
    # 這些事件就永遠不會進 dividend_event_list。和 query_dividend（I012）一樣往後多抓，
    # 再只留除息日 <= today：預告（除息日在未來）的事件不收，下游用 reference_date 當 as_of。
    end_str = (today + timedelta(days=FINMIND_DIVIDEND_RECORD_LAG_DAYS)).isoformat()
    dv_rows = await get_dividend(stock_id, start, end_str)
    events = [_dividend_row_to_event(r) for r in dv_rows]
    events = [e for e in events if e is not None and (e.get("reference_date") or "") <= today.isoformat()]
    events.sort(key=lambda e: e.get("cash_ex_dividend_date") or "", reverse=True)
    return {
        "found": True,
        "stock_id": stock_id,
        "events": events,
        "source": "FinMind v4 TaiwanStockDividend",
    }


# =====================================================================
# 5d) /api/company/{stock_id}/dividend/history/yfinance — yfinance 版
# =====================================================================
# 與 5c 同 spec，只換 upstream 為 yfinance Ticker.dividends。
@with_source_error_tracking
async def query_dividend_history_yfinance(stock_id: str) -> dict[str, Any]:
    stock_id = stock_id.strip()
    basic = await _get_basic(stock_id)
    market = basic.get("market") if basic else None
    end = date.today()
    start = (end - timedelta(days=365 * 20)).isoformat()
    end_str = end.isoformat()
    dv_rows = await get_dividend_yf(stock_id, market, start, end_str)
    events = [_dividend_row_to_event(r) for r in dv_rows]
    events = [e for e in events if e is not None]
    events.sort(key=lambda e: e.get("cash_ex_dividend_date") or "", reverse=True)
    return {
        "found": True,
        "stock_id": stock_id,
        "events": events,
        "source": "yfinance Ticker.dividends",
    }


def _dividend_row_to_event(r: dict) -> Optional[dict]:
    """共用：把 FinMind / yfinance TaiwanStockDividend-style row 轉為 event dict。

    只保留具備 CashExDividendTradingDate 的事件（因下游 _list 需以除息日為 as_of）。
    金額欄位缺失時以 0 補齊，維持與 _pick_dividend 完全相容。
    """
    ex_cash = r.get("CashExDividendTradingDate") or None
    ex_stock = r.get("StockExDividendTradingDate") or None
    if not ex_cash and not ex_stock:
        return None
    cash = _sum_amounts(r.get("CashEarningsDistribution"), r.get("CashStatutorySurplus"))
    stock = _sum_amounts(r.get("StockEarningsDistribution"), r.get("StockStatutorySurplus"))
    # 現金與股票股利都是 0：FinMind 把現金增資／減資除權也列成一筆（year「不適用」），不是股利事件（I024）
    if _is_non_dividend_row(r):
        return None
    return {
        "year": r.get("year"),
        "reference_date": ex_cash or ex_stock,
        "cash_dividend": cash,
        "stock_dividend": stock,
        "cash_ex_dividend_date": ex_cash,
        "cash_payment_date": r.get("CashDividendPaymentDate"),
        "stock_ex_dividend_date": ex_stock,
        "announcement_date": r.get("AnnouncementDate"),
    }


# =====================================================================
# 5e) /api/product-revenue/filers — MOPS 該月申報公司清單（v0.0.10）
# =====================================================================
# 設計理念（rule 15）：
#   MOPS「各項產品業務營收」IFRS 後改自願申報。若對 (公司 × 每月) 笛卡兒積
#   打 as_of endpoint，會落到 last_filed_ym 產生大量重複行。改由 MOPS 官方
#   的「該月該市場所有申報公司清單」endpoint (ajax_t05st08_all) 直接列出「真正
#   有申報的 (co_id, ym)」作為事件母體，_list.sql 由此攤平。
async def _mops_product_budget(work) -> Any:
    """限制在 UPSTREAM_TOTAL_BUDGET_S 內；逾時回 503（不被 http_cache 快取），已讀到的頁面留在磁碟。"""
    try:
        return await run_within_budget(work)
    except UpstreamBudgetExceeded as exc:
        raise UpstreamFetchError(f"MOPS t05st08: {exc}; pages read so far are kept, retry later") from None


@with_source_error_tracking
async def query_product_revenue_filers(ym: str, market: str) -> dict[str, Any]:
    ym = (ym or "").strip()
    market = (market or "").strip().lower()
    co_ids = await _mops_product_budget(get_product_revenue_filers(ym, market))
    return {
        "found": True,
        "ym": ym,
        "market": market,
        "co_ids": co_ids,
        "source": "MOPS ajax_t05st08_all",
    }


# =====================================================================
# 6) /api/company/{stock_id}/value-chain — 櫃買中心 產業價值鏈
# =====================================================================
# 註：query_product_revenue 定義在本檔最末（見 7) 區塊）。


@with_source_error_tracking
async def query_value_chain(stock_id: str) -> dict[str, Any]:
    stock_id = stock_id.strip()
    # 觸發背景載入（首次）
    asyncio.create_task(icchain.ensure_loaded(background=True))

    if not icchain.is_loaded():
        return {
            "found": True,
            "stock_id": stock_id,
            "status": "loading" if icchain.is_loading() else "unavailable",
            "memberships": [],
            "neighbors_by_chain": {},
            "source": "櫃買中心 產業價值鏈資訊平台 ic.tpex.org.tw",
        }

    memberships = icchain.get_memberships(stock_id)
    neighbors: dict[str, dict] = {}
    seen_chain_codes = {m["ic_code"] for m in memberships}
    for ic_code in seen_chain_codes:
        chain = icchain.get_chain(ic_code) or {}
        if not chain:
            continue
        # 彈性分段：按官方 HTML 出現順序建立 streams，可容納「上中下游」以外的分段名稱
        # （例如5300 人工智慧的「應用與服務／核心技術／運算資源」）。
        streams_ordered: list[dict] = []
        # 同時保留舊欄位 upstream/midstream/downstream（向後相容）
        legacy_buckets: dict[str, list[dict]] = {"upstream": [], "midstream": [], "downstream": []}
        legacy_map = {"上游": "upstream", "中游": "midstream", "下游": "downstream"}
        for seg_zh, tops in (chain.get("segments") or {}).items():
            companies_in_seg: list[dict] = []
            for top in tops:
                for sub in top.get("sub_chains", []):
                    for c in sub.get("companies", []):
                        companies_in_seg.append({
                            "stk_code": c["stk_code"],
                            "name": c["name"],
                            "top_name": top["top_name"],
                            "sub_name": sub["sub_name"],
                            "is_self": c["stk_code"] == stock_id,
                        })
            # 去重（按 stk_code）
            seen = set()
            dedup: list[dict] = []
            for c in companies_in_seg:
                if c["stk_code"] in seen:
                    continue
                seen.add(c["stk_code"])
                dedup.append(c)
            streams_ordered.append({"segment": seg_zh, "companies": dedup})
            legacy_key = legacy_map.get(seg_zh)
            if legacy_key is not None:
                legacy_buckets[legacy_key] = dedup
        neighbors[ic_code] = {
            "ic_name": chain.get("ic_name", ""),
            "streams": streams_ordered,
            **legacy_buckets,
        }

    return {
        "found": True,
        "stock_id": stock_id,
        "status": "ready",
        "memberships": memberships,
        "neighbors_by_chain": neighbors,
        "source": "櫃買中心 產業價值鏈資訊平台 ic.tpex.org.tw",
    }


# =====================================================================
# 聚合 endpoint /api/company/{stock_id} — 完全等價於原本回應
# =====================================================================
@with_source_error_tracking
async def query(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)

    # 先確認基本資料存在（決定是否提早 404）
    basic_raw = await _get_basic(stock_id)
    if not basic_raw:
        return {
            "found": False,
            "stock_id": stock_id,
            "as_of": as_of.isoformat(),
            "error": f"查無 {stock_id} 的上市櫃基本資料（可能為興櫃或已下市）",
        }

    # 平行呼叫 6 個獨立函式
    basic_r, bi_r, fin_r, rev_r, dv_r, vc_r = await asyncio.gather(
        query_basic(stock_id),
        query_business_items(stock_id),
        query_financials(stock_id, as_of_str),
        query_revenue(stock_id, as_of_str),
        query_dividend(stock_id, as_of_str),
        query_value_chain(stock_id),
    )

    return {
        "found": True,
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "basic": {
            "market": basic_r.get("market"),
            "company_name": basic_r.get("company_name"),
            "short_name": basic_r.get("short_name"),
            "english_name": basic_r.get("english_name"),
            "tax_id": basic_r.get("tax_id"),
            "paid_in_capital": basic_r.get("paid_in_capital"),
            "industry_code": basic_r.get("industry_code"),
            "industry_name": basic_r.get("industry_name"),
            "business_items": {
                "narrative": bi_r.get("narrative", []),
                "categories": bi_r.get("categories", []),
            },
            "general_manager": basic_r.get("general_manager"),
            "chairman": basic_r.get("chairman"),
            "incorporation_date": basic_r.get("incorporation_date"),
            "listing_date": basic_r.get("listing_date"),
            "website": basic_r.get("website"),
            "address": basic_r.get("address"),
        },
        "eps": fin_r["eps"],
        "revenue": {
            "latest_month_label": rev_r.get("latest_month_label"),
            "latest_month_value": rev_r.get("latest_month_value"),
            "latest_month_yoy_pct": rev_r.get("latest_month_yoy_pct"),
            "ttm_value": rev_r.get("ttm_value"),
            "ttm_yoy_pct": rev_r.get("ttm_yoy_pct"),
            "ttm_from_financial_statements": fin_r.get("revenue_ttm_from_financial_statements"),
        },
        "net_income": fin_r["net_income"],
        "operating_margin_pct": fin_r.get("operating_margin_pct"),
        "dividend": dv_r.get("dividend"),
        "sources": [
            "TWSE OpenAPI (上市公司基本資料)",
            "TPEx OpenAPI (上櫃公司基本資料)",
            "FinMind v4 (TaiwanStockFinancialStatements / MonthRevenue / Dividend)",
            "經濟部商工 (公司登記基本資料 - 所營事業)",
            "櫃買中心 產業價值鏈資訊平台 (上中下游定位)",
        ],
        "value_chain": {
            "status": vc_r.get("status"),
            "memberships": vc_r.get("memberships", []),
            "neighbors_by_chain": vc_r.get("neighbors_by_chain", {}),
        },
    }


# =====================================================================
# 搜尋
# =====================================================================
async def search_companies(keyword: str, limit: int = 20) -> list[dict]:
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    table = await load_basic_table()
    results = []
    for code, info in table.items():
        if (
            keyword in code
            or keyword in info.get("company_name", "")
            or keyword in info.get("short_name", "")
            or keyword.upper() in (info.get("english_name") or "").upper()
        ):
            results.append({
                "stock_id": code,
                "company_name": info.get("company_name"),
                "short_name": info.get("short_name"),
                "market": info.get("market"),
                "industry_name": industry_name(info.get("industry_code", ""), info.get("market", "上市")),
            })
            if len(results) >= limit:
                break
    return results


# =====================================================================
# 7) /api/company/{stock_id}/product-revenue — MOPS 主要產品比重
# =====================================================================
@with_source_error_tracking
async def query_product_revenue(stock_id: str, as_of_str: Optional[str] = None) -> dict[str, Any]:
    """查詢公司「各項產品業務營收統計表」（公開資訊觀測站 t05st08）。

    行為：
    - 當未提供 `as_of`：走「單一公司」流程（`ajax_t05st08`），
      回傳該公司「MOPS 上最後一次申報」期間之明細。
    - 當提供 `as_of`：走「彙總清單回溯」流程（`ajax_t05st08_all`），
      自 `as_of` 所在月份往回最多 24 個月，找出該公司本次起能找到的「最晚申報月份」之明細。
    """
    stock_id = stock_id.strip()
    as_of = _resolve_as_of(as_of_str)

    if as_of_str:
        # 走新流程：限定 as_of 之前（含當月）最晚申報期
        raw = await _mops_product_budget(get_product_revenue_at(stock_id, as_of.year, as_of.month))
    else:
        raw = await _mops_product_budget(get_product_revenue(stock_id))
    return {
        "found": bool(raw.get("found")),
        "stock_id": stock_id,
        "as_of": as_of.isoformat(),
        "year": raw.get("year"),
        "month": raw.get("month"),
        "company_name": raw.get("company_name"),
        "items": raw.get("items") or [],
        "sales_return": raw.get("sales_return"),
        "total_revenue": raw.get("total_revenue"),
        "notes": raw.get("notes"),
        "error": raw.get("error"),
        "source": "公開資訊觀測站 (MOPS) - 各項產品業務營收統計表 (t05st08)",
    }
