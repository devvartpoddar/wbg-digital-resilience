"""The figures `check evaluate` stores for a measure (src/wbg_portfolio/evaluate/fit.py)."""
import pytest

from wbg_portfolio.evaluate import fit


def test_the_stored_precision_is_the_band_rules_not_a_raw_score_at_a_floor():
    units = {"a": {"committed": True, "label_id": "l1"}, "b": {"committed": False, "label_id": "l1"},
             "c": {"committed": True, "label_id": "l2"}}
    rows = [("a", 1, 1.0, set()), ("b", 1, 1.0, set()), ("c", 0, 1.0, set()), ("d", 0, 1.0, set())]
    p, r = fit.band_pr(rows, units, "l1")
    assert (p, r) == (pytest.approx(1.0), pytest.approx(0.5))     # only "a" is committed under l1; "d" is unknown
    assert fit.band_pr(rows, {}, "l1") == (None, 0.0)              # nothing committed: no precision, never a number
