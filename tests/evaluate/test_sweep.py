"""The sweep and its operating points (src/wbg_portfolio/evaluate/sweep.py). Everything here is invented."""
from wbg_portfolio.evaluate import report, sweep, tune


def test_the_sweep_is_the_one_published_rule_and_nothing_else():
    grid = sweep.grid()
    assert len(grid) == 3 * 9 * 4 * 4 and all(set(r) == {"low", "context", "second_grade", "digital"} for r in grid)
    assert {r["low"] for r in grid} == {0.5, 0.6, 0.7} and {r["second_grade"] for r in grid} == {0, 1, 2, 3}
    assert {r["context"] for r in grid} == {0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9}
    assert {r["digital"] for r in grid} == {0.3, 0.4, 0.5, 0.6}
    assert report.describe({"low": 0.5, "context": 0.6, "second_grade": 2, "digital": 0.5}) == \
        "low 0.5, mean(first, context) 0.6, grade 2, digital 0.5"
    assert "band.keep" not in tune.SETTING_KEYS


def test_the_operating_points():
    base = {"lenient_precision": 0.90, "lenient_recall_asked": 0.45}
    pts = [({"t": 0.9}, base), ({"t": 0.85}, {"lenient_precision": 0.91, "lenient_recall_asked": 0.50}),
           ({"t": 0.8}, {"lenient_precision": 0.88, "lenient_recall_asked": 0.60}),
           ({"t": 0.7}, {"lenient_precision": 0.80, "lenient_recall_asked": 0.70})]
    pf, bal = sweep.operating_points(pts, base, near={"t": 0.9})
    assert pf[0] == {"t": 0.85} and bal[0] == {"t": 0.8}


def test_a_rule_that_keeps_nothing_does_not_break_the_frontier():
    nan = float("nan")
    pts = [({"t": 1}, {"lenient_precision": nan, "lenient_recall_asked": 0.0}),
           ({"t": 2}, {"lenient_precision": 0.9, "lenient_recall_asked": 0.3}),
           ({"t": 3}, {"lenient_precision": 0.8, "lenient_recall_asked": 0.5})]
    assert [r["t"] for r, _ in sweep.frontier(pts)] == [2, 3]
