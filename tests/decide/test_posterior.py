"""The probability layer (src/wbg_portfolio/decide/posterior.py): the model's score combined with
how similar a sentence is to the sentences a person graded for the label.
Invented vectors and grades; no document text."""
import numpy

from wbg_portfolio.decide import posterior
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


def test_similar_to_graded_yes_scores_higher_at_the_same_model_score():
    graded, scores, vecs = _graded()
    spec = layer_fit.fit(graded, scores, vecs, "q1", "cra", S)
    vecs.update(new_yes=numpy.array([0.95, 0.05, 0.0]), new_no=numpy.array([0.05, 0.95, 0.0]))
    layer = posterior.Layer(spec, vecs.get)
    assert layer.probability("new_yes", 0.5) > 0.8 > 0.2 > layer.probability("new_no", 0.5)


def test_a_graded_sentence_is_scored_without_its_own_grade():
    graded, scores, vecs = _graded()
    spec = layer_fit.fit(graded, scores, vecs, "q1", "cra", S)
    layer = posterior.Layer(spec, vecs.get)
    # u0 is a graded "no" among nos: left out, its neighbours still say no
    assert layer.probability("u0", 0.5) < 0.5
    assert layer.ids["u0"] == 0


def test_a_sentence_with_no_vector_keeps_the_models_score():
    graded, scores, vecs = _graded()
    layer = posterior.Layer(layer_fit.fit(graded, scores, vecs, "q1", "cra", S), vecs.get)
    assert layer.probability("not_embedded", 0.37) == 0.37


def test_a_near_copy_does_not_vote_but_a_sentence_of_the_same_project_does():
    graded, scores, vecs = _graded()
    graded = [(u, y, 1.0, "A" if y else "B") for u, y in graded]   # every yes in project A
    s = dict(S, near_copy=0.999)
    spec = layer_fit.fit(graded, scores, vecs, "q1", "cra", s)
    layer = posterior.Layer(spec, vecs.get)
    vecs["near_yes"] = numpy.array([0.95, 0.05, 0.0])
    # The yes of every project vote for a new sentence, its own project's too.
    assert layer.probability("near_yes", 0.5) > 0.8
    # A near-copy of a graded yes is not informed by it.
    vecs["copy"] = vecs["u1"].copy()
    sims = layer.G @ posterior.unit_vector(vecs["copy"])
    assert layer.ids["u1"] in layer.graded.drop(sims, 0.999)
    # Off (the default), only the sentence itself is left out.
    assert list(layer.graded.drop(sims, posterior.near_copy_limit("off"))) == []


def test_the_gram_shortcut_gives_the_centroids_summed_directly():
    graded, scores, vecs = _graded()
    rows = layer_fit._rows(graded, scores, vecs, None)
    y = numpy.array([r[1] for r in rows], dtype="float64")
    w = numpy.linspace(0.5, 2.0, len(rows))
    G = numpy.array([posterior.unit_vector(vecs[r[0]]) for r in rows])
    gr = posterior.Graded(G, y, w)
    v = posterior.unit_vector(numpy.array([0.7, 0.3, 0.1]))
    s = G @ v
    drop = numpy.array([0, 3, 7])
    keep = numpy.ones(len(rows), dtype=bool)
    keep[drop] = False
    pos, neg = keep & (y > 0), keep & (y == 0)
    cp = posterior.unit_vector((G[pos] * w[pos, None]).sum(axis=0)) @ v
    cn = posterior.unit_vector((G[neg] * w[neg, None]).sum(axis=0)) @ v
    assert abs(gr.features(s, drop, 20.0, True)[1] - (cp - cn)) < 1e-9


def test_a_spec_fitted_before_near_copy_was_a_setting_is_still_read():
    graded, scores, vecs = _graded()
    spec = layer_fit.fit(graded, scores, vecs, "q1", "cra", S)
    del spec["settings"]["near_copy"]
    assert posterior.Layer(spec, vecs.get).near == 2.0
