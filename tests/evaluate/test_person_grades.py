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
