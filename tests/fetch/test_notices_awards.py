"""Notices and awards made into rows (src/wbg_portfolio/fetch/notices_awards.py)."""
import json

import pytest

from wbg_portfolio.fetch import notices_awards as na


def test_a_stored_response_keeps_no_personal_field():
    rec = {"id": "OP1", "contact_name": "x", "contact_email": "y", "teammemfullname": "z",
           "bid_description": "Servers"}
    assert na._without_personal(rec) == {"id": "OP1", "bid_description": "Servers"}


def test_a_supplier_amount_that_cannot_be_read_leaves_the_sum_blank():
    ok = na._award_row({"suppinfo": [{"supplier_contr_amount": "10"},
                                     {"supplier_contr_amount": "5.5"}]}, "P1")
    assert ok["supplier_amount"] == "15.50"
    bad = na._award_row({"suppinfo": [{"supplier_contr_amount": "10"},
                                      {"supplier_contr_amount": "n/a"}]}, "P1")
    assert bad["supplier_amount"] == ""


def test_an_empty_re_read_keeps_the_stored_records_and_says_so(tmp_path):
    path = tmp_path / "P1.json"
    path.write_text(json.dumps([{"id": "N1"}]), encoding="utf-8")
    with pytest.raises(RuntimeError, match="1 stored are kept"):
        na._stored_records(str(path), True, 0, lambda: ([], 0))
    assert json.loads(path.read_text(encoding="utf-8")) == [{"id": "N1"}]


def test_a_good_re_read_replaces_the_stored_records(tmp_path):
    path = tmp_path / "P1.json"
    path.write_text(json.dumps([{"id": "N1"}]), encoding="utf-8")
    assert na._stored_records(str(path), True, 0, lambda: ([{"id": "N2", "contact_name": "x"}], 1)) \
        == [{"id": "N2"}]
    assert na._stored_records(str(path), False, 0, lambda: 1 / 0) == [{"id": "N2"}]


def test_a_first_read_of_no_records_is_stored(tmp_path):
    path = tmp_path / "P1.json"
    assert na._stored_records(str(path), True, 0, lambda: ([], 0)) == []
    assert json.loads(path.read_text(encoding="utf-8")) == []
