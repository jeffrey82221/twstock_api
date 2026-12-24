"""I040: EPS TTM is a sum of four 2-decimal floats and carried binary noise into pop
(raw_yearly_financials: 2882 2025-01-01 6.209999999999999, 2317 2026-01-01 13.709999999999999,
2330 2025-01-01 40.019999999999996). It must be rounded back to the source's 2 decimals;
integer-valued sums (net income, revenue) are left alone."""
import operator
from datetime import date
from functools import reduce

import app.service as svc

# four made-up single-quarter EPS, newest first -> TTM for as_of 2025-01-01
Q_EPS = {"2024-09-30": 1.12, "2024-06-30": 1.33, "2024-03-31": 1.60, "2023-12-31": -0.42}
AS_OF = date(2025, 1, 1)


def _qmap(eps_by_quarter, net_income=1234.5678):
    return {q: {"EPS": v, "IncomeAfterTaxes": net_income} for q, v in eps_by_quarter.items()}


def test_raw_newest_first_sum_has_float_noise():
    # reduce, not sum(): Python 3.12+ sums floats with compensation, which hides the noise
    assert reduce(operator.add, Q_EPS.values()) == 3.630000000000001


def test_finmind_ttm_eps_is_rounded_to_two_decimals():
    ttm, quarters = svc._ttm_value(_qmap(Q_EPS), AS_OF, "EPS")
    assert repr(ttm) == "3.63"
    assert quarters == list(Q_EPS)


def test_finmind_ttm_net_income_is_not_rounded():
    ttm, _ = svc._ttm_value(_qmap(Q_EPS), AS_OF, "IncomeAfterTaxes")
    assert ttm == 1234.5678 * 4 or ttm == sum([1234.5678] * 4)
    assert ttm != round(ttm, 2)                             # still the plain sum


def test_finmind_ttm_incomplete_still_none():
    three = dict(list(Q_EPS.items())[:3])
    assert svc._ttm_value(_qmap(three), AS_OF, "EPS")[0] is None


def test_yfinance_anchored_ttm_eps_is_rounded():
    ttm, quarters = svc._yf_anchored_ttm(_qmap(Q_EPS), AS_OF, "EPS", "2024-09-30")
    assert repr(ttm) == "3.63"
    assert quarters == list(Q_EPS)
    ni, _ = svc._yf_anchored_ttm(_qmap(Q_EPS), AS_OF, "IncomeAfterTaxes", "2024-09-30")
    assert ni == sum([1234.5678] * 4)
