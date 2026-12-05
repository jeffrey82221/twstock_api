"""I040: EPS TTM is a sum of four 2-decimal floats and carried binary noise into pop
(raw_yearly_financials: 2882 2025-01-01 6.209999999999999, 2317 2026-01-01 13.709999999999999,
2330 2025-01-01 40.019999999999996). It must be rounded back to the source's 2 decimals;
integer-valued sums (net income, revenue) are left alone."""
from datetime import date

import app.service as svc

# 2882 single-quarter EPS (pop.mops_quarterly_financials), newest first -> TTM for as_of 2025-01-01
Q_2882 = {"2024-09-30": 2.12, "2024-06-30": 2.06, "2024-03-31": 2.60, "2023-12-31": -0.57}
AS_OF = date(2025, 1, 1)


def _qmap(eps_by_quarter, net_income=1234.5678):
    return {q: {"EPS": v, "IncomeAfterTaxes": net_income} for q, v in eps_by_quarter.items()}


def test_raw_newest_first_sum_has_float_noise():
    assert sum(Q_2882.values()) == 6.209999999999999        # what was frozen in pop before the fix


def test_finmind_ttm_eps_is_rounded_to_two_decimals():
    ttm, quarters = svc._ttm_value(_qmap(Q_2882), AS_OF, "EPS")
    assert repr(ttm) == "6.21"
    assert quarters == list(Q_2882)


def test_finmind_ttm_net_income_is_not_rounded():
    ttm, _ = svc._ttm_value(_qmap(Q_2882), AS_OF, "IncomeAfterTaxes")
    assert ttm == 1234.5678 * 4 or ttm == sum([1234.5678] * 4)
    assert ttm != round(ttm, 2)                             # still the plain sum


def test_finmind_ttm_incomplete_still_none():
    three = dict(list(Q_2882.items())[:3])
    assert svc._ttm_value(_qmap(three), AS_OF, "EPS")[0] is None


def test_yfinance_anchored_ttm_eps_is_rounded():
    ttm, quarters = svc._yf_anchored_ttm(_qmap(Q_2882), AS_OF, "EPS", "2024-09-30")
    assert repr(ttm) == "6.21"
    assert quarters == list(Q_2882)
    ni, _ = svc._yf_anchored_ttm(_qmap(Q_2882), AS_OF, "IncomeAfterTaxes", "2024-09-30")
    assert ni == sum([1234.5678] * 4)
