"""全市場比對 MOPS 財務分析頁（t51sb02，公司自填、未經查核）的比率與「用會計師查核過的財報彙總重算」的值（I046）。

財報彙總：t163sb04 綜合損益表（Q4 累計＝全年）、t163sb05 資產負債表（本年與上年 Q4，算平均權益）。
重算公式照證券發行人財務報告編製準則的財務分析公式（合併口徑）；EPS 直接比損益表的基本每股盈餘。

用法（repo 根目錄）：
    .venv/bin/python verify_questions/fa_ratio_scan.py fetch <dir> [民國年]   # 8 次 MOPS：eps_source_scan 的 4 頁＋t163sb05 本年／上年 × sii／otc
    .venv/bin/python verify_questions/fa_ratio_scan.py scan  <dir> [民國年]   # 只讀 <dir> 的 HTML

fetch 算進 §8.3 的 MOPS 預算（8 次，每次間隔 8 秒；502 時等 20 秒重試，最多 3 次）。scan 不打網路。
2026-12-07 第一次執行（114 年＝2025）的結果寫在 issues/I046。
"""
from __future__ import annotations

import asyncio
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eps_source_scan as ess  # noqa: E402

MARKETS = ess.MARKETS


async def fetch(out: str, year: int) -> None:
    import httpx

    from app.mops_tls import MOPS_SSL_CONTEXT

    os.makedirs(out, exist_ok=True)
    jobs = []
    for market in MARKETS:
        jobs.append((f"t163sb04_{market}_{year}Q4.html", "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04",
                     {"step": "1", "firstin": "1", "off": "1", "TYPEK": market, "year": str(year), "season": "4"}))
        jobs.append((f"t51sb02_{market}_{year}.html", "https://mopsov.twse.com.tw/mops/web/t51sb02",
                     {"encodeURIComponent": "1", "run": "Y", "step": "1", "TYPEK": market, "year": str(year),
                      "firstin": "1", "off": "1", "ifrs": "Y"}))
        for y in (year, year - 1):
            jobs.append((f"t163sb05_{market}_{y}Q4.html", "https://mopsov.twse.com.tw/mops/web/ajax_t163sb05",
                         {"step": "1", "firstin": "1", "off": "1", "TYPEK": market, "year": str(y), "season": "4"}))
    async with httpx.AsyncClient(timeout=90, follow_redirects=True, verify=MOPS_SSL_CONTEXT,
                                 headers={"User-Agent": ess.UA}) as c:
        for name, url, form in jobs:
            for attempt in range(3):
                await asyncio.sleep(8 if attempt == 0 else 20)
                r = await c.post(url, data=form, headers={"Referer": url.replace("ajax_", "")})
                r.encoding = "utf-8"
                print(f"{name}: HTTP {r.status_code}, {len(r.text):,} chars, 查詢過於頻繁={'查詢過於頻繁' in r.text}")
                if r.status_code == 200 and "查詢過於頻繁" not in r.text:
                    with open(os.path.join(out, name), "w") as fh:
                        fh.write(r.text)
                    break


def _find(h, preds):
    for p in preds:
        i = next((i for i, x in enumerate(h) if p(x)), None)
        if i is not None:
            return i
    return None


def _load(d: str, pattern: str, cols: dict) -> dict:
    """依表頭文字找欄（各業別樣板欄位不同）。general＝一般業樣板（有營業收入或流動資產）。單位仟元。"""
    from bs4 import BeautifulSoup

    out = {}
    for m in MARKETS:
        soup = BeautifulSoup(open(os.path.join(d, pattern.format(m=m))).read(), "html.parser")
        for t in soup.find_all("table", class_="hasBorder"):
            rows = t.find_all("tr")
            h = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
            ix = {k: _find(h, p) for k, p in cols.items()}
            general = "營業收入" in h or "流動資產" in h
            for r in rows[1:]:
                c = [x.get_text(" ", strip=True) for x in r.find_all("td")]
                if c and c[0].isdigit():
                    out[c[0]] = dict(general=general, **{
                        k: (ess._num(c[v]) if v is not None and v < len(c) else None) for k, v in ix.items()})
    return out


BS_COLS = dict(
    ta=(lambda x: x in ("資產總計", "資產總額"),), tl=(lambda x: x in ("負債總計", "負債總額"),),
    ca=(lambda x: x == "流動資產",), cl=(lambda x: x == "流動負債",), cap=(lambda x: x == "股本",),
    eq=(lambda x: x in ("權益總計", "權益總額"),), peq=(lambda x: x.startswith("歸屬於母公司業主"),),
)
IS_COLS = dict(
    ni=(lambda x: x.startswith("本期") and ("淨利" in x or "純益" in x) and "綜合" not in x,),
    par=(lambda x: x.startswith("淨利") and "母公司業主" in x,),
    pre=(lambda x: "稅前" in x,), rev=(lambda x: x in ("營業收入", "收益", "收入", "淨收益"),),
    eps=(lambda x: "基本每股盈餘" in x,),
)


def _pct(a, b):
    return None if a is None or not b else 100 * a / b


def scan(d: str, year: int) -> None:
    bs = _load(d, "t163sb05_{m}_%dQ4.html" % year, BS_COLS)
    bs0 = _load(d, "t163sb05_{m}_%dQ4.html" % (year - 1), BS_COLS)
    inc = _load(d, "t163sb04_{m}_%dQ4.html" % year, IS_COLS)
    fa = ess.load_analysis(d, year)

    def avg(k, col):
        a, b = bs[k].get(col), (bs0.get(k) or {}).get(col)
        return None if a is None or b is None else (a + b) / 2

    # 欄位: (合併口徑重算, 母公司口徑重算（沒有就 None）, 只比一般業, 公式)
    checks = {
        "debt_ratio": (lambda k: _pct(bs[k]["tl"], bs[k]["ta"]), None, False, "負債總額 ÷ 資產總額"),
        "current_ratio": (lambda k: _pct(bs[k]["ca"], bs[k]["cl"]), None, True, "流動資產 ÷ 流動負債"),
        "roe": (lambda k: _pct(inc[k]["ni"], avg(k, "eq")), lambda k: _pct(inc[k]["par"], avg(k, "peq")), False,
                "本期淨利 ÷ 平均權益總額"),
        "pretax_profit_to_capital_ratio": (lambda k: _pct(inc[k]["pre"], bs[k]["cap"]), None, False, "稅前淨利 ÷ 股本"),
        "net_profit_margin": (lambda k: _pct(inc[k]["ni"], inc[k]["rev"]), lambda k: _pct(inc[k]["par"], inc[k]["rev"]),
                              True, "本期淨利 ÷ 營業收入"),
        "eps": (lambda k: inc[k]["eps"], None, False, "損益表基本每股盈餘"),
    }

    def near(x, y):
        return x is not None and y is not None and abs(x - y) <= max(0.02, 0.01 * abs(y))

    def classify(a, b, alt):
        if near(a, alt):
            return "母公司口徑"
        if b and any(near(a, b * s) for s in (100, 0.01, 10, 0.1)):
            return "單位錯"
        if near(a, -b):
            return "正負號相反"
        return "其他"

    print(f"財務分析 {len(fa)} 家、損益表 {len(inc)}、資產負債表 {len(bs)}（上年 {len(bs0)}）\n")
    print("| 欄位 | 重算公式（合併口徑） | 比得到 | 一致 | 差 ≤ 1% | 差 > 1% | 比例 | 其中：母公司口徑 | 單位錯 | 正負號相反 | 其他 |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    per_co = collections.defaultdict(list)
    worst = {}
    for f, (fn, alt_fn, gen_only, desc) in checks.items():
        n = ok = small = 0
        cls = collections.Counter()
        ex = []
        for k in sorted(set(fa) & set(bs) & set(inc)):
            if gen_only and not (bs[k]["general"] and inc[k]["general"]):
                continue
            a = fa[k].get(f)
            try:
                b = fn(k)
            except (KeyError, TypeError, ZeroDivisionError):
                b = None
            if a is None or b is None:
                continue
            n += 1
            tol = 0.005 if f == "eps" else 0.02
            dlt = abs(a - b)
            if dlt <= tol:
                ok += 1
            elif dlt <= max(tol, 0.01 * abs(b)):
                small += 1
            else:
                try:
                    alt = alt_fn(k) if alt_fn else None
                except (KeyError, TypeError, ZeroDivisionError):
                    alt = None
                c = classify(a, b, alt)
                cls[c] += 1
                per_co[k].append(f)
                ex.append((dlt / max(abs(b), 1e-9), k, fa[k].get("company_name", ""), a, round(b, 2), c))
        worst[f] = sorted(ex, reverse=True)[:6]
        big = sum(cls.values())
        print(f"| {f} | {desc} | {n} | {ok} | {small} | {big} | {100 * big / max(n, 1):.1f}% | "
              f"{cls['母公司口徑']} | {cls['單位錯']} | {cls['正負號相反']} | {cls['其他']} |")
    by_n = collections.Counter(len(v) for v in per_co.values())
    print(f"\n至少一個比率差 > 1% 的公司：{len(per_co)}／{len(fa)}；依差的欄數：{dict(sorted(by_n.items()))}")
    print("\n| 欄位 | 代號 | 名稱 | 財務分析 | 財報重算 | 判定 |\n| --- | --- | --- | ---: | ---: | --- |")
    for f, ex in worst.items():
        for _, k, name, a, b, c in ex:
            print(f"| {f} | {k} | {name} | {a} | {b} | {c} |")


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] not in ("fetch", "scan"):
        sys.exit(__doc__)
    year = int(sys.argv[3]) if len(sys.argv) > 3 else 114
    if sys.argv[1] == "fetch":
        asyncio.run(fetch(sys.argv[2], year))
    else:
        scan(sys.argv[2], year)


if __name__ == "__main__":
    main()
