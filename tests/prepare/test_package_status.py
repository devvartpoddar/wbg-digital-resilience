"""The best-evidenced status of a package, from the plan and from the awards
(src/wbg_portfolio/prepare/package_status.py). Invented packages."""
from collections import Counter

from wbg_portfolio.prepare import package_status
from wbg_portfolio.prepare import packages as P


def _pkg(status, disclosed, ref="R-1"):
    return {"package_id": f"P1:{ref}", "project_id": "P1", "borrower_ref_norm": ref,
            "status": status, "plan_disclosure_date": disclosed}


def test_status_from_a_later_signed_award_beats_an_older_plan():
    rows = [_pkg("Pending Implementation", "2023-01-01")]
    package_status.resolve_status(rows, [{"package_id": "P1:R-1", "signed_date": "2024-05-01"}], Counter())
    assert (rows[0]["status"], rows[0]["status_source"], rows[0]["status_as_of"]) == \
        ("Signed", "award", "2024-05-01")


def test_an_award_does_not_turn_completed_back_into_signed():
    rows = [_pkg("Completed", "2023-01-01")]
    package_status.resolve_status(rows, [{"package_id": "P1:R-1", "signed_date": "2024-05-01"}], Counter())
    assert (rows[0]["status"], rows[0]["status_source"]) == ("Completed", "plan")


def test_an_older_plan_status_is_never_carried_to_the_newest_version():
    # v1 printed a status; v2, the newest, printed none.
    base = {"project_id": "P1", "borrower_ref_norm": "R-1", "borrower_ref": "R-1",
            "description": "x", "description_match": "x", "estimated_amount": "",
            "plan_version": ""}
    rows = [dict(base, plan_version="v1", status="Under Implementation",
                 plan_disclosure_date="2022-03-01"),
            dict(base, plan_version="v2", status="unknown",
                 plan_disclosure_date="2024-01-01")]
    kept, _ = P.dedupe_packages(rows, Counter())
    package_status.resolve_status(kept, [], Counter())
    assert (kept[0]["status"], kept[0]["status_source"]) == ("unknown", "none")


def test_no_evidence_stays_unknown_and_says_so():
    rows = [_pkg("unknown", "2024-01-01")]
    package_status.resolve_status(rows, [], Counter())
    assert (rows[0]["status"], rows[0]["status_source"]) == ("unknown", "none")
