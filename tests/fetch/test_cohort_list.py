"""The candidate list a person chooses the cohort from (src/wbg_portfolio/fetch/cohort_list.py).
It writes the file that scopes every paid question, so its rows are checked on invented records."""
import csv
import os

import pytest

from wbg_portfolio.fetch import cohort_list


def _rec(pid, fy="2024", approved="2024-03-01", amt="12,500,000", **kw):
    return {"id": pid, "project_name": f"Invented {pid}", "approvalfy": fy, "boardapprovaldate": approved,
            "status": "Active", "regionname": "Invented Region", "countrycode": "XX",
            "lendinginstr": "Investment Project Financing", "totalcommamt": amt,
            "project_gp_info": "", **kw}


def _serve(monkeypatch, by_fy):
    calls = []

    def fetch_pages(url, params, items, **kw):
        calls.append(params)
        recs = by_fy.get(params["approvalfy"], [])
        return recs, len(recs)
    monkeypatch.setattr(cohort_list, "fetch_pages", fetch_pages)
    return calls


def test_only_board_approved_operations_are_listed_once(monkeypatch):
    _serve(monkeypatch, {"2023": [_rec("P1", "2023"), _rec("P2", "2023", approved="")],
                         "2024": [_rec("P1", "2023"), _rec("P3")]})
    recs, totals = cohort_list.listing(2023, 2024, ("Investment Project Financing",), delay=0, log=lambda s: None)
    assert sorted(r["id"] for r in recs) == ["P1", "P3"]
    assert totals[(2023, "Investment Project Financing")] == (2, 2)


def test_every_instrument_is_asked_for_each_year(monkeypatch):
    calls = _serve(monkeypatch, {})
    cohort_list.listing(2023, 2024, ("A", "B"), delay=0, log=lambda s: None)
    assert [(c["approvalfy"], c["lendinginstr"]) for c in calls] == [
        ("2023", "A"), ("2023", "B"), ("2024", "A"), ("2024", "B")]
    calls.clear()
    cohort_list.listing(2023, 2023, (), delay=0, log=lambda s: None)
    assert "lendinginstr" not in calls[0]


def test_a_short_listing_stops_the_run_with_a_plain_message(monkeypatch):
    def short(*a, **k):
        raise RuntimeError("FY2024 all: 3 of 9 records returned; a truncated list is not written")
    monkeypatch.setattr(cohort_list, "fetch_pages", short)
    with pytest.raises(SystemExit, match="3 of 9"):
        cohort_list.listing(2024, 2024, (), delay=0, log=lambda s: None)


def test_rows_are_included_and_ready_to_copy_into_the_cohort():
    rows = cohort_list.rows_for([_rec("P2", "2024"), _rec("P1", "2023", amt="")], "2026-01-01")
    assert [r["project_id"] for r in rows] == ["P1", "P2"]
    assert rows[1]["commitment_usd_millions"] == "12.5" and rows[0]["commitment_usd_millions"] == ""
    assert all(r["included"] == "true" and r["exclusion_reason"] == "" and r["cohort_version"] == "2026-01-01"
               for r in rows)
    assert all(set(r) == set(cohort_list.COLS) for r in rows)


def test_main_writes_the_candidates_file_and_never_the_cohort(tmp_path, monkeypatch):
    _serve(monkeypatch, {"2024": [_rec("P1")]})
    cohort = tmp_path / "cohort.csv"
    cohort.write_text(",".join(cohort_list.COLS[:10]) + "\n", encoding="utf-8")
    monkeypatch.setenv("WBG_COHORT", str(cohort))
    data = tmp_path / "data"
    monkeypatch.setattr("sys.argv", ["x", "--from-fy", "2024", "--to-fy", "2024", "--data", str(data)])
    assert cohort_list.main() == 0
    out = data / "reports" / "cohort_candidates_fy2024-2024.csv"
    with open(out, newline="", encoding="utf-8") as fh:
        got = list(csv.DictReader(fh))
    assert [r["project_id"] for r in got] == ["P1"] and list(got[0]) == cohort_list.COLS
    assert sorted(os.listdir(data)) == ["reports"]


def test_count_writes_nothing(tmp_path, monkeypatch):
    _serve(monkeypatch, {"2024": [_rec("P1")]})
    monkeypatch.setattr("sys.argv", ["x", "--from-fy", "2024", "--to-fy", "2024", "--count",
                                     "--data", str(tmp_path)])
    assert cohort_list.main() == 0
    assert os.listdir(tmp_path) == []


def test_columns_start_with_the_cohort_files_real_header():
    from wbg_portfolio.shared.paths import REPO
    real = os.path.join(REPO, "inputs", "config", "cohort.csv")
    cohort_list.check_header(real)
    with open(real, newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert cohort_list.COLS[:len(header)] == header


def test_a_cohort_file_with_other_columns_stops_the_run(tmp_path):
    bad = tmp_path / "cohort.csv"
    bad.write_text("project_id,included,cohort_version\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="change COLS"):
        cohort_list.check_header(str(bad))
