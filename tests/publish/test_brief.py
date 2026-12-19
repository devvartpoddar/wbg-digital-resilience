"""The summary says where a project's packages stand by the rule the published views hold
(wbg.package_status_on, wbg.package_stage, wbg.is_still_ahead), not by the plan's own word: a package
pending since 2019 is Overdue, Coming up but not still ahead. The brief never reads an error as an
empty store."""
import psycopg
import pytest

from wbg_portfolio.publish import brief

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
    got = brief.package_stages(packages, notices, [], "2026-12-19", rule)
    assert got["old"][:3] == ("Overdue", "Coming up", False)
    assert got["soon"] == ("Planned", "Coming up", True, "2027-01-01")
    assert got["bid"] == ("Tendered", "Coming up", True, "2027-02-01")
    assert got["gone"][:3] == ("Not in latest plan", "Package dropped", False)
    assert got["done"][:3] == ("Contract signed", "Under way", False)
    assert got["nodate"][:3] == ("Planned", "Coming up", False)          # no date: not still ahead


def test_without_the_published_rule_the_summary_stops(pg):
    with pytest.raises(SystemExit, match="views must be published"):
        brief.package_stages([_pk("a", "Pending", "2019-01-01")], [], [], "2026-12-19", pg)


def test_a_broken_query_is_raised_and_a_missing_table_is_not_made_yet(pg):
    assert brief._n(pg, "SELECT count(*) FROM no_such_table_here") is None
    with pytest.raises(psycopg.errors.SyntaxError):
        brief._n(pg, "SELECT count(* FROM pg_class")
