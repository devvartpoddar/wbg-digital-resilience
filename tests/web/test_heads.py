"""The heads of the Explore views (web/heads.py): what a person reads at the top of a country, project, asset or measure."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.web import heads


def _commitments():
    return pd.DataFrame({
        "commitment_id": ["c1", "c2", "c3"], "project_id": ["P1", "P1", "P2"], "commitment_key": ["a", "paragraph", "b"],
        "country_code": ["TD", "TD", None], "is_regional": [False, False, True], "label_set": ["cra", "dra", "cra"],
        "instrument": ["investment", "policy", "investment"], "stage": ["Coming up", "No package linked", "No package linked"]})


def _measure(**kw):
    row = {"precision": 0.8, "graded_scope": "measure", "graded_units": 40, "graded_sheet": "holdout"}
    return pd.DataFrame([{**row, **kw}])


def test_an_asset_head_says_how_many_projects_of_how_many_have_it():
    text = str(heads.facts("Backup power", "Digital asset", _commitments(), of_n=4, of_what="projects read here", splitting=True))
    assert "2 of 4 (50%) projects read here" in text and "3 commitments (of which 2 investment, 1 policy)" in text
    assert "1 country" in text and "2 measures" in text


def test_a_measure_head_does_not_count_its_own_measure_or_split_when_not_asked():
    text = str(heads.facts("Cloud", "Measure", _commitments(), of_n=4, of_what="projects", splitting=False))
    assert "measure" not in text.split("3 commitments")[1] and "of which" not in text


def test_a_project_head_names_its_place_or_its_region_and_leaves_out_what_is_missing():
    header = pd.DataFrame([{"project_id": "P1", "project_name": "Power", "country_name": "", "region": "Africa",
                            "status": "Active", "approval_fiscal_year": float("nan"), "commitment_usd_m": float("nan"),
                            "closing_date": pd.NaT, "documents_read": 2}])
    text = str(heads.project_head(header, _commitments(), 3, False))
    assert "P1 · Africa · Active · 2 documents read" in text and "approved" not in text and "closes" not in text
    assert "3 commitments under 2 measures · 3 linked packages" in text


def test_precision_says_whose_sample_it_is_and_when_it_is_provisional():
    assert heads.precision_note(_measure(precision=float("nan"))) is None and heads.precision_note(_measure().iloc[0:0]) is None
    own = heads.precision_note(_measure())
    assert own.startswith("Precision 80%") and "for this measure" in own and "40 graded sentences" in own
    assert "provisional" not in own and own.endswith("It does not measure commitments the method missed.")
    both = heads.precision_note(_measure(graded_scope="overall", graded_sheet="training"))
    assert "for all measures together (too few were graded for this measure alone)" in both and "provisional" in both


def test_a_button_opens_each_other_family_that_has_commitments_here_and_none_when_there_are_none():
    here = {"climate": (_commitments(), {"family": "climate"}), "cloud_data": (_commitments().iloc[0:0], {"family": "cloud_data"})}
    text = str(heads.also_here(here, "Chad"))
    assert "Chad also has commitments in" in text and text.count("<button") == 1 and "family_pick" in text
    assert heads.also_here({"cloud_data": here["cloud_data"]}, "Chad") is None


def test_the_tag_legend_names_the_four_kinds_of_tag():
    text = str(heads.tag_legend())
    assert all(word in text for word in ("Measure", "Instrument", "Type", "Digital asset"))


def test_a_country_head_does_not_count_countries():
    text = str(heads.facts("Chad", "Country or region", _commitments(), of_n=4, of_what="projects", splitting=False))
    assert "country" not in text.split("3 commitments")[1]
