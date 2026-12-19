"""What the charts count and send (web/charts.py)."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.web import charts


def _frame():
    return pd.DataFrame({
        "commitment_id": list("abcd"), "project_id": ["p1", "p1", "p2", "p3"], "place": ["A", "A", "A", "B"],
        "measure_name": ["m1", "m2", "m1", "m1"], "instrument": ["investment", "policy", "investment", "policy"],
        "asset_name": ["x"] * 4, "type_name": ["t"] * 4, "stage": ["Coming up"] * 4, "region": ["R"] * 4,
        "project_name": ["P1", "P1", "P2", "P3"]})


def _view(unit="commitments", instrument=None):
    base = pd.DataFrame({"project_id": ["p1", "p2", "p3", "p4"], "place": ["A", "A", "B", "B"]})
    return charts.Count(unit=unit, instrument=instrument, base=base, cohort_noun="projects", lens="country")


def test_a_count_says_what_it_counts_and_whether_it_splits():
    v = _view("projects")
    assert v.by_projects and v.splitting and not _view(instrument="policy").splitting
    assert v.n(_frame()) == 3 and _view().n(_frame()) == 4
    assert v.word(1) == "project" and _view().word() == "commitments"


def test_counting_projects_a_bar_shows_its_base_unless_every_bar_shares_it():
    v = _view("projects")
    c = v.tally(_frame(), "measure_name")
    assert v.one_base(c) and v.cell_text(c.iloc[0], one_base=True).startswith("3 (")
    assert "of 4" in v.cell_text(c.iloc[0]) and _view().cell_text({"n": 4, "share": float("nan")}) == "4"


def test_a_click_sends_plain_json_and_a_title():
    p = charts.drill_payload("T", {"place": "A"}, measure_name="m1")
    assert p == {"title": "T", "where": {"place": "A", "measure_name": "m1"}}
    assert charts.native(pd.Series([3.0]).iloc[0]) == 3 and charts.go_payload("project", "p1") == {"go": "project", "value": "p1"}


def test_an_empty_frame_says_what_is_empty_and_why():
    html = str(charts.bar_chart(_view(), _frame().iloc[0:0], "measure_name"))
    assert "family" in html and "group" not in html


def test_a_bar_chart_has_one_row_per_value():
    html = str(charts.bar_chart(_view(), _frame(), "measure_name"))
    assert "m1" in html and "m2" in html
