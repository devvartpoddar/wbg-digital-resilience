"""Selecting projects (shared/selection.py), bringing the store up to date (pipeline.py, prepare/state.py) and the summary (publish/brief.py).
Invented cohort and tables throughout."""
import csv
import os
import pytest

from wbg_portfolio import pipeline
from wbg_portfolio.prepare import state
from wbg_portfolio.publish import brief
from wbg_portfolio.shared import selection
from wbg_portfolio.shared.paths import where


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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
def store(tmp_path, cohort):
    data = str(tmp_path / "data")
    _write(os.path.join(data, "raw", "documents.csv"), [
        {"doc_id": "D1", "project_ids": "P000001", "doc_kind": "pad",
         "disclosure_date": "2023-01-01"},
        {"doc_id": "D2", "project_ids": "P000001|P000002", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01"}])
    _write(os.path.join(data, "appraisal", "components.csv"), [
        {"project_ids": "P000001", "doc_id": "D1", "doc_kind": "pad",
         "disclosure_date": "2023-01-01", "source": "datasheet", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "10.00", "action": "",
         "page": "5"},
        {"project_ids": "P000001", "doc_id": "D2", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01", "source": "restructuring", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "12.00", "action": "",
         "page": "3"}])
    pk = {"package_id": "", "project_id": "P000001", "borrower_ref": "", "status": "",
          "planned_date": "", "estimated_amount": "", "plan_disclosure_date": "2026-01-01",
          "description_clean": "x", "category": "goods", "method": "RFB"}
    _write(os.path.join(data, "procurement", "packages.csv"), [
        dict(pk, package_id="a", status="Pending Implementation", planned_date="2030-01-01",
             estimated_amount="100.00"),
        dict(pk, package_id="b", status="Pending", planned_date="2020-01-01",
             estimated_amount="50.00"),
        dict(pk, package_id="c", status="Signed", planned_date="2021-01-01")])
    os.makedirs(os.path.join(data, "raw", "projects"))
    with open(os.path.join(data, "raw", "projects", "P000001.json"), "w") as fh:
        fh.write("{}\n")
    _write(os.path.join(data, "projects", "projects.csv"), [
        {"project_id": "P000001", "project_name": "Radio masts", "status": "Active",
         "closing_date": "2028-06-30", "practice": "Digital Development",
         "practice_code": "DDT", "managing_unit": "Digital Dev - West (IDD02)",
         "unit_code": "IDD02", "region": "", "country_code": "", "approval_fy": ""},
        {"project_id": "P000003", "project_name": "Roads", "status": "Active",
         "closing_date": "", "practice": "Transport", "practice_code": "TRA",
         "managing_unit": "", "unit_code": "", "region": "South Asia",
         "country_code": "CC", "approval_fy": "2023"}])
    _write(os.path.join(data, "procurement", "packages_raw.csv"), [
        {"package_version_id": "R1:00000", "project_id": "P000001"}])
    _write(os.path.join(data, "procurement", "notices.csv"), [
        {"notice_id": "N1", "project_id": "P000001", "publication_date": "2026-01-01",
         "deadline_date": "2030-02-01", "notice_type": "x", "borrower_ref": "",
         "description_clean": "x", "category": "goods", "method": "RFB",
         "package_id": "a", "package_link": "reference"}])
    _write(os.path.join(data, "procurement", "awards.csv"), [
        {"contract_id": "C1", "project_id": "P000001", "signed_date": "2025-06-01",
         "total_amount": "75.50"}])
    return data


def test_summary_says_where_each_project_stands(store, cohort, pg):
    import demo_seed                                  # the published views hold the package rule
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=2).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    sel = selection.select(project="P000001", path=cohort)
    row = brief.summary(sel, data=store, today="2026-10-10", conn=pg)[0]
    assert row["documents"] == 2 and row["latest_document_date"] == "2025-01-01"
    # The most recent document's list, with its cost.
    assert row["components"] == "1. Rural radio masts (US$12.00m)"
    # a: a notice is linked (Tendered, its deadline ahead); b: pending, due 2020 (Overdue); c: signed.
    assert row["packages"] == 3 and row["coming_up_packages"] == 2
    assert row["coming_up_estimated_usd"] == "150.00"
    assert row["overdue_packages"] == 1 and row["still_ahead_packages"] == 1
    assert row["next_date"] == "2030-02-01"
    assert row["open_notices"] == 1
    assert row["contracts_value_usd"] == "75.50"


def test_a_shared_document_belongs_to_each_of_its_projects(store, cohort):
    sel = selection.select(project="P000002", path=cohort)
    assert [d["doc_id"] for d in brief.tables(sel, data=store)["documents"]] == ["D2"]


def test_prepare_fetches_only_what_is_new_and_skips_what_did_not_change(
        store, cohort, monkeypatch):
    calls = []
    outputs = {script: outs for _, script, _, _, outs in state.STAGES}

    def run(script, *a, data, tail=0):
        calls.append((script, a))
        for spec in outputs.get(script, []):          # a stage writes its outputs
            path = where(data, *spec)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if not os.path.exists(path):
                open(path, "w").close()
    monkeypatch.setattr(pipeline, "run_file", run)
    sel = selection.select(project="P000001", path=cohort)
    pipeline.bring_up_to_date(sel, data=store)
    # The store already holds P000001's documents and packages: only the
    # project record is fetched again (once a day: status and closing dates move).
    assert [s for s, _ in calls if s.startswith("fetch")] == ["fetch/projects.py"]
    assert {s for s, _ in calls} >= {"prepare/paragraphs.py", "prepare/components.py"}
    calls.clear()
    pipeline.bring_up_to_date(sel, data=store)
    assert calls == [], "nothing changed, nothing reruns"
    calls.clear()
    os.remove(where(store, "appraisal", "components.csv"))
    pipeline.bring_up_to_date(sel, data=store)
    assert "prepare/components.py" in [s for s, _ in calls], "a missing output is rebuilt"
    calls.clear()
    pipeline.bring_up_to_date(selection.select(project="P000002", path=cohort), data=store)
    assert ("fetch/procurement.py", ("--projects", "P000002")) in calls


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


def test_a_project_whose_fetch_failed_is_tried_again(store, cohort, monkeypatch, capsys):
    """Tried again on the next day's run (or at once with --update), not at every restart the
    same day: a restart does not go back to the interface for it and rewrite the fetched tables."""
    import json
    calls = []

    def fake_run(script, *a, data, tail=0):
        calls.append(script)
        if script == "fetch/procurement.py":
            path = os.path.join(data, "reports", "fetch_status", "procurement.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump({"ok": [], "failed": ["P000002"]}, fh)
    monkeypatch.setattr(pipeline, "run_file", fake_run)
    sel = selection.select(project="P000002", path=cohort)
    pipeline.bring_up_to_date(sel, data=store)
    assert "P000002" in capsys.readouterr().out          # named as not fully fetched
    calls.clear()
    pipeline.bring_up_to_date(sel, data=store)
    assert "fetch/procurement.py" not in calls, "not again the same day"
    assert "tried again tomorrow" in capsys.readouterr().out
    pipeline.bring_up_to_date(sel, data=store, update=True)
    assert "fetch/procurement.py" in calls, "--update tries it now"
    # the next day
    record = state.load(store)
    record["failed"]["procurement"]["P000002"] = "2000-01-01"
    state.save(store, record)
    calls.clear()
    pipeline.bring_up_to_date(sel, data=store)
    assert "fetch/procurement.py" in calls
    assert "fetch/documents.py" not in calls, "the appraisal fetch succeeded and is not repeated"


def test_run_walks_the_stages_in_order():
    assert pipeline.stages_between() == ["fetch", "prepare", "embed", "search", "classify", "measure",
                                    "link", "publish"]
    assert pipeline.stages_between("link", "publish") == ["link", "publish"]
    assert pipeline.stages_between("search", "measure") == ["search", "classify", "measure"]
    assert pipeline.stages_between(only="link") == ["link"]
    assert pipeline.stages_between(stop="defects")[-1] == "defects"
    with pytest.raises(SystemExit):
        pipeline.stages_between("measure", "search")
