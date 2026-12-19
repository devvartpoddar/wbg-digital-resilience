"""The estimates of the tuning and the report (src/wbg_portfolio/evaluate/estimates.py). Everything here is invented."""
import random


from wbg_portfolio.decide import kept
from wbg_portfolio.evaluate import estimates, regions


def test_tuning_reads_the_published_rule(monkeypatch):
    calls = []
    real = kept.band_rule
    monkeypatch.setattr(kept, "band_rule", lambda *a: calls.append(a) or real(*a))
    f = estimates.measure_frame([{"score_first": 0.7, "score_context": 0.8, "second_grade": 3, "digital_p": 0.9,
                               "weight": 1, "project": "P", "truth": {"lenient": True, "strict": True, "digital": True}}])
    assert list(estimates.measure_kept(f, {"low": 0.5, "context": 0.7, "second_grade": 2, "digital": 0.5})) == [1.0]
    assert calls and calls[0][3]["context"] == 0.7


def test_the_tuned_rule_is_the_band_rule():
    rng = random.Random(5)
    rows = []
    for i in range(400):
        first = rng.random()
        ctx = rng.choice([None, rng.random()])
        g = rng.choice([None, 0, 1, 2, 3])
        dig = rng.choice([None, rng.random()])
        rows.append({"score_first": first, "score_context": ctx, "second_grade": g, "digital_p": dig, "weight": 1,
                     "project": "P", "truth": {"lenient": True, "strict": False, "digital": True}})
    f = estimates.measure_frame(rows)
    for rule in ({"low": 0.5, "context": 0.6, "second_grade": 2, "digital": 0.5},
                 {"low": 0.6, "context": 0.8, "second_grade": 1, "digital": 0.3}):
        b = dict(rule)
        got = estimates.measure_kept(f, rule)
        for r, k in zip(rows, got):
            want = kept.band_rule(r["score_first"], r["score_context"], r["second_grade"], b)[0] and \
                kept.is_digital(r["digital_p"], rule["digital"])
            assert bool(k) == bool(want)


def test_a_pair_with_no_digital_truth_is_left_out_of_the_digital_figures():
    row = lambda dig_truth: {"score_first": 0.95, "score_context": 0.9, "second_grade": 3, "digital_p": 0.9,
                             "weight": 1, "project": "P",
                             "truth": {"lenient": True, "strict": True, "digital": dig_truth}}
    rule = {"low": 0.5, "context": 0.6, "second_grade": 2, "digital": 0.5}
    known = estimates.measure_figures(estimates.measure_frame([row(True), row(False)]), rule)
    with_unknown = estimates.measure_figures(estimates.measure_frame([row(True), row(False), row(None), row(None)]), rule)
    assert with_unknown["lenient_recall_digital"] == known["lenient_recall_digital"] == 1.0
    f = estimates.measure_frame([row(True), row(None)])
    assert list(f.dig_known) == [1.0, 0.0] and list(f.dig_t) == [1.0, 0.0]


def test_the_first_pass_cut_is_the_samples_own_stratum_boundary_not_the_search_gate(monkeypatch):
    """A pair counts as asked from the first score the sample's strata start at (first<0.3 below it),
    not from measure.gate_cosine, a search-similarity cut on another scale."""
    rows = [{"score_first": s, "score_context": None, "second_grade": None, "digital_p": None, "weight": 1,
             "project": "P", "truth": {"lenient": True, "strict": True, "digital": True}} for s in (0.25, 0.35, 0.45)]
    assert list(estimates.measure_frame(rows).cand) == [0.0, 1.0, 1.0]
    from wbg_portfolio.shared import control_panel
    real = control_panel.require
    monkeypatch.setattr(control_panel, "require", lambda k: "0.4" if k == "measure.gate_cosine" else real(k))
    assert list(estimates.measure_frame(rows).cand) == [0.0, 1.0, 1.0]
    monkeypatch.setattr(regions, "FIRST_ASKED", 0.4)
    assert list(estimates.measure_frame(rows).cand) == [0.0, 0.0, 1.0]
    assert regions.measure_region(0.35, None, None, None) == "first<0.3"     # the sample reads the same boundary


def test_the_holdout_tables_of_types_and_assets_give_their_base():
    f = estimates.Frame([{"weight": 2.0, "project": "P", "type_scores": {"site": 0.9}, "truth": {"lenient": ["site"]}},
                    {"weight": 2.0, "project": "P", "type_scores": {"site": 0.1}, "truth": {"lenient": ["site"]}},
                    {"weight": 2.0, "project": "P", "type_scores": {}, "truth": {"lenient": []}}])
    m = estimates.types_figures(f, 0.5)
    assert (m["n_precision"], m["n_recall"], m["n"]) == (1, 2, 3)
