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



def _packages():
    return pd.DataFrame({"project_id": ["P1", "P2", "P3"], "stage": ["Coming up", "Completed", "Coming up"]})


def test_packages_narrow_to_the_cohort_a_stage_and_a_project():
    pk = _packages()
    assert len(filters.package_rows(pk, None)) == 3
    assert filters.package_rows(pk, pd.Series(["P1", "P2"])).project_id.tolist() == ["P1", "P2"]
    assert filters.package_rows(pk, None, stage="Coming up").project_id.tolist() == ["P1", "P3"]
    assert filters.package_rows(pk, pd.Series(["P1", "P2"]), stage="Coming up", project="P1").project_id.tolist() == ["P1"]


def test_a_lens_picks_its_rows_and_the_projects_a_share_is_taken_of():
    df = pd.DataFrame({"place": ["Chad", "Chad", "Peru"], "project_id": ["P1", "P2", "P3"],
                       "measure_name": ["a", "b", "a"]})
    base = pd.DataFrame({"place": ["Chad", "Peru", "Chad"], "project_id": ["P1", "P3", "P4"]})
    assert filters.lens_rows(df, "country", "Chad").project_id.tolist() == ["P1", "P2"]
    assert filters.lens_rows(df, "country", "").empty and filters.lens_rows(df, "measure", None).empty
    # a country's share is of all its projects, with or without a commitment; a measure's of the projects that have it
    assert filters.lens_projects(base, None, "country", "Chad").project_id.tolist() == ["P1", "P4"]
    assert filters.lens_projects(base, filters.lens_rows(df, "measure", "a"), "measure", "a").project_id.tolist() == ["P1", "P3"]
