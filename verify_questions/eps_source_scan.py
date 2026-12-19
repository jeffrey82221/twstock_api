"""全市場比對 MOPS 財務分析頁（t51sb02）與綜合損益表彙總（t163sb04，Q4 累計＝全年）的 EPS 與純益率（I041 方案 C）。

用法（repo 根目錄）：
    .venv/bin/python verify_questions/eps_source_scan.py fetch <dir> [民國年]   # 4 次 MOPS（sii／otc × 兩頁），存原始 HTML
    .venv/bin/python verify_questions/eps_source_scan.py scan  <dir> [民國年]   # 只讀 <dir> 的 HTML，印統計與不一致明細

fetch 算進 §8.3 的 MOPS 預算（4 次，每次間隔 5 秒）。scan 不打網路。
兩頁都是「一個市場一年一頁」，全市場一次比完，不需要先補爬 pop。
2026-12-06 第一次執行（114 年＝2025）的結果寫在 issues/I041 的「方案 C 全市場掃描」段。
"""
from __future__ import annotations

import asyncio
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MARKETS = ("sii", "otc")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"


async def fetch(out: str, year: int) -> None:
    import httpx

    from app.mops_tls import MOPS_SSL_CONTEXT

    os.makedirs(out, exist_ok=True)
    async with httpx.AsyncClient(timeout=60, follow_redirects=True, verify=MOPS_SSL_CONTEXT,
                                 headers={"User-Agent": UA}) as c:
        for market in MARKETS:
            for name, url, form, ref in (
                (f"t163sb04_{market}_{year}Q4.html", "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04",
                 {"step": "1", "firstin": "1", "off": "1", "TYPEK": market, "year": str(year), "season": "4"},
                 "https://mopsov.twse.com.tw/mops/web/t163sb04"),
                (f"t51sb02_{market}_{year}.html", "https://mopsov.twse.com.tw/mops/web/t51sb02",
                 {"encodeURIComponent": "1", "run": "Y", "step": "1", "TYPEK": market, "year": str(year),
                  "firstin": "1", "off": "1", "ifrs": "Y"},
                 "https://mopsov.twse.com.tw/mops/web/t51sb02"),
            ):
                r = await c.post(url, data=form, headers={"Referer": ref})
                r.encoding = "utf-8"
                with open(os.path.join(out, name), "w") as fh:
                    fh.write(r.text)
                print(f"{name}: HTTP {r.status_code}, {len(r.text):,} chars, 查詢過於頻繁={'查詢過於頻繁' in r.text}")
                await asyncio.sleep(5)


def _num(x: str):
    x = x.replace(",", "").strip()
    try:
        return float(x)
    except ValueError:
        return None


def _find(h, pred):
    return next((i for i, x in enumerate(h) if pred(x)), None)


def load_income(d: str, year: int) -> dict:
    """t163sb04：依表頭文字找欄（各業別樣板欄位順序不同）。單位仟元。"""
    from bs4 import BeautifulSoup

    out = {}
    for m in MARKETS:
        soup = BeautifulSoup(open(os.path.join(d, f"t163sb04_{m}_{year}Q4.html")).read(), "html.parser")
        for t in soup.find_all("table", class_="hasBorder"):
            rows = t.find_all("tr")
            h = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
            ix = dict(
                tot=_find(h, lambda x: x.startswith("本期") and "淨利" in x),
                par=_find(h, lambda x: x.startswith("淨利") and "母公司業主" in x),
                nci=_find(h, lambda x: x.startswith("淨利") and "非控制權益" in x),
                eps=_find(h, lambda x: "基本每股盈餘" in x),
                rev=_find(h, lambda x: x in ("營業收入", "收益", "收入", "淨收益")),
            )
            general = "營業收入" in h and "其他收益及費損淨額" in h
            for r in rows[1:]:
                c = [x.get_text(" ", strip=True) for x in r.find_all("td")]
                if not c or not c[0].isdigit():
                    continue
                out[c[0]] = dict(market=m, name=c[1], general=general,
                                 **{k: (_num(c[v]) if v is not None and v < len(c) else None) for k, v in ix.items()})
    return out


def load_analysis(d: str, year: int) -> dict:
    from app.mops_financial_analysis import parse_t51sb02_html  # 用 adapter 的解析，和 pop 看到的一樣

    out = {}
    for m in MARKETS:
        out.update(parse_t51sb02_html(open(os.path.join(d, f"t51sb02_{m}_{year}.html")).read()))
    return out


def scan(d: str, year: int) -> None:
    inc, fa = load_income(d, year), load_analysis(d, year)
    rows = []
    for k in sorted(set(inc) & set(fa)):
        i, f = inc[k], fa[k]
        if i["eps"] is None or f.get("eps") is None:
            continue
        tot, par, nci = i["tot"], i["par"], i["nci"]
        rows.append(dict(
            code=k, name=i["name"], market=i["market"], general=i["general"],
            eps_is=i["eps"], eps_fa=f["eps"], diff=round(f["eps"] - i["eps"], 2), par=par, tot=tot,
            nci_ratio=(abs(nci) / abs(tot)) if (nci is not None and tot) else None,
            eps_if_consolidated=round(i["eps"] * tot / par, 2) if (tot and par) else None,
            nm_fa=f.get("net_profit_margin"),
            nm_tot=100 * tot / i["rev"] if (tot is not None and i["rev"]) else None,
            nm_par=100 * par / i["rev"] if (par is not None and i["rev"]) else None,
        ))
    print(f"損益表 {len(inc)} 家、財務分析 {len(fa)} 家；兩邊都有且 EPS 有值 {len(rows)} 家"
          f"（只在損益表 {len(set(inc) - set(fa))}、只在財務分析 {len(set(fa) - set(inc))}）")
    mis = [r for r in rows if abs(r["diff"]) > 0.005]
    big = [r for r in mis if abs(r["diff"]) > max(0.05, 0.02 * abs(r["eps_is"]))]
    print(f"EPS 不一致（差 > 0.005）{len(mis)}／{len(rows)} = {100 * len(mis) / len(rows):.1f}%；"
          f"其中差 ±0.01（捨入）{sum(1 for r in mis if abs(r['diff']) <= 0.011)}、差 > max(0.05 元, 2%) {len(big)}")
    sign = lambda r, col: (r[col] or 0) * (r["par"] if r["par"] is not None else (r["tot"] or 0)) < 0  # noqa: E731
    print(f"EPS 與母公司淨利異號：損益表 {sum(sign(r, 'eps_is') for r in rows)} 家、"
          f"財務分析 {sum(sign(r, 'eps_fa') for r in rows)} 家")
    cons = [r for r in mis if r["eps_if_consolidated"] is not None and (r["nci_ratio"] or 0) >= 0.01
            and abs(r["eps_fa"] - r["eps_if_consolidated"]) <= max(0.015, 0.01 * abs(r["eps_fa"]))]
    print(f"不一致中，非控制權益 ≥ 1% 且符合「EPS 用合併淨利」：{len(cons)}（{', '.join(r['code'] for r in cons)}）")

    def bucket(x):
        if x is None:
            return "沒有非控制權益（欄位空白）"
        return "<1%" if x < .01 else "1–5%" if x < .05 else "5–20%" if x < .2 else "≥20%"
    g = collections.defaultdict(lambda: [0, 0, 0])
    for r in rows:
        b = bucket(r["nci_ratio"])
        g[b][0] += 1
        g[b][1] += abs(r["diff"]) > 0.005
        g[b][2] += r in big
    print("\n| 非控制權益淨利 ÷ 合併淨利 | 家數 | EPS 不一致 | 比例 | 差 > max(0.05 元, 2%) |\n| --- | ---: | ---: | ---: | ---: |")
    for b in ("沒有非控制權益（欄位空白）", "<1%", "1–5%", "5–20%", "≥20%"):
        if b in g:
            n, m_, b_ = g[b]
            print(f"| {b} | {n} | {m_} | {100 * m_ / n:.1f}% | {b_} |")
    gen = [r for r in rows if r["general"] and None not in (r["nm_fa"], r["nm_tot"], r["nm_par"])]
    close = lambda a, b: abs(a - b) <= 0.02  # noqa: E731
    print(f"\n純益率（一般業 {len(gen)} 家，誤差 0.02 個百分點）：= 合併淨利 ÷ 營收 "
          f"{sum(close(r['nm_fa'], r['nm_tot']) for r in gen)}；只 = 母公司淨利 ÷ 營收 "
          f"{sum(close(r['nm_fa'], r['nm_par']) and not close(r['nm_fa'], r['nm_tot']) for r in gen)}；兩者都不是 "
          f"{sum(not close(r['nm_fa'], r['nm_tot']) and not close(r['nm_fa'], r['nm_par']) for r in gen)}")
    print("\n| 代號 | 名稱 | 市場 | 損益表 EPS | 財務分析 EPS | 差 | 非控制權益占比 | 合併淨利推算 EPS | 純益率 財務分析／合併／母公司 |")
    print("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for r in sorted(mis, key=lambda r: -abs(r["diff"])):
        nr = f"{100 * r['nci_ratio']:.1f}%" if r["nci_ratio"] is not None else "—"
        nm = "／".join("—" if v is None else f"{v:.2f}" for v in (r["nm_fa"], r["nm_tot"], r["nm_par"]))
        print(f"| {r['code']} | {r['name']} | {r['market']} | {r['eps_is']} | {r['eps_fa']} | {r['diff']:+.2f} | {nr} | "
              f"{r['eps_if_consolidated']} | {nm} |")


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
