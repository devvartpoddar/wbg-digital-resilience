"""The visitor's filters as plain functions (web/filters.py)."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.web import filters


def test_families_come_in_the_named_order_then_the_rest():
    ft = pd.DataFrame({"family": ["zeta", "cloud_data", "climate", "cloud_data", None]})
    assert filters.family_order(ft) == ["climate", "cloud_data", "zeta"]


def test_a_cohort_has_words_and_a_noun():
    ct = pd.DataFrame({"value": ["digital", "sector:energy"], "label": ["Digital-led projects", "Energy sector projects"]})
    assert filters.cohort_label("", ct) == "All projects" and filters.cohort_label("digital", ct) == "Digital-led projects"
    assert filters.cohort_label("sectoral", ct) == "Sectoral projects" and filters.cohort_label("odd", ct) == "odd"
    assert filters.cohort_noun("", ct) == "projects" and filters.cohort_noun("digital", ct) == "digital-led projects"


def test_the_instrument_filter_keeps_that_instrument_only():
    df = pd.DataFrame({"instrument": ["investment", "policy", None]})
    assert len(filters.by_instrument(df, None)) == 3
    assert filters.by_instrument(df, "policy")["instrument"].tolist() == ["policy"]
