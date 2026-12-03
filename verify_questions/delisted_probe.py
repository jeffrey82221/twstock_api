"""已下市股票的 endpoint 實測（I034 方案 A 的前置調查與驗收）。

對幾檔已下市公司，在「當時仍上市」的日期打本機 API（port 5002）的每個個股 endpoint，
把結果分成四類：
  OK       found=true（另外印出資料量，found=true 不等於可用，報告要再看資料新不新）
  GATE     0.5 秒內回 found=false／404：app 沒有呼叫上游就拒絕（通常是 load_basic_table() 查不到）
  TIMEOUT  上游 504／timeout：要重跑才知道
  NODATA   有呼叫上游、上游沒有資料
方案 A（2026-12-03）後：日 K、估值、法人、借券、外資持股 5 個 endpoint 應全部 OK（借券可能是快取命中的無資料，
回應 404 但不是 app 擋）；基本資料、營業項目、財務分析等 MOPS 系列仍是 GATE／NODATA——上游已移除下市公司（L0）。

用法（repo 根目錄；只用標準函式庫）：
    python3 -I verify_questions/delisted_probe.py out.json            # 不含 yfinance
    python3 -I verify_questions/delisted_probe.py out.json --yfinance # 只打 yfinance（每個可能卡到 timeout）
"""
from __future__ import annotations

import calendar
import datetime
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://localhost:5002"
TIMEOUT = 90
# code: (name, market, 一個仍上市的取樣日)。2026-12-02 選的：上市／上櫃、終止年份分散
STOCKS = {
    "2325": ("矽品", "上市", "2017-05-05"),     # 2018-04-30 終止（併入日月光投控）
    "2448": ("晶電", "上市", "2019-05-05"),     # 2021-01-06
    "3682": ("亞太電", "上市", "2023-05-05"),   # 2023-12-15
    "2888": ("新光金", "上市", "2024-05-05"),   # 2025-07-24
    "5820": ("日盛金", "上櫃", "2022-05-05"),   # 2022-11-11
    "4130": ("健亞", "上櫃", "2024-05-05"),
}


def endpoints(code: str, day: str) -> dict[str, str]:
    d = datetime.date.fromisoformat(day)
    ms, y = d.replace(day=1), d.year
    pm = (ms - datetime.timedelta(days=1)).replace(day=1)
    me = d.replace(day=calendar.monthrange(y, d.month)[1])
    return {
        "basic": f"/api/company/{code}/basic",
        "business-items": f"/api/company/{code}/business-items",
        "ohlcv": f"/api/ohlcv?stk_code={code}&from={ms}&to={me}",
        "company-valuation": f"/api/company-valuation?stock_id={code}&date={day}",
        "institutional": f"/api/institutional-net-buy-sell?stk_code={code}&date={day}",
        "foreign-ownership": f"/api/company/{code}/foreign-ownership?as_of={day}",
        "sbl-history": f"/api/company/{code}/sbl-history?as_of={day}",
        "revenue": f"/api/company/{code}/revenue?as_of={ms}",
        "revenue/twse": f"/api/company/{code}/revenue/twse?as_of={ms}",
        "product-revenue": f"/api/company/{code}/product-revenue?as_of={pm}",
        "quarterly-financials": f"/api/company/{code}/quarterly-financials?as_of={y - 1}-12-31",
        "financials": f"/api/company/{code}/financials?as_of={y - 1}-01-01",
        "financial-analysis": f"/api/v1/fundamentals/financial-analysis?stock_id={code}&year={y - 1}",
        "dividend": f"/api/company/{code}/dividend?as_of={y}-09-01",
        "dividend/history": f"/api/company/{code}/dividend/history",
        "news/finmind": f"/api/company/{code}/news/finmind?as_of={day}",
        "financials/yfinance": f"/api/company/{code}/financials/yfinance?as_of={y - 1}-09-30",
        "dividend/yfinance": f"/api/company/{code}/dividend/yfinance?as_of={y}-09-01",
        "dividend/history/yfinance": f"/api/company/{code}/dividend/history/yfinance",
    }


def fetch(path: str) -> tuple:
    t = time.time()
    try:
        with urllib.request.urlopen(BASE + path, timeout=TIMEOUT) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    except Exception as e:  # noqa: BLE001 - timeouts are a result, not a crash
        status, body = "EXC", repr(e).encode()
    try:
        j = json.loads(body)
    except ValueError:
        j = None
    return status, (j if isinstance(j, dict) else {}), round(time.time() - t, 1), body[:400].decode("utf-8", "replace")


def classify(status, j: dict, secs: float) -> str:
    reason = str(j.get("reason") or j.get("detail") or "")
    if status == 200 and j.get("found") is True:
        return "OK"
    if status in (502, 504, "EXC") or "timeout" in reason:
        return "TIMEOUT"
    if secs < 0.5:
        return "GATE"
    return "NODATA"


def main() -> int:
    out_path, yf_only = sys.argv[1], "--yfinance" in sys.argv
    out = []
    for code, (name, market, day) in STOCKS.items():
        for ep, path in endpoints(code, day).items():
            if ("yfinance" in ep) != yf_only:
                continue
            status, j, secs, head = fetch(path)
            rec = {"code": code, "name": name, "market": market, "date": day, "ep": ep, "status": status,
                   "found": j.get("found"), "reason": j.get("reason") or j.get("detail"),
                   "class": classify(status, j, secs), "secs": secs, "head": head}
            out.append(rec)
            print(code, ep, rec["class"], status, str(rec["reason"] or "")[:90], secs, flush=True)
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
