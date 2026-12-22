"""Person and agent grades read from files (src/wbg_portfolio/evaluate/person_grades.py)."""
import json

import pytest

from wbg_portfolio.evaluate import person_grades


def test_a_task_answered_twice_is_an_error(tmp_path):
    path = tmp_path / "fills.jsonl"
    path.write_text(json.dumps({"task_id": "S1.01", "grade": "2"}) + "\n" + json.dumps({"task_id": "S1.01", "grade": "3"}) + "\n")
    with pytest.raises(SystemExit, match="answered twice"):
        person_grades.read_fills(str(path))


def test_a_fill_off_the_allowed_list_is_a_problem_not_skipped():
    tasks = [{"task_id": "S1.01", "kind": "measure", "allowed": ["0", "1", "2", "3", "unsure"]}]
    assert person_grades.check_fills(tasks, {"S1.01": {"grade": "9"}}) == ["S1.01: '9' is not one of ['0', '1', '2', '3', 'unsure']"]
    assert person_grades.check_fills(tasks, {}) == ["S1.01: not answered"]


def _grade_row(grade, at, sha="s1"):
    return {"kind": "measure", "label_set": "cra", "label_id": "cra", "item_sha": sha, "design": "eval", "grade": grade,
            "grader": "person", "source": "t", "question_sha": "q", "stratum": "", "weight": 1.0, "note": "",
            "graded_at": at}


def test_an_older_grade_never_replaces_a_newer_one_but_a_newer_one_does(pg):
    from wbg_portfolio.shared import db
    read = lambda: db.rows(pg, f"SELECT grade FROM {db.STORE}.grades WHERE item_sha = 's1'")
    person_grades.store_grades(pg, [_grade_row("3", "2026-02-01T00:00:00Z")])
    person_grades.store_grades(pg, [_grade_row("0", "2026-01-01T00:00:00Z")])      # a file read again, older than the fill
    assert read() == [("3",)]
    person_grades.store_grades(pg, [_grade_row("1", "2026-03-01T00:00:00Z")])
    assert read() == [("1",)]


def test_the_import_says_how_many_grades_the_fit_will_not_read(pg, tmp_path):
    import os
    lab = tmp_path / "labels"
    os.makedirs(lab)
    (lab / "package_assets.csv").write_text("package_sha256,asset_id,answer,graded_on\np1,towers,yes,2026-01-01\np2,towers,no,2026-01-01\n")
    said = []
    assert person_grades.import_file_grades(pg, str(tmp_path), log=said.append) == 2
    assert "2 of them are package-asset yes/no answers, which the fit does not read" in said[0]

