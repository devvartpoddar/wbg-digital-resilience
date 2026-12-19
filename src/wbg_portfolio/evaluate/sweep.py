"""The rules a sweep tries on the tuning set and the two operating points it names (docs/method/evaluation.md,
"Tuning and the report"): the frontier of lenient precision against recall, precision first, balanced.
"""
import numpy

from wbg_portfolio.shared import control_panel

BALANCED_POINTS = float(control_panel.require("evaluation.balanced_points"))    # lenient precision given up
# Design exception (docs/method/evaluation.md, "The design numbers"): the sweep ranges below are the
# evaluation's design (the frontier is comparable between runs), not a setting a person tunes.
THRESHOLDS = [round(0.30 + 0.05 * i, 2) for i in range(14)]          # 0.30 .. 0.95


# Design exception: the ranges tried below are the sweep's design (docs/method/evaluation.md, "The design numbers").
def grid():
    """The rules the sweep tries: the published rule's shape (the mean of the first score and the context
    score against `context`, the grade, the digital floor) over low, context, grade and digital."""
    out = []
    for low in (0.5, 0.6, 0.7):
        for ctx in (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9):
            for g in (0, 1, 2, 3):
                for dig in (0.3, 0.4, 0.5, 0.6):
                    out.append({"low": low, "context": ctx, "second_grade": g, "digital": dig})
    return out


def frontier(points):
    """The rules no other beats on both lenient precision and asked recall, best precision first."""
    pts = sorted((x for x in points if not numpy.isnan(x[1]["lenient_precision"])),
                 key=lambda x: (-x[1]["lenient_precision"], -x[1]["lenient_recall_asked"]))
    out, best = [], -1.0
    for r, m in pts:
        if m["lenient_recall_asked"] > best:
            out.append((r, m))
            best = m["lenient_recall_asked"]
    return out


def operating_points(points, base, p="lenient_precision", rc="lenient_recall_asked", near=None):
    """(precision first, balanced): the most recall with precision not below the base's, and the most recall
    with precision within BALANCED_POINTS of it; ties go to the higher precision, then to the rule nearest
    `near` (the current settings)."""
    bp = base[p]

    def dist(r):
        if not near:
            return 0.0
        return sum(abs(float(v) - float(near.get(k, v))) for k, v in r.items() if k in near)

    def best(floor):
        ok = [(r, m) for r, m in points if not numpy.isnan(m[p]) and m[p] >= floor - 1e-9 and not numpy.isnan(m[rc])]
        return max(ok, key=lambda x: (round(x[1][rc], 9), round(x[1][p], 9), -dist(x[0])), default=(None, None))
    return best(bp), best(bp - BALANCED_POINTS)


def threshold_sweep(fn, ts=THRESHOLDS):
    return [({"t": t}, fn(t)) for t in ts]
