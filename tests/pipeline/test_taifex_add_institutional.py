"""tools/taifex_add_institutional.py: what a stored row becomes. Made-up numbers. The database part was run once on a
throwaway Postgres with pg_ivm (PR description); CI has no pg_ivm."""
import pytest

from app import taifex_source as tx
from tools import taifex_add_institutional as tool

STORED = {"data_date": "2020-01-02", "futures": {"close": 5.0}, "options": {"put_open_interest": 7, "pcr_oi": 0.7},
          "institutional": None, "institutional_status": "outside_window", "institutional_window_start": "2023-12-20",
          "missing": []}
FUT = [{"identity_en": "foreign", "net_open_interest": -3}]
OPT = [{"identity_en": "foreign", "call_put": "PUT", "net_open_interest": 4}]


def test_only_the_institutional_part_changes():
    new = tool.merge(STORED, FUT, OPT)
    assert tool.kept_part(new) == tool.kept_part(STORED) and new["options"]["put_open_interest"] == 7
    assert new["institutional_status"] == "ok" and new["institutional_window_start"] == "2018-06-05"
    assert new["institutional"]["options_by_identity"]["PUT"]["foreign"]["net_open_interest"] == 4
    assert new["sources"] == {"futures": tx.DOWNLOAD, "options_quotes": tx.DOWNLOAD, "pcr": tx.DOWNLOAD,
                              "institutional_futures": tx.FINMIND, "institutional_options": tx.FINMIND}
    assert STORED["institutional"] is None


def test_a_row_that_names_its_sources_keeps_them():
    row = {**STORED, "sources": {"futures": tx.FINMIND, "options_quotes": tx.FINMIND, "pcr": None}}
    assert tool.merge(row, FUT, OPT)["sources"]["pcr"] is None


@pytest.mark.parametrize("fut, opt", [(None, OPT), (FUT, None), ([], OPT)])
def test_a_day_without_both_tables_is_refused_before_anything_is_deleted(fut, opt):
    with pytest.raises(ValueError, match="no 三大法人"):
        tool.merge(STORED, fut, opt)
