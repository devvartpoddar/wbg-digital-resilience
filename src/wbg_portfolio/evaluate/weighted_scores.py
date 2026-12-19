"""Weighted precision, recall, area under the curve and the floor suggested from them: the report maths
of the layer's check (src/wbg_portfolio/evaluate/fit.py). Every row counts by its design weight.
"""


def weighted_pr(probs, ys, ws, t):
    """(precision, recall, kept) at floor t, every row weighted by its
    design weight; None where undefined."""
    kept = sum(w for p, y, w in zip(probs, ys, ws) if p >= t)
    tp = sum(w for p, y, w in zip(probs, ys, ws) if p >= t and y)
    pos = sum(w for y, w in zip(ys, ws) if y)
    return (tp / kept if kept else None), (tp / pos if pos else None), kept


def suggest_floor(probs, ys, target, ws=None):
    """(floor, precision, recall) on a 0.01 grid with the most recall whose
    weighted precision reaches target (the highest such floor on ties, for
    margin), or the most precise one when none does. Read it off
    out-of-fold probabilities: a floor chosen on the rows a layer was fitted
    on looks better than it is."""
    ws = ws or [1.0] * len(probs)
    best, top = None, None
    for t in [x / 100 for x in range(1, 100)]:
        prec, rec, kept = weighted_pr(probs, ys, ws, t)
        if not kept:
            continue
        if prec >= target and (best is None or rec >= best[2]):
            best = (t, prec, rec)
        if top is None or prec > top[1]:
            top = (t, prec, rec)
    return best or top


def wauc(ps, ys, ws):
    """Weighted AUC: the weighted share of (yes, no) pairs ranked right; None
    without both classes."""
    pos = [(p, w) for p, y, w in zip(ps, ys, ws) if y]
    neg = [(p, w) for p, y, w in zip(ps, ys, ws) if not y]
    if not pos or not neg:
        return None
    num = sum(wp * wn * (1.0 if pp > pn else 0.5 if pp == pn else 0.0) for pp, wp in pos for pn, wn in neg)
    return num / (sum(w for _, w in pos) * sum(w for _, w in neg))


def effective_n(ws):
    """Kish's effective sample size of weighted rows."""
    s, s2 = sum(ws), sum(w * w for w in ws)
    return (s * s / s2) if s2 else 0.0
