"""The regions of the evaluation sample's units and each region's target (docs/method/evaluation.md): fixed
bins of the stored scores, not today's thresholds, so a stored sample and its grades stay comparable.

A bin includes its lower edge and excludes its upper (a first score of exactly 0.3 is in "first0.3-0.5").
"""
from collections import defaultdict

from wbg_portfolio.decide import links

# Design exception (docs/method/evaluation.md, "The design numbers"): the targets and bins below are the
# evaluation's design, fixed so every drawn sample is comparable; they are not a setting a person tunes.
TARGETS = {
    "measure": {
        "first>=0.95": 130, "first0.85-0.95": 150,
        "band|context<0.3|grade<2": 25, "band|context<0.3|grade>=2": 30,
        "band|context0.3-0.5|grade<2": 30, "band|context0.3-0.5|grade>=2": 45,
        "band|context0.5-0.7|grade<2": 35, "band|context0.5-0.7|grade>=2": 70,
        "band|context0.7-0.85|grade<2": 30, "band|context0.7-0.85|grade>=2": 70,
        "band|context>=0.85|grade<2": 25, "band|context>=0.85|grade>=2": 60,
        "band|no second look": 20,
        "digital<0.1|first>=0.85": 25, "digital<0.1|band": 30,
        "digital0.1-0.3|first>=0.85": 30, "digital0.1-0.3|band": 40,
        "digital0.3-0.5|first>=0.85": 40, "digital0.3-0.5|band": 50,
        "no digital answer|first>=0.85": 10, "no digital answer|band": 10,
        "first0.3-0.5": 100, "first<0.3": 60},
    "package_measure": {
        "score>=0.9": 40, "score0.7-0.9": 60, "score0.5-0.7": 60, "score0.3-0.5": 50, "score<0.3": 40,
        "never asked|pattern match": 70, "never asked|no match": 30},
    "link": {
        "1 strong": 50, "2 same type, same component": 45, "3 same type": 45,
        "4 same asset, same component": 40, "5 same asset, component unknown": 35,
        "6 same asset, component differs": 35},
    "asset": {
        "unit|<0.5": 10, "unit|0.5-0.8": 20, "unit|0.8-0.9": 40, "unit|>=0.9": 40,
        "second_look|<0.5": 40, "second_look|0.5-0.8": 50, "second_look|0.8-0.9": 15, "second_look|>=0.9": 10,
        "none|<0.5": 30, "none|0.5-0.8": 40, "none|0.8-0.9": 10, "none|>=0.9": 5,
        "paragraph|<0.5": 3, "paragraph|0.5-0.8": 3, "paragraph|0.8-0.9": 2, "paragraph|>=0.9": 2},
}

# Regions a measure's minimum does not raise: below 0.3 a pair is only there to bound recall.
NOT_RAISED = {"first<0.3"}
# The first score from which a measure pair counts as asked (region "first<0.3" below it); estimates.py reads it
# from here, so the evaluation's "asked" pairs are the sample's own strata. The region names carry the 0.3 too,
# and a stored sample holds them, so they are not rebuilt from this value.
FIRST_ASKED = 0.3

# The link regions, from the level the publish gives each link (commitment_package_links.level) and,
# for a same-asset link, whether the components are unknown or differ.
LEVEL_REGION = {links.STRONG: "1 strong", links.TYPE_AND_COMPONENT: "2 same type, same component",
                links.TYPE: "3 same type", links.COMPONENT: "4 same asset, same component"}


def _bin(x, edges, names):
    for e, n in zip(edges, names):
        if x < e:
            return n
    return names[-1]


def measure_region(first, ctx, grade, dig):
    """The region of a sentence x measure pair by its first score, digital score (P(2)+P(3)), context score and chat
    grade (None where not asked)."""
    if first < FIRST_ASKED:
        return "first<0.3"
    if first < 0.5:
        return "first0.3-0.5"
    hi = "first>=0.85" if first >= 0.85 else "band"
    if dig is None:
        return f"no digital answer|{hi}"
    if dig < 0.5:
        return _bin(dig, (0.1, 0.3), ("digital<0.1", "digital0.1-0.3", "digital0.3-0.5")) + "|" + hi
    if first >= 0.95:
        return "first>=0.95"
    if first >= 0.85:
        return "first0.85-0.95"
    if ctx is None or grade is None:
        return "band|no second look"
    c = _bin(ctx, (0.3, 0.5, 0.7, 0.85), ("<0.3", "0.3-0.5", "0.5-0.7", "0.7-0.85", ">=0.85"))
    return f"band|context{c}|grade{'>=2' if grade >= 2 else '<2'}"


def score_region(p):
    return "score" + _bin(p, (0.3, 0.5, 0.7, 0.9), ("<0.3", "0.3-0.5", "0.5-0.7", "0.7-0.9", ">=0.9"))


def asset_band(p):
    return _bin(p if p is not None else 0.0, (0.5, 0.8, 0.9), ("<0.5", "0.5-0.8", "0.8-0.9", ">=0.9"))


def link_region(level, relation):
    """The region of a link from its published level and, at the asset level, its component relation
    (join_keys.component_relation: unknown, different or same). A value the sample has no region for stops
    the draw: a missing relation is not "differs"."""
    if level in LEVEL_REGION:
        return LEVEL_REGION[level]
    if level == links.ASSET and relation in ("unknown", "different"):
        return "5 same asset, component unknown" if relation == "unknown" else "6 same asset, component differs"
    raise SystemExit(f"check sample: a link at level {level!r} with component relation {relation!r} has no region")


def asset_targets(units):
    """The asset targets, each (level, band) cell's split equally over its typed and unspecified parts."""
    parts = defaultdict(set)
    for u in units:
        parts[u["region"].split("|unspecified")[0]].add(u["region"])
    out = {}
    for cell, regions in parts.items():
        if cell not in TARGETS["asset"]:              # no target: chances.inclusion stops on the region
            continue
        for r in regions:
            out[r] = TARGETS["asset"][cell] / len(regions)
    return out
