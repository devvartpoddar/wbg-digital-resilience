"""The one reader of the cohort's scope rule (src/wbg_portfolio/shared/cohort.py)."""
from wbg_portfolio.shared import cohort


def _file(tmp_path):
    path = tmp_path / "cohort.csv"
    path.write_text("project_id,included,exclusion_reason\n"
                    "P1,true,\n P2 ,TRUE ,\nP3,false,no_project_record\nP4, True,\n", encoding="utf-8")
    return str(path)


def test_only_included_rows_are_in_scope_whatever_the_case_or_spaces(tmp_path):
    path = _file(tmp_path)
    assert cohort.included_projects(path) == {"P1", "P2", "P4"}
    assert [r["project_id"] for r in cohort.included_rows(path)] == ["P1", "P2", "P4"]


def test_the_path_defaults_to_the_cohort_file_of_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("WBG_COHORT", _file(tmp_path))
    assert cohort.included_projects() == {"P1", "P2", "P4"}
