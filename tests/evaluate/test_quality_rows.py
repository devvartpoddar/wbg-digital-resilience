"""The holdout rows of measure_quality (src/wbg_portfolio/evaluate/quality_rows.py)."""
import pytest

from wbg_portfolio.evaluate import estimates, quality_rows


def test_the_holdout_sheet_and_the_person_graded_sheets_keep_each_other(pg):
    from wbg_portfolio.shared import db
    from wbg_portfolio.publish import decision_tables
    row = lambda sheet, p: {"label_set": "cra", "question_sha256": "q", "sheet": sheet, "graded_units": 40,
                            "precision": p, "recall": 0.5, "evaluated_at": "2026-11-21T00:00:00Z", "scope": "measure"}
    with pg.transaction():
        decision_tables.replace_quality(pg, [row("evaluation", 0.8)], {"evaluation", "training"}, "evaluate")
    with pg.transaction():
        decision_tables.replace_quality(pg, [row("holdout", 0.9)], {"holdout"}, "tune")
    with pg.transaction():
        decision_tables.replace_quality(pg, [row("evaluation", 0.7)], {"evaluation", "training"}, "evaluate")
    got = db.rows(pg, f"SELECT sheet, precision FROM {db.SCHEMA}.measure_quality ORDER BY sheet")
    assert [(s, float(p)) for s, p in got] == [("evaluation", 0.7), ("holdout", 0.9)]


def _rows(n_kept, n_other):
    row = lambda first: {"score_first": first, "score_context": 0.9, "second_grade": 3, "digital_p": 0.9, "weight": 1,
                         "project": "P", "label_set": "cra", "truth": {"lenient": True, "strict": True, "digital": True}}
    return [row(0.95) for _ in range(n_kept)] + [row(0.2) for _ in range(n_other)]


CUR = {"low": 0.5, "context": 0.6, "second_grade": 2, "digital": 0.5}


def test_graded_units_is_the_kept_graded_pairs_the_precision_rests_on(monkeypatch):
    rows = _rows(3, 2)
    f = estimates.measure_frame(rows)
    monkeypatch.setattr(quality_rows, "MIN_PER_MEASURE", 2)
    own = quality_rows.quality_rows(f, rows, CUR, 1)
    assert [(r["scope"], r["graded_units"]) for r in own] == [("measure", 3)]
    assert "evaluated_at" not in own[0]             # no clock in them: holdout_s<seed>.json holds them
    monkeypatch.setattr(quality_rows, "MIN_PER_MEASURE", 100)
    overall = quality_rows.quality_rows(f, rows, CUR, 1)
    assert [(r["scope"], r["graded_units"]) for r in overall] == [("overall", 3)]


def test_the_rows_are_stamped_when_they_are_stored(pg, monkeypatch):
    from wbg_portfolio.shared import db
    rows = _rows(3, 2)
    monkeypatch.setattr(quality_rows, "MIN_PER_MEASURE", 2)
    monkeypatch.setattr(quality_rows, "utc_stamp", lambda: "2026-11-21T00:00:00Z")
    quality_rows.write_quality(pg, quality_rows.quality_rows(estimates.measure_frame(rows), rows, CUR, 1))
    got = db.rows(pg, f"SELECT sheet, evaluated_at::date::text FROM {db.SCHEMA}.measure_quality")
    assert got == [("holdout", "2026-11-21")]


def test_a_measure_whose_labels_fail_to_load_stops_the_rows_instead_of_dropping_its_row(monkeypatch):
    rows = _rows(3, 2)
    monkeypatch.setattr(quality_rows.Q, "load", lambda name: (_ for _ in ()).throw(SystemExit("scale missing")))
    with pytest.raises(SystemExit, match="scale missing"):
        quality_rows.quality_rows(estimates.measure_frame(rows), rows, CUR, 1)
