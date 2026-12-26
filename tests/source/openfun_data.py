"""Synthetic OpenFun search answers. No real announcement is kept in the repo (README「歐噴」)."""
from datetime import date, datetime

DAY = date(2024, 5, 6)


def hit(stock_id="1111", clock="17:30:05", seq=1, day=DAY, market="上市", text="第一行\r\n第二行", subject="測試主旨", **source):
    compact = clock.replace(":", "").lstrip("0") or "0"
    link = (f"https://example.invalid/mops/web/ajax_t05sr01_1?firstin=true&stp=1&step=1&SEQ_NO={seq}&SPOKE_TIME={compact}"
            f"&SPOKE_DATE={day:%Y%m%d}&COMPANY_ID={stock_id}")
    body = {"company_id": stock_id, "company_name": f"測試{stock_id}", "market": market, "subject": subject,
            "hyperlink": link, "spoke_at": f"{day}T{clock}+08:00", "has_detail": text is not None}
    if text is not None:
        body["detail"] = {"說明": text, "事實發生日": f"{day.year - 1911}/{day:%m/%d}", "符合條款": "第51款"}
    return {"_source": {**body, **source}, "sort": [int(datetime.fromisoformat(body["spoke_at"]).timestamp() * 1000), link]}


def answer(hits, bins=None, material=None):
    """As Elasticsearch answers: `hits.total` counts what `post_filter` leaves, `bins` every type."""
    material = len(hits) if material is None else material
    bins = bins if bins is not None else {"17:30": len(hits)}
    return {"timed_out": False, "_shards": {"failed": 0},
            "hits": {"total": {"value": material}, "hits": hits},
            "aggregations": {"material": {"doc_count": material},
                             "bins": {"buckets": [{"key_as_string": k, "doc_count": n} for k, n in bins.items()]}}}
