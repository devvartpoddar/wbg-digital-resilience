"""The holdout rows of measure_quality for the current rule (docs/method/evaluation.md): what the app quotes for
a measure."""
import numpy

from wbg_portfolio.decide import questions as Q
from wbg_portfolio.evaluate.estimates import measure_kept
from wbg_portfolio.publish import decision_tables
from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.dates import utc_stamp

MIN_PER_MEASURE = int(control_panel.require("evaluation.min_per_measure"))      # holdout items for own figures


def quality_rows(f, rows, cur, seed):
    """measure_quality rows (sheet holdout) for the current rule: a measure's own figures where it has
    MIN_PER_MEASURE holdout items or more, the overall figures (scope overall) otherwise. graded_units is the
    number of kept graded pairs the precision rests on (the measure's, or all measures' for scope overall).
    The rows carry no time: they go into holdout_s<seed>.json, which a rerun must reproduce byte for byte."""
    kept = measure_kept(f, cur)
    right = f.right["lenient"]
    overall = (f.ratio(kept * right, kept), f.ratio(kept * right * f.cand, right * f.cand))
    out = []
    for name in sorted({r["label_set"] for r in rows}):
        mine = numpy.array([r["label_set"] == name for r in rows], dtype=float)
        n = int(mine.sum())
        own = n >= MIN_PER_MEASURE
        p, r_ = ((f.ratio(mine * kept * right, mine * kept), f.ratio(mine * kept * right * f.cand, mine * right * f.cand))
                 if own else overall)
        labs, scale = Q.load(name)              # a failed load stops the run: no measure's row is dropped quietly
        qsha = Q.sha(Q.graded_question(labs[0], scale))
        units = int((mine * kept).sum()) if own else int(kept.sum())     # the kept graded pairs precision rests on
        out.append({"label_set": name, "version": "", "question_sha256": qsha, "sheet": "holdout",
                    "graded_units": units, "precision": None if numpy.isnan(p) else round(p, 4),
                    "recall": None if numpy.isnan(r_) else round(r_, 4),
                    "report_path": f"data/reports/evaluation_s{seed}.md", "scope": "measure" if own else "overall"})
    return out


def write_quality(conn, rows):
    """Replace the holdout rows of measure_quality, keeping every other sheet's, stamped with the time they
    are stored."""
    at = utc_stamp()
    with conn.transaction():
        decision_tables.replace_quality(conn, [{**r, "evaluated_at": at} for r in rows], {"holdout"}, "tune")
    conn.commit()
