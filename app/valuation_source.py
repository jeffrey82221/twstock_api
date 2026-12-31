"""全市場本益比 / 殖利率 / 股價淨值比彙總資料源（TWSE BWIBBU_d）。

提供 `get_market_valuation_summary(d)` — 呼叫 TWSE per-day 全市場個股本益比 payload，
依 `company_basic_info.paid_in_capital` 估流通股數，逐股反推每股淨值 / 每股純益 /
每股股利，最後在全市場層級加總計算三大指標：

    market_per   = Σ市值 / Σ純益          （市值加權；只納入 PER 有效個股）
    market_pbr   = Σ市值 / Σ淨值          （市值加權；只納入 PBR 有效個股）
    market_yield = Σ現金股利 / Σ市值      （市值加權；yield=0 也計入分母）

上游 endpoint（單日全上市；下市 / 特別股 / 已下櫃不含）：
    https://www.twse.com.tw/exchangeReport/BWIBBU_d?response=json&date=YYYYMMDD&selectType=ALL
    對應頁面：https://www.twse.com.tw/zh/trading/historical/bwibbu-day.html
    欄位：[代號, 名稱, 殖利率(%), 股利年度, 本益比, 股價淨值比, 財報年/季, 收盤價]

**股數推導**：用 data_date 當天交易所公布的發行股數（上市 TWSE MI_QFIIS、上櫃 TPEx qfii；含庫藏股）。
全市場彙總從 I033 起、單股估值從 I050 起都這樣算：`paid_in_capital / 10`（面額 10 元慣例）對面額不是
10 元的股票會差 2 ～ 25 倍（國巨* 面額 2.5 元、世紀* 0.5 元），也會把之後的增減資套到歷史。只有當天日檔
沒有該股、或早於股數資料起點（上市 2004-02-11、上櫃 2007-05-02）時才退回 `paid_in_capital / 10`，
`calculation_method` 會寫明是哪一種。仍是估計值（未扣庫藏股），故標示為 `estimated_market_cap_weighted`。

**反推公式**（TWSE payload 只提供比率 + 收盤價）：
    每股淨值   BVPS = close / PBR              （PBR > 0 才成立）
    每股純益   EPS  = close / PER              （PER > 0 才成立）
    每股股利   DPS  = close * yield% / 100     （yield 可為 0；上游 yield 已為近四季）

**排除規則**（constituents 中 `excluded_reason` 註記）：
    * 收盤價缺 / 非數字 → 排除（無法算任何指標）
    * PBR 缺 / <= 0     → PBR 不加總；PER / yield 仍可能保留
    * PER 缺 / <= 0     → PER 不加總（EPS<=0 個股不計入分母 / 分子）
    * paid_in_capital 缺 → 完全排除（無法算市值權重）

排除細節：
    * per_included / pbr_included / yield_included 分別統計三個指標實際加總的股票數
    * `excluded_count` = 至少被一個指標排除的股票數（保留 payload 該股不進 sample）
    * `total_rows` = 上游 payload 原始筆數

磁碟 cache：`/tmp/valuation_cache/twse/{YYYYMMDD}.json.gz`（gzip JSON, atomic 寫 tmp then rename）
非交易日 / 上游空 payload 也 cache 空 dict，避免重打；但「今天」的空 payload 不 cache
（可能只是尚未收盤，收盤後要能重抓）。

**回溯最近交易日**：查詢日為非交易日（週末 / 國定假日）或當日尚未收盤時，往前逐日找
最近一個有資料的交易日（最多 `MAX_LOOKBACK_DAYS` 天，且不早於 `VALUATION_MIN_DATE`），
回應以 `data_date` 標示實際交易日，`date` 仍為查詢日。上游失敗時立即停止回溯
（`reason="upstream_error"`），避免在上游限流時連續多打。

**擴充空間**：`_fetch_twse_bwibbu_day(d)` 為 (date) 粒度純函式；
`iter_month_dates(year, month)` 提供未來逐月歷史補抓的日期序列 helper（本次不做 DB 寫入）。
"""
from __future__ import annotations

import asyncio
import calendar
import gzip
import json
import logging
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator, Optional

import httpx

from .delisted_source import delisted_on, loading_source
from .local_dirs import TMP, local_dir
from .request_deadline import attempt as attempt_within, run_with_deadline, shared, waiting_on
from .sources import (
    SourceError,
    UpstreamFetchError,
    _classify_http_exc,
    _http_get,
    _record_source_error,
    ensure_source_errors_buffer,
    get_source_errors,
    load_basic_table,
    record_bad_payload,
    source_error_causes,
    tpex_payload_state,
    twse_payload_state,
)

logger = logging.getLogger("twstock_api.valuation")

CACHE_ROOT = local_dir(TMP / "valuation_cache")

# BWIBBU_d 官方最早提供日：民國 94/9/2 = 2005-09-02（實測 2005 早期部分日期無資料，
# 但 2012 起穩定；保守取 2005-09-02 為下限）
VALUATION_MIN_DATE = date(2005, 9, 2)

TWSE_BWIBBU_URL = "https://www.twse.com.tw/exchangeReport/BWIBBU_d"

# 上櫃（I005）：TPEx 上櫃股票個股本益比、殖利率及股價淨值比（每日全上櫃 payload）。
# 欄位：[代號, 名稱, 本益比, 每股股利, 股利年度, 殖利率(%), 股價淨值比]，沒有收盤價；
# 收盤價取同日 TPEx dailyQuotes（與 /api/ohlcv 共用磁碟 cache）。
# 實測最早有資料日 2007-01-02（更早的日期回 stat ok + 空表）。
TPEX_PE_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate"
TPEX_VALUATION_MIN_DATE = date(2007, 1, 2)

# 回溯上限：台股最長連續休市為春節（約 9 天含週末），14 天留足餘裕
MAX_LOOKBACK_DAYS = 14

# 一次 API 請求（公司名單＋估值表＋行情＋股數＋重試＋回溯）的整體時間上限，必須明顯低於 Postgres 的
# `http.timeout_msec`（45 秒）。2026-12 在 GitHub runner 上，上櫃單股（1593 2017-05-05，要三份 TPEx 日檔）沒有卡住時
# 要 9–24 秒；有卡住時 34–42 秒，差的正好是一次 30 秒逾時。單次等待改成 10 秒：正常＋一次卡住（10.6 秒）是 20–35 秒。
# 單一檔案三次都卡住 = 3 × 10 + 0.6 + 1.2 = 31.8 秒，仍在上限內。
TOTAL_BUDGET_S = 35.0
ATTEMPT_TIMEOUT_S = 10.0

_CALCULATION_METHOD = (
    "estimated_market_cap_weighted "
    "(shares = paid_in_capital / 10; par-value convention)"
)
# 單股估值（I050）：股數取 data_date 當天的發行股數，日檔沒有該股或早於股數起點才退回 _CALCULATION_METHOD
_ISSUED_CALCULATION_METHOD = (
    "estimated_market_cap_weighted "
    "(shares = issued shares on data_date: TWSE MI_QFIIS / TPEx qfii)"
)
_MARKET_CALCULATION_METHOD = (
    "estimated_market_cap_weighted "
    "(shares = TWSE MI_QFIIS issued shares on data_date; fallback paid_in_capital / 10)"
)
# 已下市公司（I034）的單股估值：沒有現行實收資本額，股數取 data_date 當天的發行股數
_DELISTED_CALCULATION_METHOD = (
    "estimated_market_cap_weighted "
    "(shares = issued shares on data_date: TWSE MI_QFIIS / TPEx qfii; delisted company)"
)
_SOURCE = "TWSE BWIBBU_d (per-day)"
_SOURCE_TPEX = "TPEx peQryDate + dailyQuotes (per-day)"

# 台股面額慣例：10 元 / 股（絕大多數上市普通股）
PAR_VALUE = 10.0


# =============================================================================
# 磁碟 cache
# =============================================================================

# I055：TPEx 2025-01-02 起多了「財報年/季」；v1 快取存的是解析後的 row（財報年/季固定 None），換 key 讓修好的
# parser 重讀上游，不必刪舊檔。
_TPEX_CACHE = "tpex_v2"


def _cache_path(d: date, market: str = "twse") -> Path:
    return CACHE_ROOT / market / f"{d.strftime('%Y%m%d')}.json.gz"


def _cache_read(d: date, market: str = "twse") -> Optional[dict]:
    p = _cache_path(d, market)
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("valuation cache read failed %s: %s (discarding)", p, e)
        try:
            p.unlink()
        except Exception:
            pass
        return None


def _cache_write(d: date, payload: dict, market: str = "twse") -> None:
    p = _cache_path(d, market)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        tmp.replace(p)
    except Exception as e:
        logger.warning("valuation cache write failed %s: %s", p, e)


# =============================================================================
# 欄位工具
# =============================================================================

def _parse_float(s: Any) -> Optional[float]:
    """含千分位逗號 / 空白 / `-` / `--` 的字串轉 float；轉不出來回 None。"""
    if s is None:
        return None
    txt = str(s).strip().replace(",", "")
    if txt in ("", "-", "--", "N/A"):
        return None
    try:
        return float(txt)
    except Exception:
        return None


# =============================================================================
# TWSE BWIBBU_d — per-day 全上市 payload
# =============================================================================

async def _fetch_twse_bwibbu_day(d: date) -> Optional[dict[str, dict]]:
    """回傳 stk_code -> row dict（該日全上市股票 PER / PBR / 殖利率 / 收盤價）。

    * 非交易日（TWSE 明確回「沒有符合條件的資料」）→ `{}`（cache；今天除外，可能只是尚未收盤）
    * 上游失敗（重試 3 次仍失敗、或限流 / 封鎖等其他 stat）→ `None`（不 cache），讓呼叫端與「沒資料」區分（I010）
    """
    cached = _cache_read(d)
    if cached is not None:
        return cached

    url = (
        f"{TWSE_BWIBBU_URL}?response=json"
        f"&date={d.strftime('%Y%m%d')}&selectType=ALL"
    )
    waiting_on("TWSE", f"BWIBBU_d {d.isoformat()}")
    data: Optional[dict] = None
    last_exc: Optional[Exception] = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=ATTEMPT_TIMEOUT_S, follow_redirects=True,
                verify=False,
                headers={"User-Agent": "Mozilla/5.0 (twstock_api)"},
            ) as client:
                r = await client.get(url)
                r.raise_for_status()
                data = r.json()
            break
        except Exception as e:
            last_exc = e
            if attempt < 2:
                await asyncio.sleep(0.6 * (attempt + 1))
    if data is None:
        assert last_exc is not None
        status, msg, rl = _classify_http_exc(last_exc, url)
        _record_source_error(SourceError(
            source="TWSE", url=url, status_code=status, message=msg, is_rate_limited=rl,
        ))
        return None

    state = twse_payload_state(data)
    if state == "error":
        record_bad_payload("TWSE", url, data)
        return None
    parsed = _parse_bwibbu_payload(data) if state == "ok" else {}
    if state == "ok" and data.get("data") and not parsed:
        record_bad_payload("TWSE", url, {"stat": f"unparsed layout fields={data.get('fields')}"})
        return None   # 有資料卻解析不出來 = 版面變了，不可快取成非交易日（I010）
    if parsed or d < date.today():
        _cache_write(d, parsed)
    return parsed


async def _fetch_tpex_pe_day(d: date) -> Optional[dict[str, dict]]:
    """上櫃版 `_fetch_twse_bwibbu_day`：回傳與 `_parse_bwibbu_payload` 相同 row 形狀。

    PE payload 與同日 dailyQuotes（收盤價）合併後才寫 cache；任一上游失敗回 `None`（不 cache）。
    """
    if d < TPEX_VALUATION_MIN_DATE:
        return {}
    cached = _cache_read(d, _TPEX_CACHE)
    if cached is not None:
        return cached

    url = f"{TPEX_PE_URL}?date={d.strftime('%Y/%m/%d')}&response=json"
    waiting_on("TPEx", f"peQryDate {d.isoformat()}")
    try:
        data = await _http_get(url, timeout=ATTEMPT_TIMEOUT_S, retries=2, source_name="TPEx")
    except Exception:
        return None
    if tpex_payload_state(data, d) == "error":
        record_bad_payload("TPEx", url, data)
        return None
    pe_rows = _parse_tpex_pe_payload(data)
    if pe_rows:
        from .ohlcv_source import fetch_tpex_daily_quotes_checked
        try:
            quotes = await attempt_within(
                "TPEx", f"dailyQuotes {d.isoformat()}", lambda: fetch_tpex_daily_quotes_checked(d),
                timeout_s=ATTEMPT_TIMEOUT_S, attempts=2)
        except UpstreamFetchError:
            return None         # 已記錄
        if not quotes:          # None = 失敗；{} = PE 有資料但行情沒有 → 也視為失敗，不凍結
            return None
        for code, row in pe_rows.items():
            row["close_price"] = (quotes.get(code) or {}).get("close")
    if pe_rows or d < date.today():
        _cache_write(d, pe_rows, _TPEX_CACHE)
    return pe_rows


_TPEX_PERIOD = re.compile(r"^\s*(\d{2,3})\s*Q\s*([1-4])\s*$", re.I)


def _tpex_period(value: Any) -> Optional[str]:
    """TPEx「財報年/季」`115Q3` → 與 TWSE BWIBBU 相同的 `115/3`（I055）；空值回 None，認不得的格式原樣保留。"""
    text = str(value or "").strip()
    if not text or text in ("-", "--", "N/A"):
        return None
    m = _TPEX_PERIOD.match(text)
    return f"{int(m.group(1))}/{m.group(2)}" if m else text


def _parse_tpex_pe_payload(data: dict) -> dict[str, dict]:
    """TPEx peQryDate tables[0] 欄位：[代號, 名稱, 本益比, 每股股利, 股利年度, 殖利率(%), 股價淨值比]，
    2025-01-02 起多第 8 欄「財報年/季」（例 `115Q3`，I055；2024-12-30 還是 7 欄）。"""
    tables = data.get("tables") or []
    rows = (tables[0].get("data") or []) if tables else []
    out: dict[str, dict] = {}
    for row in rows:
        if not row or len(row) < 7:
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        out[code] = {
            "stock_name": str(row[1]).strip(),
            "close_price": None,
            "dividend_yield": _parse_float(row[5]),
            "dividend_year": str(row[4]).strip() or None,
            "per": _parse_float(row[2]),
            "pbr": _parse_float(row[6]),
            "financial_report_period": _tpex_period(row[7]) if len(row) >= 8 else None,
        }
    return out


async def _fetch_latest_trading_day(
    d: date, max_lookback_days: int = MAX_LOOKBACK_DAYS, market: str = "上市",
) -> tuple[Optional[date], Optional[dict[str, dict]]]:
    """從 d 往前找最近一個有資料的交易日。

    回傳：
      * `(data_date, payload)`：找到交易日（payload 非空）
      * `(None, {})`：回溯範圍內全部無資料
      * `(None, None)`：途中上游失敗（立即停止，不再往前打）
    """
    otc = market == "上櫃"
    min_date = TPEX_VALUATION_MIN_DATE if otc else VALUATION_MIN_DATE
    fetch = _fetch_tpex_pe_day if otc else _fetch_twse_bwibbu_day
    floor = max(min_date, d - timedelta(days=max(max_lookback_days, 0)))
    current = d
    while current >= floor:
        payload = await fetch(current)
        if payload is None:
            return None, None
        if payload:
            return current, payload
        current -= timedelta(days=1)
    return None, {}


_BWIBBU_FIELD_NAMES = {
    "close_price": "收盤價", "dividend_yield": "殖利率(%)", "dividend_year": "股利年度",
    "per": "本益比", "pbr": "股價淨值比", "financial_report_period": "財報年/季",
}
# 沒有 `fields` 時沿用近年 8 欄位置
_BWIBBU_DEFAULT_FIELDS = ["證券代號", "證券名稱", "收盤價", "殖利率(%)", "股利年度", "本益比", "股價淨值比", "財報年/季"]


def _parse_bwibbu_payload(data: dict) -> dict[str, dict]:
    """解析 BWIBBU_d JSON payload，回 stk_code -> row（依 `fields` 名稱對應欄位）。

    版面（2026-11-25 實測）：
      * 2017-04 中以前：5 欄 [證券代號, 證券名稱, 本益比, 殖利率(%), 股價淨值比]，沒有收盤價
        → close_price / dividend_year / financial_report_period 為 None
      * 之後：8 欄 [證券代號, 證券名稱, 收盤價, 殖利率(%), 股利年度, 本益比, 股價淨值比, 財報年/季]
    舊版固定要求 8 欄，2017-04 以前的交易日全部解析成空 dict 並被快取成「非交易日」（I010）。
    """
    if not isinstance(data, dict) or (data.get("stat") or "").upper() != "OK":
        return {}
    fields = [str(f).strip() for f in (data.get("fields") or _BWIBBU_DEFAULT_FIELDS)]
    index = {name: i for i, name in enumerate(fields)}
    if "本益比" not in index:
        return {}
    out: dict[str, dict] = {}
    for row in data.get("data") or []:
        if not row or len(row) < len(fields):
            continue
        code = str(row[0]).strip()
        if not code:
            continue
        item: dict[str, Any] = {"stock_name": str(row[1]).strip()}
        for key, name in _BWIBBU_FIELD_NAMES.items():
            i = index.get(name)
            raw = row[i] if i is not None else None
            if key in ("dividend_year", "financial_report_period"):
                item[key] = (str(raw).strip() or None) if raw is not None else None
            else:
                item[key] = _parse_float(raw)
        out[code] = item
    return out


# =============================================================================
# 反推公式（每股層級）
# =============================================================================

def derive_per_share(
    close: Optional[float],
    per: Optional[float],
    pbr: Optional[float],
    yld: Optional[float],
) -> dict[str, Optional[float]]:
    """反推每股淨值 / 每股純益 / 每股股利。

    * BVPS = close / PBR      當 close, PBR > 0
    * EPS  = close / PER      當 close, PER > 0
    * DPS  = close * yld / 100 當 close, yld 已知；yld 可為 0

    close 缺 / <=0 → 三個都 None。
    """
    if close is None or close <= 0:
        return {"eps": None, "bvps": None, "dps": None}
    bvps = close / pbr if (pbr is not None and pbr > 0) else None
    eps = close / per if (per is not None and per > 0) else None
    dps = close * (yld / 100.0) if (yld is not None and yld >= 0) else None
    return {"eps": eps, "bvps": bvps, "dps": dps}


# =============================================================================
# 三個比率的每股基準能不能用（I087）
# =============================================================================

# 官方的每股盈餘、每股淨值、每股股利各自在不同時間換成新股數。增資、配股後通常等到下一季財報才更新，減資多半立刻調整，
# 所以不能只看股數有沒有變，要同時看每股值有沒有跟著變。門檻用 2017–2026 全市場日檔驗證，見 fixes/I087.md。
SHARES_CHANGED = 1.2            # 股數和財報季底差 20% 以上才算變動
SHARES_SUSPECT = 5.0            # 股數差 5 倍以上、股價卻沒有反向變動：官方股數多一位或少一位
EPS_MOVED = 5.0                 # 股數沒變、每股盈餘卻差 5 倍以上：多半是真的盈餘變動，少數是換股前先換成新股數
_ADJUSTED_WITHIN = 1.5          # 每股值 × 股數的變動在 1.5 倍以內 = 官方已換成新股數


def report_quarter_end(period: Optional[str]) -> Optional[date]:
    """「財報年/季」`115/2` → 2026-06-30；空值或認不得的格式回 None。"""
    m = re.fullmatch(r"(\d{2,3})/([1-4])", (period or "").strip())
    if not m:
        return None
    month = int(m.group(2)) * 3
    year = int(m.group(1)) + 1911
    return date(year, month, calendar.monthrange(year, month)[1])


def _follows_shares(value_ratio: float, shares_ratio: float) -> bool:
    """每股值的變動比較接近「股數變幾倍就除以幾倍」，而不是「沒有動」。"""
    off = abs(math.log(value_ratio * shares_ratio))
    return off < abs(math.log(value_ratio)) and off <= max(math.log(_ADJUSTED_WITHIN), abs(math.log(shares_ratio)) / 2)


def basis_status(now: dict, reference: Optional[dict], shares_ratio: Optional[float]) -> dict[str, Optional[str]]:
    """四個標示：股數，以及本益比、淨值比、殖利率的每股基準。官方原值不改。

    `now`、`reference`（財報季底那個交易日）是 `build_constituent_row` 的列。
    """
    keys = {"per_basis_status": "eps_ttm", "pbr_basis_status": "bvps", "dividend_yield_basis_status": "dps"}
    changed = shares_ratio is not None and abs(math.log(shares_ratio)) >= math.log(SHARES_CHANGED)
    shares = "unknown" if shares_ratio is None else "changed" if changed else "ok"
    if changed and reference is not None and abs(math.log(shares_ratio)) >= math.log(SHARES_SUSPECT):
        price_ratio = now["close_price"] / reference["close_price"]
        if abs(math.log(price_ratio * shares_ratio)) > abs(math.log(price_ratio)):
            shares, changed = "suspect", False
    out: dict[str, Optional[str]] = {"shares_status": shares}
    for status, key in keys.items():
        value, before = now[key], (reference or {}).get(key)
        if value is None:
            out[status] = "no_value"
        elif key == "dps" and value > now["close_price"]:
            out[status] = "dividend_exceeds_price"
        elif shares == "unknown":
            out[status] = "unknown"
        elif key == "eps_ttm" and not changed and before and abs(math.log(value / before)) >= math.log(EPS_MOVED):
            out[status] = "eps_moved_5x"
        elif not changed or value == 0:
            out[status] = "ok"
        elif not before:
            out[status] = "unknown"
        else:
            out[status] = "ok" if _follows_shares(value / before, shares_ratio) else "shares_changed"
    return out


# =============================================================================
# 單股層級：反推每股資料 + 估市值 → constituent row
# =============================================================================

def build_constituent_row(
    code: str,
    row: dict,
    basic_entry: Optional[dict],
) -> tuple[Optional[dict], Optional[str]]:
    """由 (BWIBBU_d row + company_basic_info entry) 建構一筆 constituent。

    共用給 market aggregator（loop 用）與 by-company endpoint（單筆用）。

    * 股數 = paid_in_capital / PAR_VALUE(10)（台股面額慣例；估算值）
    * 三個指標 (PER / PBR / yield) 分別判斷是否可反推，缺哪個就 flag 該指標為 False

    回傳 `(row_dict, None)` 表示成功；
    回傳 `(None, reason)` 表示整筆排除，`reason ∈ {"no_price", "no_shares"}`。
    """
    close = row.get("close_price")
    per = row.get("per")
    pbr = row.get("pbr")
    yld = row.get("dividend_yield")

    b = basic_entry or {}
    pic = b.get("paid_in_capital")
    name = (b.get("short_name") or "").strip() or row.get("stock_name")

    if close is None or close <= 0:
        return None, "no_price"
    if not pic or pic <= 0:
        return None, "no_shares"

    shares = pic / PAR_VALUE
    mv = close * shares

    derived = derive_per_share(close, per, pbr, yld)
    eps = derived["eps"]
    bvps = derived["bvps"]
    dps = derived["dps"]

    return (
        {
            "stk_code": code,
            "stock_name": name,
            "close_price": close,
            "per": per,
            "pbr": pbr,
            "dividend_yield_pct": yld,
            "estimated_shares": shares,
            "market_cap": mv,
            "eps_ttm": eps,
            "bvps": bvps,
            "dps": dps,
            "included_in_per": eps is not None,
            "included_in_pbr": bvps is not None,
            "included_in_yield": dps is not None,
            # I025：TWSE 換季（PER／PBR 跳動）的基準；TPEx peQryDate 2025-01-02 起才有（I055），之前為 None
            "financial_report_period": row.get("financial_report_period"),
            "dividend_year": row.get("dividend_year"),
        },
        None,
    )


# =============================================================================
# 全市場加總 / 指標計算
# =============================================================================

def aggregate_market_summary(
    payload: dict[str, dict],
    basic: dict[str, dict],
    sample_size: int = 5,
    shares_on_date: Optional[dict[str, float]] = None,
) -> dict:
    """把 (per-day per-stock payload, company_basic_info) 加總成全市場指標。

    * 股數：`shares_on_date`（當天 TWSE MI_QFIIS 的發行股數，I033）優先；沒有才退回現行
      `paid_in_capital / 10`（面額慣例），並計入 `shares_from_current_basic`
    * `not_in_current_list`：當天有交易、但不在現行上市清單的家數（之後下市，存活者偏差的量測，pit_audit K4）
    * 三個指標分別維護各自的納入集合，缺哪個排除哪個

    回傳結構見 module docstring；由 endpoint 補上 date / market_scope / source 等 meta。
    """
    total_market_cap_per = 0.0
    total_market_cap_pbr = 0.0
    total_market_cap_yield = 0.0
    total_market_cap_all = 0.0  # 至少 close + shares 有效者
    total_net_income = 0.0
    total_book_value = 0.0
    total_cash_dividend = 0.0

    per_included = 0
    pbr_included = 0
    yield_included = 0
    excluded_no_shares = 0
    excluded_no_price = 0
    included_any = 0
    total_rows = len(payload)

    constituents: list[dict] = []

    shares_from_date = 0
    shares_from_current_basic = 0
    not_in_current_list = 0
    for code, row in payload.items():
        b = basic.get(code)
        if b is None:
            not_in_current_list += 1
        hist = (shares_on_date or {}).get(code)
        if hist:
            # 用當天的股數（I033）：現行實收資本額會把之後的增資／減資套到歷史，下市股則根本沒有
            b = {**(b or {}), "paid_in_capital": hist * PAR_VALUE}
        c, reason = build_constituent_row(code, row, b)
        if c is not None:
            if hist:
                shares_from_date += 1
            else:
                shares_from_current_basic += 1
        if c is None:
            if reason == "no_price":
                excluded_no_price += 1
            elif reason == "no_shares":
                excluded_no_shares += 1
            continue

        mv = c["market_cap"]
        shares = c["estimated_shares"]
        eps = c["eps_ttm"]
        bvps = c["bvps"]
        dps = c["dps"]

        total_market_cap_all += mv
        included_any += 1

        if c["included_in_per"]:
            total_market_cap_per += mv
            total_net_income += eps * shares
            per_included += 1
        if c["included_in_pbr"]:
            total_market_cap_pbr += mv
            total_book_value += bvps * shares
            pbr_included += 1
        if c["included_in_yield"]:
            total_market_cap_yield += mv
            total_cash_dividend += dps * shares
            yield_included += 1

        if len(constituents) < sample_size:
            constituents.append(c)

    market_per = (
        total_market_cap_per / total_net_income
        if total_net_income > 0 else None
    )
    market_pbr = (
        total_market_cap_pbr / total_book_value
        if total_book_value > 0 else None
    )
    market_yield = (
        total_cash_dividend / total_market_cap_yield * 100.0
        if total_market_cap_yield > 0 else None
    )

    excluded_count = total_rows - included_any

    return {
        "total_market_cap": total_market_cap_all,
        "total_market_cap_per_basis": total_market_cap_per,
        "total_market_cap_pbr_basis": total_market_cap_pbr,
        "total_market_cap_yield_basis": total_market_cap_yield,
        "total_net_income": total_net_income,
        "total_book_value": total_book_value,
        "total_cash_dividend": total_cash_dividend,
        "market_per": market_per,
        "market_pbr": market_pbr,
        "market_dividend_yield_pct": market_yield,
        "total_rows": total_rows,
        "constituent_count": included_any,
        "per_included": per_included,
        "pbr_included": pbr_included,
        "yield_included": yield_included,
        "excluded_count": excluded_count,
        "excluded_no_price": excluded_no_price,
        "excluded_no_shares": excluded_no_shares,
        "shares_from_date": shares_from_date,
        "shares_from_current_basic": shares_from_current_basic,
        "not_in_current_list": not_in_current_list,
        "sample_constituents": constituents,
    }


# =============================================================================
# 對外主函式
# =============================================================================

async def _issued_shares_day(d: date, market: str) -> dict[str, dict]:
    """`fetch_issued_shares_day`（與外資持股 API 共用、單次可等 30 秒）加上這支 API 自己的單次等待上限與重試。"""
    from .foreign_ownership_source import fetch_issued_shares_day
    source, what = ("TPEx", "qfii") if market == "上櫃" else ("TWSE", "MI_QFIIS")
    return await attempt_within(source, f"{what} {d.isoformat()}", lambda: fetch_issued_shares_day(d, market),
                                timeout_s=ATTEMPT_TIMEOUT_S, attempts=2)


async def _within_budget(subject: str, work: Any) -> dict:
    """整個請求最多 TOTAL_BUDGET_S 秒；上游失敗時把上游名稱與原因寫進 log 與 `error`（endpoint 的 detail）。"""
    ensure_source_errors_buffer()
    seen = len(get_source_errors())

    try:
        result = await run_with_deadline(work, TOTAL_BUDGET_S)
    except UpstreamFetchError as exc:
        recorded = source_error_causes(seen)
        # 等別的請求的共用載入時，原因記在那個請求，這裡只有例外訊息；反過來例外訊息可能沒有上游名稱，要用紀錄的。
        error = recorded if str(exc) in recorded else f"{exc} [{recorded}]" if recorded else str(exc)
        logger.error("[valuation] upstream failure %s :: %s", subject, error)
        raise UpstreamFetchError(error) from exc
    if result.get("reason") == "upstream_error":
        result["error"] = source_error_causes(seen) or "no detail"
        logger.error("[valuation] upstream failure %s :: %s", subject, result["error"])
    return result


async def _basic_with_shares_on(code: str, row: Optional[dict], d: date, market: str) -> tuple[Optional[dict], bool]:
    """用 d 當天的發行股數（上市 MI_QFIIS、上櫃 TPEx qfii）換算股數：已下市公司（I034）與現行公司（I050）都走這裡。

    回 `(row, from_date)`：`from_date` = 股數是否取自當天日檔。d 早於股數資料起點、或日檔有資料但沒有該股時
    回原列（現行公司退回 `paid_in_capital / 10`；已下市公司沒有 paid_in_capital → no_shares）。
    上游失敗（含交易日日檔整份為空）直接傳遞，讓 endpoint 回 502。
    """
    from .foreign_ownership_source import MIN_DATE, TPEX_MIN_DATE
    if d < (TPEX_MIN_DATE if market == "上櫃" else MIN_DATE):
        return row, False
    day = await _issued_shares_day(d, market)
    shares = (day.get(code) or {}).get("issued_shares")
    if not shares:
        return row, False
    return {**(row or {}), "paid_in_capital": shares * PAR_VALUE}, True


async def _shares_on_or_before(d: date, market: str) -> tuple[Optional[date], dict[str, dict]]:
    """d 或之前最近一個交易日的發行股數日檔。非交易日的日檔是空的，往前找；上游失敗直接傳遞。"""
    from . import foreign_ownership_source as fo
    otc = market == "上櫃"
    fetch, source, what = ((fo._fetch_tpex_day, "TPEx", "qfii") if otc else (fo._fetch_day, "TWSE", "MI_QFIIS"))
    floor = max(fo.TPEX_MIN_DATE if otc else fo.MIN_DATE, d - timedelta(days=MAX_LOOKBACK_DAYS))
    while d >= floor:
        rows = await attempt_within(source, f"{what} {d.isoformat()}", lambda day=d: fetch(day),
                                    timeout_s=ATTEMPT_TIMEOUT_S, attempts=2)
        if rows:
            return d, rows
        d -= timedelta(days=1)
    return None, {}


async def _with_basis_status(c: dict, data_date: date, market: str, shares_from_date: bool) -> dict:
    """加上 I087 的欄位。每季只多讀一次財報季底的股數與估值日檔（全市場共用磁碟 cache）。"""
    quarter_end = report_quarter_end(c["financial_report_period"])
    ref_date = shares_ratio = reference = None
    if quarter_end is not None and quarter_end <= data_date and shares_from_date:
        ref_date, day = await _shares_on_or_before(quarter_end, market)
        before = (day.get(c["stk_code"]) or {}).get("issued_shares")
        if before:
            shares_ratio = c["estimated_shares"] / before
            fetch = _fetch_tpex_pe_day if market == "上櫃" else _fetch_twse_bwibbu_day
            payload = await fetch(ref_date)
            if payload is None:
                raise UpstreamFetchError(f"valuation table for {ref_date.isoformat()} failed")
            reference, _ = build_constituent_row(
                c["stk_code"], payload.get(c["stk_code"]) or {}, {"paid_in_capital": before * PAR_VALUE})
    return {
        **c,
        "basis_reference_date": ref_date.isoformat() if ref_date else None,
        "shares_change_ratio": round(shares_ratio, 4) if shares_ratio else None,
        **basis_status(c, reference, shares_ratio),
    }


async def get_market_valuation_summary(d: date, sample_size: int = 5) -> dict:
    """取得 d 當日（或之前最近交易日）全市場 PER / 殖利率 / 股價淨值比彙總。

    * d 為非交易日 / 尚未收盤 → 回溯最近交易日，`data_date` 標示實際日期
    * 回溯範圍內都沒資料 → `found=False`，`reason="no_market_data"`（endpoint 回 404）
    * 上游失敗 → `found=False`，`reason="upstream_error"`，`error` 指出上游與原因（endpoint 回 502）
    * 超過 TOTAL_BUDGET_S 或公司名單抓不到 → `UpstreamFetchError`（endpoint 回 503）
    """
    return await _within_budget(f"market date={d.isoformat()}", _market_valuation_summary(d, sample_size))


async def _market_valuation_summary(d: date, sample_size: int) -> dict:
    data_date, payload = await _fetch_latest_trading_day(d)
    base = {
        "date": d.isoformat(),
        "data_date": data_date.isoformat() if data_date else None,
        "market_scope": "TWSE (上市)",
        "calculation_method": _MARKET_CALCULATION_METHOD,
        "source": _SOURCE,
    }
    if not payload:
        return {
            "found": False,
            **base,
            "reason": "upstream_error" if payload is None else "no_market_data",
            "summary": None,
        }

    basic = await shared(load_basic_table, "listed-company list", loading_source)
    # I033：歷史市值權重要用「當天」的發行股數。MI_QFIIS 每個交易日列出全部上市股（含之後下市的）。
    # 上游失敗時回 upstream_error（不退回現行股數，否則錯的權重會被凍結），讓 retry_failed 重試。
    # data_date 是 BWIBBU 的交易日：MI_QFIIS 整份為空也算上游失敗（否則全部成分股改用現行股數，重現 I033）；
    # 只有日檔有資料、個別股票缺股數時才走現行股數 fallback。
    try:
        qfiis = await _issued_shares_day(data_date, "上市")
    except Exception:
        return {"found": False, **base, "reason": "upstream_error", "summary": None}
    shares_on_date = {code: r.get("issued_shares") for code, r in qfiis.items() if r.get("issued_shares")}
    agg = aggregate_market_summary(payload, basic, sample_size=sample_size, shares_on_date=shares_on_date)
    return {"found": True, **base, "reason": None, "summary": agg}


# =============================================================================
# By-company 對外主函式
# =============================================================================

async def get_company_valuation(stock_id: str, d: date) -> dict:
    """取得單一上市 / 上櫃公司於 d 當日（或之前最近交易日）的估值單股明細。

    市場別取自 `company_basic_info`：上櫃走 TPEx peQryDate + dailyQuotes（2007-01-02 起，I005），
    其餘走 TWSE BWIBBU_d。回應格式相同，`source` 標示實際來源。

    * d 為非交易日 / 尚未收盤 → 回溯最近交易日，`data_date` 標示實際日期
    * 回溯範圍內都沒資料 → `found=False`，`reason="no_market_data"`（endpoint 回 404）
    * 上游失敗 → `found=False`，`reason="upstream_error"`，`error` 指出上游與原因（endpoint 回 502）
    * 超過 TOTAL_BUDGET_S、公司名單或股數抓不到 → `UpstreamFetchError`（endpoint 回 502）
    * 股票代號不在該交易日 payload 中 → 上市：`found=False`，`reason="stock_id_not_listed"`
      （不往前找：BWIBBU_d 每個交易日都列出全部上市股，當天沒有就代表不在涵蓋範圍）；
      上櫃：TPEx peQryDate 不列停止買賣的股票，在回溯窗口內往前找有列的交易日，找不到才回 `stock_id_not_listed`（I056）
    * 該股當天沒有收盤價（只有零股成交）→ 在回溯窗口內往前找該股有收盤價的交易日；
      找不到才回 `found=False`、`reason="no_price"`
    * 該交易日有資料但缺 shares → `found=False`，reason 對應雷同 market aggregator
    * 有完整資料 → `found=True`，`constituent` 含反推後的每股資料 + 估算股數 / 市值
    """
    code = (stock_id or "").strip()
    return await _within_budget(f"stock_id={code} date={d.isoformat()}", _company_valuation(code, d))


async def _company_valuation(code: str, d: date) -> dict:
    basic = await shared(load_basic_table, "listed-company list", loading_source)
    # 已下市公司（I034）：現行清單沒有 → 已下市名單（終止日前）；股數改用當天的發行股數（同 I033）
    delisted = None if (not code or code in basic) else await shared(
        lambda: delisted_on(code, d), "delisted-company list", loading_source)
    market = ((basic.get(code) or delisted) or {}).get("market") or "上市"

    shares_from_date = False

    def _result(found: bool, reason: Optional[str], data_date: Optional[date] = None,
                constituent: Optional[dict] = None) -> dict:
        if delisted is not None:
            method = _DELISTED_CALCULATION_METHOD
        else:
            method = _ISSUED_CALCULATION_METHOD if shares_from_date else _CALCULATION_METHOD
        return {
            "found": found,
            "date": d.isoformat(),
            "data_date": data_date.isoformat() if data_date else None,
            "stock_id": code,
            "reason": reason,
            "calculation_method": method,
            "source": _SOURCE_TPEX if market == "上櫃" else _SOURCE,
            "constituent": constituent,
        }

    if not code:
        return _result(False, "stock_id_not_listed")

    data_date, payload = await _fetch_latest_trading_day(d, market=market)
    if payload is None:
        return _result(False, "upstream_error")
    if not payload:
        return _result(False, "no_market_data")

    row = payload.get(code)
    # I056：TPEx peQryDate 不列當天停止買賣（整天沒有成交）的上櫃股（8932 2026-03-02 ～ 03-06、5904 2026-08-03 ～ 06），
    # BWIBBU_d 則照列、由下面的 no_price 回溯。上櫃當天不在表裡時同樣在回溯窗口內往前找這檔最近一個有列的交易日，
    # 兩個市場的停牌日都得到「最近一個交易日」的估值；窗口內都沒有才回 stock_id_not_listed。
    if row is None and market == "上櫃":
        lookback_floor = d - timedelta(days=MAX_LOOKBACK_DAYS)
        probe = data_date
        while row is None and probe is not None and probe - timedelta(days=1) >= lookback_floor:
            prev = probe - timedelta(days=1)
            prev_date, prev_payload = await _fetch_latest_trading_day(prev, (prev - lookback_floor).days, market=market)
            if prev_payload is None:
                return _result(False, "upstream_error")
            if not prev_payload:
                break
            probe = prev_date
            row = prev_payload.get(code)
        if row is not None:
            data_date = probe
    if row is None:
        return _result(False, "stock_id_not_listed", data_date)

    # 股數取 data_date 當天的發行股數（I034 已下市、I050 現行公司）：現行 paid_in_capital / 10 對面額不是 10 元的
    # 股票差 2 ～ 25 倍，也會把之後的增減資套到歷史
    base = delisted if delisted is not None else basic.get(code)
    shares_basic, shares_from_date = await _basic_with_shares_on(code, base, data_date, market)
    c, reason = build_constituent_row(code, row, shares_basic)
    # 當天沒有整股成交（只有零股）→ 收盤價「---」：在同一個回溯窗口內往前找這檔最近一個有收盤價的
    # 交易日，與「非交易日回溯」同語意（例：1264 德麥 2025-09-05 只有零股成交）。
    # 舊版 BWIBBU_d（2017-04 前）整張表都沒有收盤價欄，往前找也不會有 → 只在「別檔有收盤價」時回溯。
    floor = d - timedelta(days=MAX_LOOKBACK_DAYS)
    has_close_column = any((r or {}).get("close_price") is not None for r in payload.values())
    while (c is None and reason == "no_price" and has_close_column and data_date is not None
           and data_date - timedelta(days=1) >= floor):
        prev = data_date - timedelta(days=1)
        prev_date, prev_payload = await _fetch_latest_trading_day(prev, (prev - floor).days, market=market)
        if prev_payload is None:
            return _result(False, "upstream_error")
        if not prev_payload or code not in prev_payload:
            break
        data_date = prev_date
        shares_basic, shares_from_date = await _basic_with_shares_on(code, base, data_date, market)
        c, reason = build_constituent_row(code, prev_payload[code], shares_basic)
    if c is None:
        return _result(False, reason, data_date)
    return _result(True, None, data_date, await _with_basis_status(c, data_date, market, shares_from_date))


# =============================================================================
# 未來歷史補抓 helper（本次不做 DB 寫入；保留擴充空間）
# =============================================================================

def iter_month_dates(year: int, month: int) -> Iterator[date]:
    """產生指定年月的所有日期序列，供未來逐月歷史補抓使用。

    範例：
        async def backfill_month(year: int, month: int):
            for d in iter_month_dates(year, month):
                payload = await _fetch_twse_bwibbu_day(d)
                # ... 後續持久化步驟 ...
    """
    if not (2000 <= year <= 9999) or not (1 <= month <= 12):
        raise ValueError(f"invalid year/month: {year}/{month}")
    last_day = calendar.monthrange(year, month)[1]
    d = date(year, month, 1)
    while d <= date(year, month, last_day):
        yield d
        d += timedelta(days=1)
