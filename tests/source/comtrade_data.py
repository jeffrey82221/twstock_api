"""A made-up UN Comtrade: every number here is invented."""
from __future__ import annotations

import httpx

from app import comtrade_source as src

KEY = "made-up-key-123456"
AREAS = [(0, "World", "W00"), (490, "Other Asia, nes", "S19"), (842, "USA", "USA"), (484, "Mexico", "MEX"),
         (704, "Viet Nam", "VNM"), (124, "Canada", "CAN"), (4, "Afghanistan", "AFG")]
NAMES = {code: name for code, name, _ in AREAS}


class FakeUpstream:
    """`releases[(freq, period, reporter)] = (edition, first, last, checksum)`; `values[(freq, period, reporter, flow,
    partner, code)] = usd`. `answers` are returned first, one per request, whatever is asked."""

    def __init__(self):
        self.releases, self.values, self.answers, self.requests, self.extra = {}, {}, [], [], {}

    def release(self, freq, period, reporter, last, first=None, edition="H6", checksum=1):
        self.releases[freq, period, reporter] = (edition, first or last, last, checksum)

    def get(self, url, params=None, headers=None, timeout=None):
        request = httpx.Request("GET", url, params=params, headers=headers)
        if url == src.AREAS_URL:
            return httpx.Response(200, request=request, json={"results": [
                {"PartnerCode": c, "PartnerDesc": n, "PartnerCodeIsoAlpha3": i} for c, n, i in AREAS]})
        self.requests.append((url, params, headers))
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer[0], request=request, text=answer[1])
        freq = url.split("/")[-2]
        if "/getDa/" in url:
            data = [{"period": int(p), "reporterCode": r, "reporterDesc": NAMES.get(r, f"Country {r}"), "classificationCode": e,
                     "firstReleased": first, "lastReleased": last, "datasetChecksum": c}
                    for (f, p, r), (e, first, last, c) in self.releases.items() if f == freq]
        else:
            wanted = {k: set(str(params[k]).split(",")) if k in params else None
                      for k in ("period", "reporterCode", "partnerCode", "cmdCode", "flowCode")}
            data = []
            for (f, period, reporter, flow, partner, code), value in self.values.items():
                key = dict(period=period, reporterCode=str(reporter), partnerCode=str(partner), cmdCode=code, flowCode=flow)
                if f == freq and (f, period, reporter) in self.releases and all(w is None or key[k] in w for k, w in wanted.items()):
                    data.append({"period": period, "reporterCode": reporter, "flowCode": flow, "partnerCode": partner,
                                 "cmdCode": code, "partner2Code": 0, "customsCode": "C00", "motCode": 0,
                                 "classificationCode": self.releases[f, period, reporter][0], "primaryValue": value,
                                 "cifvalue": value if flow == "M" else None, "fobvalue": None if flow == "M" else value,
                                 "isReported": len(code) == 6, "isAggregate": len(code) != 6, **self.extra})
        return httpx.Response(200, request=request, json={"count": len(data), "data": data, "error": ""})


def small_world() -> FakeUpstream:
    """US and Mexico report months, Canada reports only one of two, Taiwan reports a year."""
    up = FakeUpstream()
    for period, last in (("202401", "2024-03-10T08:00:00"), ("202402", "2024-04-11T08:00:00.123")):
        up.release("M", period, 842, last)
        up.release("M", period, 484, last)
    up.release("M", "202401", 124, "2024-03-20T00:00:00", edition="H0")
    up.release("M", "202401", 97, "2024-03-20T00:00:00")                    # the EU, a group
    for month, base in (("202401", 100.0), ("202402", 200.0)):
        for code in ("TOTAL", "8542"):
            up.values["M", month, 842, "M", 0, code] = base * 10
            up.values["M", month, 842, "M", 490, code] = base
            up.values["M", month, 842, "M", 4, code] = 7.0
            up.values["M", month, 484, "M", 0, code] = base * 3
        up.values["M", month, 484, "X", 842, "847150"] = base * 2
        up.values["M", month, 484, "RX", 842, "847150"] = base
    up.values["M", "202401", 124, "M", 0, "TOTAL"] = 50.0
    up.release("A", "2023", 490, "2024-10-16T01:00:00")
    up.values["A", "2023", 490, "X", 842, "8542"] = 5000.5
    up.values["A", "2023", 490, "X", 0, "8542"] = 9000.0
    return up
