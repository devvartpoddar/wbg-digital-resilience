"""The probability layer's fit (src/wbg_portfolio/evaluate/layer_fit.py): the model's score combined with
how similar a sentence is to the sentences a person graded for the label.
Invented vectors and grades; no document text."""
import numpy

from wbg_portfolio.evaluate import layer_fit


S = {"sharpness": 20.0, "centroid": True, "ridge": 1.0, "min_graded": 20, "min_each": 5,
     "near_copy": 1.01, "folds": 5}


def _graded(n=40, seed=0):
    """Graded yes sentences near (1, 0, 0), no sentences near (0, 1, 0); the
    model's score is uninformative (0.5 for all)."""
    rng = numpy.random.default_rng(seed)
    vecs, graded = {}, []
    for i in range(n):
        y = i % 2
        base = numpy.array([1.0, 0.0, 0.0]) if y else numpy.array([0.0, 1.0, 0.0])
        vecs[f"u{i}"] = base + 0.1 * rng.normal(size=3)
        graded.append((f"u{i}", y))
    return graded, {u: 0.5 for u, _ in graded}, vecs


def test_too_few_graded_sentences_give_no_layer():
    graded, scores, vecs = _graded(n=10)
    assert layer_fit.fit(graded, scores, vecs, "q1", "cra", S) is None


def test_design_weights_move_the_fit_towards_the_heavier_rows():
    graded, scores, vecs = _graded()
    s1 = dict(S, fit_weight_power=1.0)       # fit weights follow the design weights
    light = layer_fit.fit([(u, y, 1.0) for u, y in graded], scores, vecs, "q", "cra", s1)
    heavy = layer_fit.fit([(u, y, 5.0 if y == 0 else 1.0) for u, y in graded], scores, vecs,
                          "q", "cra", s1)
    # More weight on the noes lowers the intercept: a lower base rate.
    assert heavy["coef"][0] < light["coef"][0]


def test_out_of_fold_scores_each_project_with_a_layer_fitted_without_it():
    graded, scores, vecs = _graded(n=60)
    graded = [(u, y, 1.0, f"P{i % 7}") for i, (u, y) in enumerate(graded)]
    oof = layer_fit.out_of_fold(graded, scores, vecs, S)
    assert set(oof) == {u for u, *_ in graded}
    yes = [oof[u] for u, y, *_ in graded if y]
    no = [oof[u] for u, y, *_ in graded if not y]
    assert min(yes) > max(no)
    folds = layer_fit.folds_of(layer_fit._rows(graded, scores, vecs, None), 5)
    by_project = {}
    for u, _, _, p in graded:
        by_project.setdefault(p, set()).add(folds[u])
    assert all(len(f) == 1 for f in by_project.values())   # a project sits in one fold


def test_pooled_labels_share_slopes_and_keep_their_own_intercepts():
    a, sa, va = _graded(seed=1)
    b, sb, vb = _graded(seed=2)
    b = [(f"b{u}", y) for u, y in b] + [(f"bx{i}", 0) for i in range(20)]   # a lower base rate
    vb = {f"b{u}": v for u, v in vb.items()}
    rng = numpy.random.default_rng(3)
    vb.update({f"bx{i}": numpy.array([0.0, 1.0, 0.0]) + 0.1 * rng.normal(size=3) for i in range(20)})
    sb = {u: 0.5 for u, _ in b}
    specs = layer_fit.fit_pooled({"A": (a, sa, va, "qa"), "B": (b, sb, vb, "qb")}, S)
    assert set(specs) == {"A", "B"} and specs["A"]["coef"][1:] == specs["B"]["coef"][1:]
    assert specs["B"]["coef"][0] < specs["A"]["coef"][0]
    assert specs["A"]["question_sha256"] == "qa" and specs["A"]["pooled"] == ["A", "B"]
    oof = layer_fit.out_of_fold_all({"A": ([(u, y, 1.0, f"P{i % 7}") for i, (u, y) in enumerate(a)],
                                           sa, va, "qa")}, dict(S, pool=True))
    assert len(oof["A"]) == len(a)


def test_a_fit_without_the_weight_power_setting_stops():
    import pytest
    graded, scores, vecs = _graded()
    rows = layer_fit._rows(graded, scores, vecs, None)
    with pytest.raises(KeyError, match="fit_weight_power"):
        layer_fit._design(rows, scores, vecs, S)