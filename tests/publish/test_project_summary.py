"""The summary says where a project's packages stand by the rule the published views hold
(wbg.package_status_on, wbg.package_stage, wbg.is_still_ahead), not by the plan's own word: a package
pending since 2019 is Overdue, Coming up but not still ahead. The summary over an invented cohort and
store says where each project stands, and a shared document belongs to each of its projects."""
import os
import pytest

from wbg_portfolio.publish import project_summary
from wbg_portfolio.shared import files, selection

from fixtures import publish_demo


@pytest.fixture
def rule(pg):
    return publish_demo(pg, 5, 2)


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


@pytest.fixture
def store(store):
    """The shared invented store, and the empty table of which paragraphs belong to which project."""
    files.write_csv(os.path.join(store, "appraisal", "document_parts.csv"),
                    ["doc_id", "part", "char_start", "char_end", "project_ids", "assigned_by"], [])
    return store


def test_a_missing_document_parts_table_stops_with_what_to_run(store):
    os.remove(os.path.join(store, "appraisal", "document_parts.csv"))
    with pytest.raises(SystemExit, match="document parts table is missing.*prepare"):
        project_summary.cleaned_tables({"P000001"}, data=store)


def test_summary_says_where_each_project_stands(store, cohort, pg):
    publish_demo(pg, 5, 2)                             # the published views hold the package rule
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


def test_the_summary_counts_the_packages_and_contracts_that_have_no_amount():
    assert project_summary._blank([{"a": "5"}, {"a": ""}, {"a": "n/a"}, {"a": "0"}], "a") == 2
