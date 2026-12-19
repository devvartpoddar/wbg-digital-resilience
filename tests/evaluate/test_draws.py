"""The draw of tasks and the shared small rules (src/wbg_portfolio/evaluate/draws.py)."""
from wbg_portfolio.evaluate import draws
from wbg_portfolio.shared import control_panel


def test_the_hash_chance_of_an_item_is_fixed_by_seed_and_item():
    assert draws.uniform(3, "a") == draws.uniform(3, "a") != draws.uniform(4, "a")
    assert 0 <= draws.uniform(3, "a") < 1


def test_a_grade_counts_as_right_from_the_lowest_grade_the_panel_adds_up(monkeypatch):
    assert draws.counts_as_right(2) and draws.counts_as_right("3") and not draws.counts_as_right(1)
    real = control_panel.require
    monkeypatch.setattr(control_panel, "require", lambda k: "1|2|3" if k == "read.grades" else real(k))
    assert draws.counts_as_right(1)
