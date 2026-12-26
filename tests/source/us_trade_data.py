"""Made-up Census answers. The layout is upstream's, every number is invented."""
from app import us_trade_source as src

NAMES = {"8542": "ELECTRONIC INTEGRATED CIRCUITS", "8471": "COMPUTERS", "0101": "HORSES"}


def amounts(months, taiwan=100, everyone=1000):
    """{(month number, country, hs4): value}. Every month gets different values; Taiwan has no 0101."""
    out = {}
    for m in months:
        for n, hs4 in enumerate(sorted(NAMES)):
            out[m, src.ALL_COUNTRIES, hs4] = everyone * (n + 1) + m
            if hs4 != "0101":
                out[m, src.TAIWAN, hs4] = taiwan * (n + 1) + m
    return out


def answer(flow, year, values, params):
    """The table for one request: HS4 rows, or totals without COMM_LVL. Filters are repeated as extra columns."""
    code, fields = src.FLOWS[flow]
    wanted = params["CTY_CODE"] if isinstance(params["CTY_CODE"], list) else [params["CTY_CODE"]]
    values = {k: v for k, v in values.items() if k[1] in wanted}
    if not values:
        return None
    if "COMM_LVL" in params:
        rows = [[hs4, NAMES[hs4], *[str(v)] * len(fields), f"{m:02d}", "HS4", str(year), c] for (m, c, hs4), v in values.items()]
        return [[code, f"{code}_SDESC", *fields, "MONTH", "COMM_LVL", "YEAR", "CTY_CODE"], *rows]
    sums = {}
    for (m, c, _), v in values.items():
        sums[m, c] = sums.get((m, c), 0) + v
    shown = params["get"].split(",")[:-1]
    return [[*shown, "MONTH", "YEAR", "CTY_CODE", "CTY_CODE"],
            *[[*[str(v)] * len(shown), f"{m:02d}", str(year), c, c] for (m, c), v in sums.items()]]


class FakeCensus:
    """Stands in for `_send`. `data[flow, year]` is an `amounts` dict; `fail` is an exception or a (status, headers)."""

    def __init__(self, data):
        self.data, self.fail, self.sent = data, None, []

    async def __call__(self, url, params):
        import httpx

        self.sent.append((url, params))
        request = httpx.Request("GET", url, params=params)
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return httpx.Response(self.fail[0], headers=self.fail[1], text="x", request=request)
        flow, year = url.split("/")[-2], int(params["YEAR"])
        body = answer(flow, year, self.data.get((flow, year), {}), params)
        return httpx.Response(204, request=request) if body is None else httpx.Response(200, json=body, request=request)


def full_history(last_year=2012, last_month=3):
    return {(flow, y): amounts(range(1, (last_month if y == last_year else 12) + 1))
            for flow in src.FLOWS for y in range(src.FIRST_YEAR, last_year + 1)}
