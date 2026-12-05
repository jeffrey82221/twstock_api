"""I019: the financial-holding code list is written twice — app/pit.py (endpoint PIT rule) and the
quarterly seed (sampling date = filing deadline). If they drift, the seed samples a 金控 at 11-14
while the endpoint says Q3 is not due yet, and the frozen row repeats Q2."""
import re
from pathlib import Path

from app import pit

import pytest

POC = Path(__file__).resolve().parents[2] / "db" / "poc"
# I045: the yfinance quarterly seed samples at the filing deadline too.
SEEDS = ["mops_quarterly_financials_quarter_list.sql", "financial_quarter_yfinance_list.sql"]


@pytest.mark.parametrize("seed", SEEDS)
def test_holding_codes_in_seed_match_pit(seed):
    text = (POC / seed).read_text(encoding="utf-8")
    block = re.search(r"stk_code IN \(([^)]*)\)\s*THEN 60", text, re.S)
    assert block, f"holding-company CASE not found in {seed}"
    codes = set(re.findall(r"'(\d{4})'", block.group(1)))
    assert codes == set(pit.FINANCIAL_HOLDING_CODES)


def test_holding_deadlines_match_pit():
    from datetime import date
    assert pit.quarterly_available_date(2026, 1, holding=True) == date(2026, 5, 30)
    assert pit.quarterly_available_date(2026, 3, holding=True) == date(2026, 11, 29)
    assert pit.quarterly_available_date(2026, 3, financial=True) == date(2026, 11, 14)
    assert pit.quarterly_available_date(2026, 2, financial=False, holding=True) == date(2026, 8, 31)
