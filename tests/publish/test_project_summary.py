"""The summary says where a project's packages stand by the rule the published views hold
(wbg.package_status_on, wbg.package_stage, wbg.is_still_ahead), not by the plan's own word: a package
pending since 2019 is Overdue, Coming up but not still ahead. The summary over an invented cohort and
store says where each project stands, and a shared document belongs to each of its projects."""
import csv
import os
import pytest

from wbg_portfolio.publish import project_summary
from wbg_portfolio.shared import files, selection

import demo_seed


@pytest.fixture
def rule(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=2).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


def _pk(pid, status, planned, latest="true"):
    return {"package_id": pid, "status": status, "planned_date": planned, "revised_date": "",
            "in_latest_plan": latest}


def test_a_package_pending_since_2019_is_overdue_not_still_ahead(rule):
    packages = [_pk("old", "Pending", "2019-03-01"), _pk("soon", "Pending", "2027-01-01"),
                _pk("bid", "Pending", "2019-03-01"), _pk("gone", "Pending", "2027-01-01", "false"),
                _pk("done", "Signed", "2020-01-01"), _pk("nodate", "Pending", "")]
    notices = [{"package_id": "bid", "notice_id": "N1", "publication_date": "2026-11-01",
                "deadline_date": "2027-02-01"}]
    got = project_summary.package_stages(packages, notices, [], "2026-12-19", rule)
    assert got["old"][:3] == ("Overdue", "Coming up", False)
    assert got["soon"] == ("Planned", "Coming up", True, "2027-01-01")
    assert got["bid"] == ("Tendered", "Coming up", True, "2027-02-01")
    assert got["gone"][:3] == ("Not in latest plan", "Package dropped", False)
    assert got["done"][:3] == ("Contract signed", "Under way", False)
    assert got["nodate"][:3] == ("Planned", "Coming up", False)          # no date: not still ahead


def test_without_the_published_rule_the_summary_stops(pg):
    with pytest.raises(SystemExit, match="views must be published"):
        project_summary.package_stages([_pk("a", "Pending", "2019-01-01")], [], [], "2026-12-19", pg)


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



@pytest.fixture
def store(tmp_path, cohort):
    data = str(tmp_path / "data")
    _write(os.path.join(data, "raw", "documents.csv"), [
        {"doc_id": "D1", "project_ids": "P000001", "doc_kind": "pad",
         "disclosure_date": "2023-01-01"},
        {"doc_id": "D2", "project_ids": "P000001|P000002", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01"}])
    files.write_csv(os.path.join(data, "appraisal", "document_parts.csv"),
                    ["doc_id", "part", "char_start", "char_end", "project_ids", "assigned_by"], [])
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



def test_a_missing_document_parts_table_stops_with_what_to_run(store):
    os.remove(os.path.join(store, "appraisal", "document_parts.csv"))
    with pytest.raises(SystemExit, match="document parts table is missing.*prepare"):
        project_summary.cleaned_tables({"P000001"}, data=store)


def test_summary_says_where_each_project_stands(store, cohort, pg):
    import demo_seed                                  # the published views hold the package rule
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=2).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    sel = selection.select(project="P000001", path=cohort)
    row = project_summary.summary(sel, data=store, today="2026-10-10", conn=pg)[0]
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
    assert [d["doc_id"] for d in project_summary.cleaned_tables(sel, data=store)["documents"]] == ["D2"]
