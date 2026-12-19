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


def test_the_wilson_interval_of_five_in_ten_is_about_024_to_076_and_empty_without_rows():
    lo, hi = fit.wilson(5, 10)
    assert (round(lo, 3), round(hi, 3)) == (0.237, 0.763)         # centre 0.5, half-width 1.96 * 0.1860 / 1.3842
    assert fit.wilson(0, 0) == (None, None)
    assert fit.wilson(10, 10)[1] == 1.0 and fit.wilson(0, 10)[0] == 0.0     # clipped to [0, 1]


def test_the_precision_recall_table_has_a_row_a_floor_and_marks_the_panels_floor():
    probs = dict(enumerate([0.9, 0.8, 0.4, 0.2]))
    rows = [(0, 1, 1.0, None), (1, 0, 1.0, None), (2, 1, 1.0, None), (3, 0, 1.0, None)]
    lines = fit.pr_table(rows, probs, 0.5, "measure")
    assert lines[0].startswith("| measure: floor |")
    at = next(line for line in lines if line.startswith("| 0.50 (the floor)"))
    # two rows kept, one yes: precision 0.50 and recall 0.50, each Wilson (1 of 2): 0.5 +- 1.96*0.6042/2.9208 = 0.09 to 0.91
    assert at.startswith("| 0.50 (the floor) | 0.50 (0.09-0.91) | 0.50 (0.09-0.91) | 2 |")
    assert next(line for line in lines if line.startswith("| 0.90 ")).endswith("| 1 |")
    assert sum(1 for line in lines if line.startswith("| 0.5")) == 1                        # the floor joins the fixed ones


def test_the_gate_of_a_label_is_the_lowest_graded_yes_and_is_written_for_the_next_run(monkeypatch):
    from types import SimpleNamespace
    from wbg_portfolio.decide import fits, funnel
    from wbg_portfolio.decide import questions as Q
    lid = Q.load("cra")[0][0]["id"]
    rows = [(f"u{i}", 1, 1.0, set()) for i in range(20)]
    corpus = SimpleNamespace(data=None, texts={r[0]: "t" for r in rows}, row_of={r[0]: i for i, r in enumerate(rows)})
    cos = {lid: [0.30 + i / 100 for i in range(20)]}
    monkeypatch.setattr(funnel, "best_cosines", lambda name, data, corpus: ("run1", cos))
    monkeypatch.setattr(fit, "grades_of", lambda *a, **k: [])
    written = {}
    monkeypatch.setattr(fits, "write", lambda conn, kind, name, specs, **k: written.update({(kind, name): specs}))
    bl = {("cra", lid): (rows, {}, {}, "q", {r[0]: "train" for r in rows})}
    out = fit.gate_lines(None, corpus, "measure", ["cra"], bl)
    assert out[:2] == ["", "Skip rule:"] and f"- cra/{lid}: gate 0.3000 on the best cosine; 0.0% of 20 graded yes below it" in out[2]
    spec = written[("gate", "cra")][lid]
    assert (spec["gate"], spec["lost"], spec["positives"]) == (0.3, 0.0, 20)
    # fewer graded yes than skip.min_positives: no gate is fitted and the panel's stands
    short = {("cra", lid): (rows[:5], {}, {}, "q", {r[0]: "train" for r in rows})}
    assert "too few or all pattern-matched" in fit.gate_lines(None, corpus, "measure", ["cra"], short)[2]
    assert written[("gate", "cra")] == {}


def test_the_grid_ranks_every_combination_by_weighted_log_loss(monkeypatch):
    from wbg_portfolio.evaluate import layer_fit
    monkeypatch.setattr(fit, "GRID", {"ridge": [1.0, 4.0]})
    monkeypatch.setattr(layer_fit, "out_of_fold_all", lambda train, st: {})
    rows = [("u1", 1, 1.0, None), ("u2", 0, 1.0, None)]
    train = {("cra", "l1"): (rows, {"u1": 0.8, "u2": 0.4}, {}, "q")}
    logged = []
    lines = fit.grid_lines(train, {}, logged.append)
    # log loss = -(ln 0.8 + ln 0.6) / 2 = 0.367; the yes outranks the no, so the AUC is 1
    assert lines[1] == "Layer settings, 2 combinations out of fold (log loss, lower is better):"
    assert lines[-2:] == ["| 1 | 1.0 | 0.367 | 1.000 |", "| 2 | 4.0 | 0.367 | 1.000 |"] and logged == []


def test_a_kind_that_fails_is_written_in_the_report_and_the_run_still_ends_non_zero(pg, tmp_path, monkeypatch):
    def fail(conn, corpus, kind, names, log, grid=False):
        if kind == "asset":
            raise SystemExit("asset scores are missing")
        return [f"## {kind}", ""], {}
    monkeypatch.setattr(fit, "fit_kind", fail)
    with pytest.raises(SystemExit, match="asset evaluation failed") as e:
        fit.fit_and_report(pg, str(tmp_path), corpus=object(), names=["cra"], log=lambda *_: None)
    report = (tmp_path / "reports" / "evaluate.md").read_text()
    assert "- asset scores are missing" in report and "## type" in report and "evaluate.md" in str(e.value)


def test_graded_units_counts_the_kept_pairs_on_every_sheet_not_all_graded_rows():
    units = {"a": {"committed": True, "label_id": "l1"}, "b": {"committed": False, "label_id": "l1"},
             "c": {"committed": True, "label_id": "l2"}}
    rows = [("a", 1, 1.0, set()), ("b", 1, 1.0, set()), ("c", 0, 1.0, set()), ("d", 0, 1.0, set())]
    assert sum(fit.band_on(rows, units, "l1")) == 1 and sum(fit.band_on(rows, units, "l2")) == 1

