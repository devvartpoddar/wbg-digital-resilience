"""The side panel (web/side_panel.py) for a click's commitments and their sentences."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.reader import strength
from wbg_portfolio.web import side_panel

LEVELS = strength.strength_levels({"band.low": 0.5, "band.context": 0.8})


def _commitments():
    return pd.DataFrame({"commitment_id": ["c1", "c2"], "project_id": ["p1", "p2"], "project_name": ["One", "Two"],
                         "place": ["Aland", "Bland"], "measure_name": ["m", "m"], "type_name": ["(no type)"] * 2,
                         "asset_name": ["(no asset)"] * 2, "stage": ["Coming up", "Completed"],
                         "instrument": ["investment", "policy"]})


def _sentences():
    return pd.DataFrame({"commitment_id": ["c1", "c2"], "text": ["It will fund a backup.", "It will set a rule."],
                         "posterior_probability": [0.9, 0.6], "page_number": [3, None], "pdf_url": ["https://x/p#page=3", None],
                         "document_kind": ["pad", "pad"], "document_date": [pd.Timestamp("2024-01-02")] * 2})


def test_the_panel_names_its_base_and_how_many_of_each_it_holds():
    html = str(side_panel.body({"title": "A click", "where": {}}, _commitments(), _sentences(), LEVELS, 10))
    assert "2 of 10 (20%) projects read" in html and "2 commitments" in html and "2 sentences" in html
    assert "1 are investment and 1 policy" in html and "Measure" in html          # the written key to the tags


def test_a_click_whose_commitments_are_filtered_away_says_so():
    html = str(side_panel.body({"title": "A click", "where": {}}, _commitments().iloc[0:0], _sentences(), LEVELS, 10))
    assert "None of these commitments" in html
