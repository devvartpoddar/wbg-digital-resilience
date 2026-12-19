"""Weighted report maths (src/wbg_portfolio/evaluate/weighted_scores.py). Invented numbers."""
from wbg_portfolio.evaluate import weighted_scores


def test_the_suggested_floor_keeps_the_most_recall_at_the_target():
    probs = [0.95, 0.9, 0.8, 0.7, 0.6, 0.4, 0.3]
    ys = [1, 1, 1, 0, 1, 0, 0]
    t, prec, rec = weighted_scores.suggest_floor(probs, ys, 0.8)
    assert t == 0.6 and prec == 0.8 and rec == 1.0
    # Weighted: the false positive at 0.7 stands for four sentences, so 0.6
    # no longer reaches 0.8; 0.75 and 0.8 keep the same three, and the higher wins.
    t, prec, rec = weighted_scores.suggest_floor(probs, ys, 0.8, ws=[1, 1, 1, 4, 1, 1, 1])
    assert t == 0.8 and prec == 1.0 and rec == 0.75
    assert weighted_scores.suggest_floor([0.9, 0.8], [0, 0], 0.8)[1] == 0.0   # none reaches: the most precise