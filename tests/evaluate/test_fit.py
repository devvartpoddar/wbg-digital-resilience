"""The figures `check evaluate` stores for a measure (src/wbg_portfolio/evaluate/fit.py)."""
import pytest

from wbg_portfolio.evaluate import fit


def test_the_stored_precision_is_the_band_rules_not_a_raw_score_at_a_floor():
    units = {"a": {"committed": True, "label_id": "l1"}, "b": {"committed": False, "label_id": "l1"},
             "c": {"committed": True, "label_id": "l2"}}
    rows = [("a", 1, 1.0, set()), ("b", 1, 1.0, set()), ("c", 0, 1.0, set()), ("d", 0, 1.0, set())]
    p, r = fit.band_pr(rows, units, "l1")
    assert (p, r) == (pytest.approx(1.0), pytest.approx(0.5))     # only "a" is committed under l1; "d" is unknown
    assert fit.band_pr(rows, {}, "l1") == (None, 0.0)              # nothing committed: no precision, never a number


def test_the_package_asset_pass_keeps_the_asset_layer_the_asset_pass_wrote(pg, monkeypatch):
    """Both kinds' labels are the assets set's ids, and the store holds one layer a label: a package
    has no sentence vector, so it never fits one, and its pass must not empty the assets' layers."""
    from wbg_portfolio.decide import fits
    from wbg_portfolio.decide import questions as Q
    fits.write(pg, "layer", Q.ASSETS, {"a1": {"question_sha": "q-asset", "b": [1.0]}})
    rows = [(f"pk{i}", i % 2, 1.0, {f"P{i}"}) for i in range(40)]
    block = (rows, {r[0]: 0.2 + 0.6 * r[1] for r in rows}, {}, "q-package", {r[0]: "train" for r in rows})
    monkeypatch.setattr(fit, "blocks", lambda *a, **k: {(Q.ASSETS, "a1"): block})
    lines, _ = fit.fit_kind(pg, None, "package_asset", ["cra"], lambda *_: None)
    assert fits.read(pg, "layer", Q.ASSETS, {"a1": "q-asset"}) == {"a1": {"question_sha": "q-asset", "b": [1.0]}}
    assert any("not fitted (a package has no sentence vector)" in line for line in lines)


def test_the_type_pass_keeps_the_measure_layer_the_measure_pass_wrote(pg, monkeypatch):
    """A measure's layers and its types' layers share kind 'layer' and the set's name: the type pass
    replaces its own labels' rows only, so the measure's reader still finds the measure layer."""
    from wbg_portfolio.decide import fits
    from wbg_portfolio.evaluate import layer_fit
    measure = {"question_sha": "q-measure", "b": [1.0]}
    fits.write(pg, "layer", "cra", {"cra_l1": measure})
    rows = [(f"u{i}", i % 2, 1.0, {f"P{i}"}) for i in range(40)]
    block = (rows, {r[0]: 0.2 + 0.6 * r[1] for r in rows}, {}, "q-type", {r[0]: "train" for r in rows})
    monkeypatch.setattr(fit, "blocks", lambda *a, **k: {("cra", "t1"): block})
    spec = {"question_sha256": "q-type", "b": [2.0]}
    monkeypatch.setattr(layer_fit, "fit_pooled", lambda train, s: {k: spec for k in train})
    monkeypatch.setattr(layer_fit, "fit", lambda *a, **k: spec)
    fit.fit_kind(pg, None, "type", ["cra"], lambda *_: None)
    assert fits.read(pg, "layer", "cra", {"cra_l1": "q-measure"}) == {"cra_l1": measure}
    assert fits.read(pg, "layer", "cra", {"t1": "q-type"}) == {"t1": dict(spec, question_sha="q-type")}


def test_the_grades_are_read_in_a_fixed_order_so_float_sums_repeat(pg):
    from wbg_portfolio.evaluate import person_grades
    row = lambda sha: {"kind": "measure", "label_set": "cra", "label_id": "cra", "item_sha": sha, "design": "eval",
                       "grade": "3", "grader": "person", "source": "t", "question_sha": "q", "stratum": "",
                       "weight": 1.0, "note": "", "graded_at": "2026-01-01T00:00:00Z"}
    person_grades.store_grades(pg, [row("c"), row("a"), row("b")])
    assert [r[2] for r in fit.grades_of(pg, "measure", "cra")] == ["a", "b", "c"]
