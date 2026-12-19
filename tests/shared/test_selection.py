"""Selecting projects (shared/selection.py): the cohort's included rows, the filters, the names, and the
fields the cohort leaves blank that the projects table fills. Invented cohort and tables throughout."""
import csv
import os
import pytest

from wbg_portfolio.shared import selection


COHORT = [
    {"project_id": "P000001", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000002", "country_code": "BB", "region": "South Asia",
     "approval_fy": "2022", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000003", "country_code": "", "region": "", "approval_fy": "",
     "practice": "", "included": "true", "exclusion_reason": "", "cohort_version": "x"},
    {"project_id": "P000004", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "false",
     "exclusion_reason": "no_documents_disclosed", "cohort_version": "x"},
]


def _write(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def cohort(tmp_path):
    path = str(tmp_path / "cohort.csv")
    _write(path, COHORT)
    return path



def test_no_filter_selects_every_included_project(cohort):
    assert selection.select(path=cohort).ids == ["P000001", "P000002", "P000003"]


@pytest.mark.parametrize("kw,ids", [
    ({"project": "P000002"}, ["P000002"]),
    ({"project": "P000001,P000002"}, ["P000001", "P000002"]),
    ({"country": "aa"}, ["P000001"]),
    ({"region": "western"}, ["P000001"]),
    ({"fy": "2022"}, ["P000002"]),
    ({"region": "western", "fy": "2022"}, []),
])
def test_filters_combine(cohort, kw, ids):
    assert selection.select(path=cohort, **kw).ids == ids


def test_a_project_outside_the_cohort_is_refused(cohort):
    with pytest.raises(SystemExit):
        selection.select(project="P000004", path=cohort)


def test_a_selection_is_named_for_its_filters(cohort):
    assert selection.select(region="Western and Central", fy="2024", path=cohort).name == \
        "region-western-and-central-fy2024"
    assert selection.select(path=cohort).name == "all"
    # The filter's name is part of the folder name, and blank filters are refused.
    assert selection.select(project="p000001", path=cohort).name == "project-p000001"
    assert selection.select(fy="FY24", path=cohort).name == "fy2024"
    with pytest.raises(SystemExit):
        selection.select(region=" ", path=cohort)


@pytest.fixture
def store(tmp_path):
    """A data folder holding only the projects table the filters read."""
    data = str(tmp_path / "data")
    _write(os.path.join(data, "projects", "projects.csv"), [
        {"project_id": "P000001", "project_name": "Radio masts", "status": "Active",
         "closing_date": "2028-06-30", "practice": "Digital Development",
         "practice_code": "DDT", "managing_unit": "Digital Dev - West (IDD02)",
         "unit_code": "IDD02", "region": "", "country_code": "", "approval_fy": ""},
        {"project_id": "P000003", "project_name": "Roads", "status": "Active",
         "closing_date": "", "practice": "Transport", "practice_code": "TRA",
         "managing_unit": "", "unit_code": "", "region": "South Asia",
         "country_code": "CC", "approval_fy": "2023"}])
    return data


@pytest.mark.parametrize("kw,ids", [
    ({"practice": "digital"}, ["P000001"]),
    ({"practice": "TRA"}, ["P000003"]),
    ({"unit": "idd02"}, ["P000001"]),
    # The cohort records no region for P000003; the projects interface does.
    ({"region": "south asia"}, ["P000002", "P000003"]),
    ({"fy": "2023"}, ["P000003"]),
])
def test_practice_unit_and_blank_cohort_fields_come_from_the_projects_table(
        store, cohort, kw, ids):
    assert selection.select(path=cohort, data=store, **kw).ids == ids


def test_the_cohort_wins_where_it_records_a_value(store, cohort):
    # P000001's cohort region is Western and Central Africa; projects.csv is blank.
    assert selection.select(path=cohort, data=store, region="western").ids == ["P000001"]


def test_practice_filter_needs_the_projects_table(cohort, tmp_path):
    with pytest.raises(SystemExit):
        selection.select(path=cohort, data=str(tmp_path / "empty"), practice="digital")
