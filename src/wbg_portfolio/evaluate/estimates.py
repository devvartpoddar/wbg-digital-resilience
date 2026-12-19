"""The estimates of the tuning and the report (docs/method/evaluation.md): every figure is a Horvitz-Thompson
ratio, each graded item weighing 1 / pi, with a 90 per cent range from a bootstrap that resamples projects
(the sample's clusters) with replacement and reweights. One figures function a kind of item.
"""
import numpy

from wbg_portfolio.decide import kept
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.evaluate import regions
from wbg_portfolio.shared import control_panel

BOOT = int(control_panel.require("evaluation.bootstrap"))                       # bootstrap replicates
NA = float("nan")


class Frame:
    """The graded rows of one kind as arrays: weight, cluster, and whatever the kind needs."""

    def __init__(self, rows, weight="weight"):
        self.rows = rows
        self.w = numpy.array([r[weight] for r in rows], dtype=float)
        names = sorted({r["project"] for r in rows})
        idx = {p: i for i, p in enumerate(names)}
        self.cl = numpy.array([idx[r["project"]] for r in rows], dtype=int)
        self.k = len(names)

    def col(self, f):
        return numpy.array([f(r) for r in self.rows], dtype=float)

    def ratio(self, num, den):
        d = float(self.w @ den)
        return float(self.w @ num) / d if d else NA

    def boot(self, num, den, seed=1, reps=BOOT):
        """The 90 per cent range of the ratio over projects resampled with replacement."""
        if not len(self.rows) or not float(self.w @ den):
            return (NA, NA)
        rng = numpy.random.default_rng(seed)
        m = rng.multinomial(self.k, [1.0 / self.k] * self.k, size=reps)          # reps x clusters
        ww = self.w * m[:, self.cl]
        d = ww @ den
        v = numpy.where(d > 0, (ww @ num) / numpy.where(d > 0, d, 1), numpy.nan)
        v = v[~numpy.isnan(v)]
        return (float(numpy.percentile(v, 5)), float(numpy.percentile(v, 95))) if len(v) else (NA, NA)

    def total(self, mask, seed=1, reps=BOOT):
        """The estimated population count of a mask, with its range."""
        est = float(self.w @ mask)
        if not len(self.rows):
            return est, (NA, NA)
        rng = numpy.random.default_rng(seed)
        m = rng.multinomial(self.k, [1.0 / self.k] * self.k, size=reps)
        v = (self.w * m[:, self.cl]) @ mask
        return est, (float(numpy.percentile(v, 5)), float(numpy.percentile(v, 95)))


def _f(x):
    return NA if x is None else float(x)


def measure_kept(f, r):
    """Kept under a candidate rule: the published rule itself (kept.band_rule, then kept.is_digital)
    with the candidate's settings, row by row, so what is tuned is what is published."""
    b = {"low": r["low"], "context": r["context"], "second_grade": r["second_grade"]}
    out = numpy.zeros(len(f.rows))
    for i, (first, ctx, grade, dig) in enumerate(f.rule_inputs):
        out[i] = kept.is_kept(kept.band_rule(first, ctx, grade, b)[0], kept.is_digital(dig, r["digital"]))
    return out


def measure_frame(rows):
    f = Frame(rows)
    f.first = f.col(lambda r: r["score_first"])
    f.ctx = f.col(lambda r: _f(r["score_context"]))
    f.grade = f.col(lambda r: _f(r["second_grade"]))
    f.dig = f.col(lambda r: _f(r["digital_p"]))
    # what the published rule reads, as it reads it: a missing look or digital answer is None
    f.rule_inputs = [(float(a), None if numpy.isnan(c) else float(c), None if numpy.isnan(g) else float(g),
                      None if numpy.isnan(d) else float(d)) for a, c, g, d in zip(f.first, f.ctx, f.grade, f.dig)]
    f.right = {"lenient": f.col(lambda r: r["truth"]["lenient"]), "strict": f.col(lambda r: r["truth"]["strict"])}
    # the graders' digital truth: 1, 0, or NaN where fewer than two graders answered (left out of every
    # figure that reads it); dig_known masks those rows
    f.dig_t_raw = f.col(lambda r: _f(r["truth"]["digital"]))
    f.dig_known = (~numpy.isnan(f.dig_t_raw)).astype(float)
    f.dig_t = numpy.nan_to_num(f.dig_t_raw, nan=0.0)
    aim = f.col(lambda r: _f(r["truth"].get("general_aim")))
    f.aim_known, f.aim = (~numpy.isnan(aim)).astype(float), numpy.nan_to_num(aim, nan=0.0)
    f.cand = (f.first >= regions.FIRST_ASKED).astype(float)
    return f


def measure_figures(f, r, ranges=False):
    """Precision, and recall over two denominators (right pairs among those asked, first 0.3 or more; right
    and digital pairs), lenient and strict, for a rule; with ranges when asked."""
    kept = measure_kept(f, r)
    out = {"kept_estimate": float(f.w @ kept)}
    for how, right in f.right.items():
        figs = {"precision": (kept * right, kept), "recall_asked": (kept * right * f.cand, right * f.cand),
                "recall_digital": (kept * right * f.cand * f.dig_t, right * f.cand * f.dig_t)}
        for name, (num, den) in figs.items():
            out[f"{how}_{name}"] = f.ratio(num, den)
            if ranges:
                out[f"{how}_{name}_range"] = f.boot(num, den)
    return out


def strong_figures(f, t, ranges=False):
    on = (f.score >= t).astype(float)
    out = {}
    for how, right in f.right.items():
        for name, (num, den) in {"precision": (on * right, on), "recall": (on * right, right)}.items():
            out[f"{how}_{name}"] = f.ratio(num, den)
            if ranges:
                out[f"{how}_{name}_range"] = f.boot(num, den)
    return out


def types_figures(f, t, ranges=False):
    hit, pred, true, none = [], [], [], []
    for r in f.rows:
        p = {x for x, s in r["type_scores"].items() if s >= t and not x.startswith(Q.OTH)}
        tr = set(r["truth"]["lenient"])
        hit.append(len(p & tr))
        pred.append(len(p))
        true.append(len(tr))
        none.append(not p)
    hit, pred, true, none = (numpy.array(x, dtype=float) for x in (hit, pred, true, none))
    out = {"lenient_precision": f.ratio(hit, pred), "lenient_recall": f.ratio(hit, true),
           "share_no_type": f.ratio(none, numpy.ones(len(none))),
           "n_precision": int((pred > 0).sum()), "n_recall": int((true > 0).sum()), "n": len(f.rows)}
    if ranges:
        out["lenient_precision_range"], out["lenient_recall_range"] = f.boot(hit, pred), f.boot(hit, true)
    return out


def predicted_assets(r, t, multiple):
    own = sorted(((a, p) for a, p in r["own_scores"].items() if p >= t), key=lambda x: (-x[1], x[0]))
    if own:
        return [a for a, _ in (own if multiple else own[:1])]
    return list(r["second_look_assets"] if multiple else r["second_look_assets"][:1])


def asset_figures(f, t, multiple=True, ranges=False):
    right, pred, has, wrong_none = [], [], [], []
    for r in f.rows:
        p = predicted_assets(r, t, multiple)
        a = r["truth"]["asset"]
        right.append(bool(p) and a in p)
        pred.append(bool(p))
        has.append(a not in (None, "none"))
        wrong_none.append(bool(p) and a == "none")
    right, pred, has, wrong_none = (numpy.array(x, dtype=float) for x in (right, pred, has, wrong_none))
    out = {"lenient_precision": f.ratio(right, pred), "lenient_recall": f.ratio(right * has, has),
           "asset_where_none": f.ratio(wrong_none, pred),
           "n_precision": int(pred.sum()), "n_recall": int(has.sum()), "n": len(f.rows)}
    if ranges:
        out["lenient_precision_range"], out["lenient_recall_range"] = f.boot(right, pred), f.boot(right * has, has)
    return out
