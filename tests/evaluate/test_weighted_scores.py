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


def test_weighted_precision_and_recall_weigh_each_row_by_its_design_weight():
    # at floor 0.5 the rows 0.9 (weight 2, yes) and 0.7 (weight 1, no) are kept; the yes weigh 2 + 1
    assert weighted_scores.weighted_pr([0.9, 0.7, 0.4], [1, 0, 1], [2, 1, 1], 0.5) == (2 / 3, 2 / 3, 3)
    assert weighted_scores.weighted_pr([0.1], [1], [1], 0.5) == (None, 0.0, 0)      # nothing kept: no precision
    assert weighted_scores.weighted_pr([0.9], [0], [1], 0.5) == (0.0, None, 1)      # no yes: no recall


def test_the_weighted_auc_counts_a_tie_as_half_a_pair_and_needs_both_classes():
    ps, ys = [0.9, 0.8, 0.8, 0.1], [1, 1, 0, 0]
    assert weighted_scores.wauc(ps, ys, [1, 1, 1, 1]) == 3.5 / 4
    # the 0.8 no weighs 3: the pairs weigh 3 + 1 (0.9), 1.5 + 1 (0.8), over 2 yes x 4 no
    assert weighted_scores.wauc(ps, ys, [1, 1, 3, 1]) == 6.5 / 8
    assert weighted_scores.wauc([0.9, 0.8], [1, 1], [1, 1]) is None


def test_kishs_effective_sample_size_is_the_sum_squared_over_the_squares():
    assert weighted_scores.effective_n([1, 1, 2]) == 16 / 6
    assert weighted_scores.effective_n([3, 3, 3, 3]) == 4
    assert weighted_scores.effective_n([]) == 0.0

