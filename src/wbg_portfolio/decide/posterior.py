"""The probability layer as it is applied: a fitted spec (a logistic regression on the model's score
and on the sentence's similarity to the sentences a person graded for the same label: a
sharpness-weighted vote, and the distance between the graded yes and no centroids) turned into a
probability for one sentence. A graded sentence never votes for itself. Fitted by
src/wbg_portfolio/evaluate/layer_fit.py, read through src/wbg_portfolio/decide/fits.py
(docs/method/decisions.md).
"""
import math

import numpy


def logit(p):
    p = min(max(float(p), 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def unit_vector(v):
    v = numpy.asarray(v, dtype="float64")
    n = numpy.linalg.norm(v)
    return v / n if n else v


def near_copy_limit(v):
    """posterior.near_copy as a number: 'off' lets every graded
    sentence vote but the sentence itself."""
    if isinstance(v, str) and v.strip().lower() in ("off", "none"):
        return 2.0
    return float(v)


class Graded:
    """The graded sentences of one label (unit vectors G, grades y, design
    weights w) with what the two similarity features need precomputed, so a
    sentence's features cost one product with G."""

    def __init__(self, G, y, w):
        self.G, self.y, self.w = G, y, w
        self.S = G @ G.T if len(G) else numpy.zeros((0, 0))
        self.wc = {c: w * ((y > 0) if c else (y == 0)) for c in (1, 0)}
        self.Sw = {c: self.S @ self.wc[c] for c in self.wc}
        self.N = {c: float(self.wc[c] @ self.Sw[c]) for c in self.wc}

    def drop(self, s, near_copy, own=None):
        """The rows that may not inform a sentence with similarities s: its
        near-copies (similarity at near_copy or more) and itself."""
        d = numpy.flatnonzero(s >= near_copy)
        return numpy.union1d(d, [own]).astype(int) if own is not None else d

    def features(self, s, drop, sharpness, centroid):
        """[vote, centroid difference] for a sentence whose similarities to
        the graded rows are s (unit vectors, so s = G @ vec), the rows in
        `drop` left out. The centroid of a class is the unit vector of its
        weighted sum; its norm comes from the Gram matrix less the dropped
        rows, so nothing is summed again."""
        keep = numpy.ones(len(s), dtype=bool)
        keep[drop] = False
        k = self.w * numpy.exp(sharpness * (s - 1.0)) * keep
        vote = float((k * self.y).sum() / k.sum()) if k.sum() else 0.5
        out = [vote]
        if centroid:
            c = []
            for cls in (1, 0):
                wc = self.wc[cls]
                R = drop[wc[drop] > 0]
                n2 = self.N[cls] - 2 * float(wc[R] @ self.Sw[cls][R]) + \
                    float(wc[R] @ self.S[numpy.ix_(R, R)] @ wc[R])
                c.append(float((wc * keep) @ s) / math.sqrt(n2) if n2 > 1e-12 else 0.0)
            out.append(c[0] - c[1])
        return out


class Layer:
    """A fitted layer ready to apply: probability(unit_id, score)."""

    def __init__(self, spec, vector_of):
        self.spec = spec
        rows = [g for g in spec["graded"] if vector_of(g[0]) is not None]
        self.ids = {g[0]: i for i, g in enumerate(rows)}
        y = numpy.array([g[1] for g in rows], dtype="float64")
        # a stored spec whose graded rows carry no weight counts each once
        w = numpy.array([float(g[2]) if len(g) > 2 else 1.0 for g in rows], dtype="float64")
        G = numpy.array([unit_vector(vector_of(g[0])) for g in rows]) if rows else numpy.zeros((0, 1))
        self.graded = Graded(G, y, w)
        self.y, self.G = y, G
        self.vector_of = vector_of
        st = spec["settings"]
        self.sharp, self.cent = st["sharpness"], st["centroid"]
        # a spec fitted before near_copy was a setting does not hold it: it was fitted with "off"
        self.near = near_copy_limit(st.get("near_copy", "off"))
        self.mu, self.sd, self.b = (numpy.array(spec[k]) for k in ("mu", "sd", "coef"))

    def probability(self, unit_id, score):
        """The posterior for a sentence from its model score (sentences of
        the same project vote too)."""
        v = self.vector_of(unit_id)
        if v is None or not len(self.y):
            return float(score)
        sims = self.G @ unit_vector(v)
        drop = self.graded.drop(sims, self.near, self.ids.get(unit_id))
        x = numpy.array([logit(score)] + self.graded.features(sims, drop, self.sharp, self.cent))
        z = self.b[0] + float(((x - self.mu) / self.sd) @ self.b[1:])
        z = max(-30.0, min(30.0, z))
        return 1 / (1 + math.exp(-z))
