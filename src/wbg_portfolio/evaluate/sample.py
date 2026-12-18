"""The evaluation sample (docs/method/evaluation.md): a reproducible Poisson draw with unequal chances from
what is published, so three grader models can mark it and the thresholds can be tuned on one part and
reported on the other.

  draw(conn, data, seed, dry_run=False) -> {kind: rows}   writes data/samples/s<seed>/<kind>.jsonl

Four kinds of item, each a population read from the published tables (db.SCHEMA) and the stored scores:

  measure          every scored sentence x measure (measure_findings)
  package_measure  every package x measure with a package_measure score, and the packages never asked it
  link             every kept sentence x package linked in commitment_package_links, at its published level
  asset            every kept sentence (is_committed and is_digital, in measure_findings)

Each unit falls in one region of its stored scores, and each region has a target: the number of its
units the sample should hold in expectation. A unit's chance pi is its region's target over the region's
size (at most 1); a measure whose expected count is under MEASURE_MIN has the chances of its pairs from
0.3 up raised until it reaches it, and a project whose expected count is over PROJECT_CAP of the kind's
total has its chances scaled down to the cap. A unit is in the sample when a hash of the seed, the kind and
its ids, read as a number in [0, 1), is below pi; a second, independent hash puts it in the tuning set
(TUNING of them) or the holdout set. Every row carries pi, so every estimate weighs it by 1 / pi.

Nothing here assumes a threshold: the regions are fixed bins of the scores, what is kept is read from the
published tables, and what a package has is read through decide (the settings loader). The rows carry the
text the graders are shown (sentence, the paragraph with the sentence marked, section, component,
lead-in; package description, category, component, method, amount), so they are data, never committed.
"""
import json
import os
import re
from array import array
from collections import Counter, defaultdict

from wbg_portfolio.shared import files
from wbg_portfolio.shared import db
from wbg_portfolio.decide import asset_map
from wbg_portfolio.decide import links
from wbg_portfolio.decide import scores
from wbg_portfolio.decide import types
from wbg_portfolio.shared import labels
from wbg_portfolio.decide.corpus import included_projects, window
from wbg_portfolio.evaluate.draws import uniform
from wbg_portfolio.shared.paths import where

KINDS = ("measure", "package_measure", "link", "asset")
TUNING = 0.6                 # share of the sample in the tuning set; the rest is the holdout set
PROJECT_CAP = 0.04           # most of a kind's expected count one project may hold
MEASURE_MIN = 25             # fewest expected measure pairs a measure should have
TYPES_ASKED = 300            # kept measure pairs of the sample also asked the measure's types, in expectation
PARAGRAPH_CHARS = 4000       # most of a paragraph a grader is shown, centred on the sentence
UNKNOWN_TARGET = 5           # a region with no target of its own (never empty: no unit has pi 0)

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

# The link regions, from the level the publish gives each link (commitment_package_links.level) and,
# for a same-asset link, whether the components are unknown or differ.
LEVEL_REGION = {"strong": "1 strong", "type_and_component": "2 same type, same component", "type": "3 same type",
                "component": "4 same asset, same component"}


def folder(data, seed):
    return where(data, "samples", f"s{seed}")


def path_of(data, seed, kind):
    return os.path.join(folder(data, seed), f"{kind}.jsonl")


def read(data, seed, kind):
    """The rows of one kind of a drawn sample ([] when the file is missing)."""
    p = path_of(data, seed, kind)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# ------------------------------------------------------------------ regions

def _bin(x, edges, names):
    for e, n in zip(edges, names):
        if x < e:
            return n
    return names[-1]


def measure_region(first, ctx, grade, dig):
    """The region of a sentence x measure pair by its first score, digital score (P(2)+P(3)), context score and chat
    grade (None where not asked)."""
    if first < 0.3:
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
    """The region of a link from its published level and component relation."""
    if level in LEVEL_REGION:
        return LEVEL_REGION[level]
    return "5 same asset, component unknown" if relation == "unknown" else "6 same asset, component differs"


# ------------------------------------------------------------------ chances

def _fill_to(pis, want):
    """The factor f with sum(min(1, f * pi)) = want (all 1 when there are no more units than want)."""
    if len(pis) <= want:
        return float("inf")
    lo, hi = 1.0, 1.0
    while sum(min(1.0, hi * p) for p in pis) < want:
        hi *= 2
    for _ in range(60):
        mid = (lo + hi) / 2
        if sum(min(1.0, mid * p) for p in pis) < want:
            lo = mid
        else:
            hi = mid
    return hi


def chances(units, targets, minimum=0, group="", cap=PROJECT_CAP, rounds=4):
    """Set u["pi"] for every unit (a dict with region, project and, when `group` names a key, a group):
    the region's target over its size, raised within a group under `minimum`, scaled down within a project
    over `cap` of the total (never below twice an average project's share, so a population of few projects
    keeps its sample). Returns the groups left under their minimum."""
    size = Counter(u["region"] for u in units)
    for u in units:
        u["pi"] = min(1.0, targets.get(u["region"], UNKNOWN_TARGET) / size[u["region"]])
    short = []
    for _ in range(rounds):
        if minimum and group:
            by = defaultdict(list)
            for u in units:
                if u["region"] not in NOT_RAISED:
                    by[u[group]].append(u)
            for g, us in by.items():
                if sum(u["pi"] for u in us) < minimum:
                    f = _fill_to([u["pi"] for u in us], minimum)
                    for u in us:
                        u["pi"] = min(1.0, f * u["pi"])
        by_p = defaultdict(list)
        for u in units:
            by_p[u["project"]].append(u)
        share = max(cap, 2.0 / len(by_p)) if by_p else cap
        for _ in range(100):                 # scaling a project down lowers the total: repeat until none is over
            total = sum(u["pi"] for u in units)
            over = [(us, sum(u["pi"] for u in us)) for us in by_p.values()]
            over = [(us, e) for us, e in over if e > share * total * (1 + 1e-6)]
            if not over:
                break
            for us, e in over:
                for u in us:
                    u["pi"] *= share * total / e
    if minimum and group:
        e = Counter()
        for u in units:
            if u["region"] not in NOT_RAISED:
                e[u[group]] += u["pi"]
        short = sorted(g for g, v in e.items() if v < minimum - 0.5)
    return short


def drawn(units, seed, kind):
    """The units the seed draws (hash below pi), each with its set (an independent hash)."""
    out = []
    for u in units:
        if uniform(seed, f"{kind}\t{u['key']}") < u["pi"]:
            out.append(dict(u, set="tuning" if uniform(seed, f"set\t{kind}\t{u['key']}") < TUNING else "holdout",
                            weight=1.0 / u["pi"]))
    return out


def expected_lines(kind, units, short=()):
    """The expected count per region (size, chance, expected), and the total."""
    by = defaultdict(list)
    for u in units:
        by[u["region"]].append(u["pi"])
    lines = [f"{kind}: {len(units):,} unit(s) in the population, {sum(u['pi'] for u in units):,.0f} expected "
             f"in the sample"]
    for r in sorted(by):
        ps = by[r]
        lines.append(f"  {r:<36} {len(ps):>9,} units  pi {min(ps):.5f}-{max(ps):.5f}  expected {sum(ps):7.1f}")
    if short:
        lines.append(f"  under the minimum of {MEASURE_MIN} after the project cap: {', '.join(short)}")
    return lines


# ------------------------------------------------------------------ populations

def _f(x):
    return None if x is None else float(x)


def _cluster(project_ids):
    ids = sorted(p for p in (project_ids or []) if p)
    return (ids[0] if ids else ""), ids


def published(conn):
    """The published rows the populations are read from."""
    s = db.SCHEMA
    need = ("measure_findings", "unit_assets", "commitment_package_links")
    missing = [t for t in need if not db.exists(conn, f"{s}.{t}")]
    if missing:
        raise SystemExit(f"check sample: {s} has no {', '.join(missing)}; publish first")
    mf = db.rows(conn, f"SELECT label_set, label_id, unit_id, project_ids, score_first, score_context, second_grade, "
                       f"digital_p, is_committed, is_digital, component_number "
                       f"FROM {s}.measure_findings")
    ua = db.rows(conn, f"SELECT unit_id, asset_rank, asset_id, subtype_id, asset_level, own_best_probability, "
                       f"second_look_asset_id, project_ids FROM {s}.unit_assets")
    links = db.rows(conn, f"SELECT project_id, label_set, unit_id, package_id, strength, shared_asset_ids, strong_p, "
                          f"level, level_rank, same_type, component_relation, sentence_component, package_component, "
                          f"package_cancelled FROM {s}.commitment_package_links")
    return mf, ua, links


def commitments_of(conn):
    """{(label_set, unit_id): [(commitment_id, commitment_key)]} of the published commitments, {} before any."""
    s = db.SCHEMA
    if not (db.exists(conn, f"{s}.commitment_members") and db.exists(conn, f"{s}.commitments")):
        return {}
    out = defaultdict(list)
    for lset, uid, cid, key in db.rows(conn, f"SELECT m.label_set, m.unit_id, m.commitment_id, c.commitment_key "
                                             f"FROM {s}.commitment_members m JOIN {s}.commitments c USING "
                                             f"(commitment_id) ORDER BY 1, 2, 3"):
        out[(lset, uid)].append((cid, key))
    return out


def measure_units(mf, type_scores):
    out = []
    for lset, lid, uid, pids, first, ctx, grade, dig, committed, digital, comp in mf:
        project, ids = _cluster(pids)
        first = _f(first) or 0.0
        out.append({"key": f"{lset}|{uid}", "label_set": lset, "label_id": lid, "unit_id": uid,
                    "project": project, "project_ids": ids, "group": lset,
                    "score_first": first, "score_context": _f(ctx), "second_grade": _f(grade),
                    "digital_p": _f(dig), "is_committed": bool(committed), "is_digital": bool(digital),
                    "kept": bool(committed) and bool(digital),
                    "type_scores": type_scores.get((lset, uid), {}),
                    "region": measure_region(first, _f(ctx), _f(grade), _f(dig))})
    return out


class Population:
    """The measure pairs as columns, not one dict a pair: at three million pairs a dict each is over
    the memory a job may use. Strings that repeat (measure, label, region, project) are held once;
    region, group and project are integer codes. row(i) builds the same dict measure_units builds,
    for a drawn pair only."""

    def __init__(self):
        self.lsets, self.lids, self.uids, self.pids = [], [], [], []
        self.first, self.ctx, self.grade, self.dig = (array("d"), array("d"), array("d"), array("d"))
        self.committed, self.digital = array("b"), array("b")
        self.region, self.group, self.project = array("l"), array("l"), array("l")
        self.codes = {"region": {}, "group": {}, "project": {}}
        self._names, self._tuples = {}, {}
        self.pi = None
        self.type_scores = {}

    def _name(self, s):
        return self._names.setdefault(s, s)

    def _code(self, kind, value):
        c = self.codes[kind]
        return c.setdefault(value, len(c))

    def add(self, lset, lid, uid, pids, first, ctx, grade, dig, committed, digital):
        project, ids = _cluster(pids)
        ids = tuple(ids)
        first = _f(first) or 0.0
        ctx, grade, dig = _f(ctx), _f(grade), _f(dig)
        self.lsets.append(self._name(lset))
        self.lids.append(self._name(lid))
        self.uids.append(uid)
        self.pids.append(self._tuples.setdefault(ids, ids))
        nan = float("nan")
        self.first.append(first)
        self.ctx.append(nan if ctx is None else ctx)
        self.grade.append(nan if grade is None else grade)
        self.dig.append(nan if dig is None else dig)
        self.committed.append(bool(committed))
        self.digital.append(bool(digital))
        self.region.append(self._code("region", measure_region(first, ctx, grade, dig)))
        self.group.append(self._code("group", self._name(lset)))
        self.project.append(self._code("project", self._name(project)))

    def __len__(self):
        return len(self.uids)

    def keep(self, mask):
        """Only the pairs where mask holds (the codes are kept as they are)."""
        idx = [i for i, m in enumerate(mask) if m]
        for name in ("lsets", "lids", "uids", "pids"):
            col = getattr(self, name)
            setattr(self, name, [col[i] for i in idx])
        for name in ("first", "ctx", "grade", "dig", "committed", "digital", "region", "group", "project"):
            col = getattr(self, name)
            setattr(self, name, array(col.typecode, (col[i] for i in idx)))

    def key(self, i):
        return f"{self.lsets[i]}|{self.uids[i]}"

    def kept(self, i):
        return bool(self.committed[i]) and bool(self.digital[i])

    def regions(self):
        names = {c: r for r, c in self.codes["region"].items()}
        return [names[c] for c in range(len(names))]

    def row(self, i):
        """The dict measure_units builds for pair i, with its chance."""
        f = lambda col: None if col[i] != col[i] else col[i]          # nan is None
        lset, uid = self.lsets[i], self.uids[i]
        return {"key": self.key(i), "label_set": lset, "label_id": self.lids[i], "unit_id": uid,
                "project": self.pids[i][0] if self.pids[i] else "", "project_ids": list(self.pids[i]),
                "group": lset, "score_first": self.first[i], "score_context": f(self.ctx),
                "second_grade": f(self.grade), "digital_p": f(self.dig),
                "is_committed": bool(self.committed[i]), "is_digital": bool(self.digital[i]),
                "kept": self.kept(i), "type_scores": self.type_scores.get((lset, uid), {}),
                "region": self.regions()[self.region[i]], "pi": float(self.pi[i])}


def chances_columns(pop, targets, minimum=0, cap=PROJECT_CAP, rounds=4):
    """chances() over a Population: the same rules (region target over size, a group under `minimum`
    raised, a project over `cap` scaled down), on numpy columns. Sets pop.pi; returns the groups left
    under their minimum."""
    import numpy
    region = numpy.asarray(pop.region, dtype=numpy.int64)
    group = numpy.asarray(pop.group, dtype=numpy.int64)
    project = numpy.asarray(pop.project, dtype=numpy.int64)
    names = pop.regions()
    size = numpy.bincount(region, minlength=len(names)).astype(float)
    target = numpy.array([targets.get(r, UNKNOWN_TARGET) for r in names], dtype=float)
    pi = numpy.minimum(1.0, target[region] / numpy.maximum(size[region], 1))
    raisable = ~numpy.isin(region, [i for i, r in enumerate(names) if r in NOT_RAISED])
    groups = numpy.unique(group[raisable]) if minimum else []
    n_projects = len(numpy.unique(project))
    share = max(cap, 2.0 / n_projects) if n_projects else cap
    for _ in range(rounds):
        for g in groups:
            sel = raisable & (group == g)
            ps = pi[sel]
            if ps.sum() < minimum:
                f = _fill_to_array(ps, minimum)
                pi[sel] = numpy.minimum(1.0, f * ps)
        for _ in range(100):
            total = pi.sum()
            e = numpy.bincount(project, weights=pi, minlength=project.max() + 1 if len(project) else 0)
            over = e > share * total * (1 + 1e-6)
            if not over.any():
                break
            factor = numpy.ones_like(e)
            factor[over] = share * total / e[over]
            pi = pi * factor[project]
    pop.pi = pi
    short = []
    if minimum:
        e = numpy.bincount(group[raisable], weights=pi[raisable], minlength=len(pop.codes["group"]))
        names_g = {c: g for g, c in pop.codes["group"].items()}
        short = sorted(names_g[c] for c in numpy.unique(group[raisable]) if e[c] < minimum - 0.5)
    return short


def _fill_to_array(pis, want):
    """_fill_to on a numpy array."""
    import numpy
    if len(pis) <= want:
        return float("inf")
    lo, hi = 1.0, 1.0
    while numpy.minimum(1.0, hi * pis).sum() < want:
        hi *= 2
    for _ in range(60):
        mid = (lo + hi) / 2
        if numpy.minimum(1.0, mid * pis).sum() < want:
            lo = mid
        else:
            hi = mid
    return hi


def drawn_columns(pop, seed, kind="measure"):
    """drawn() over a Population: the rows the seed draws, each the dict of row(i) with its set and
    weight. Only the drawn pairs become dicts."""
    out = []
    for i in range(len(pop)):
        key = pop.key(i)
        if uniform(seed, f"{kind}\t{key}") < pop.pi[i]:
            u = pop.row(i)
            out.append(dict(u, set="tuning" if uniform(seed, f"set\t{kind}\t{key}") < TUNING else "holdout",
                            weight=1.0 / u["pi"]))
    return out


def expected_lines_columns(kind, pop, short=()):
    """expected_lines() over a Population."""
    import numpy
    region = numpy.asarray(pop.region, dtype=numpy.int64)
    names = pop.regions()
    lines = [f"{kind}: {len(pop):,} unit(s) in the population, {pop.pi.sum():,.0f} expected in the sample"]
    for c in sorted(range(len(names)), key=lambda c: names[c]):
        ps = pop.pi[region == c]
        if len(ps):
            lines.append(f"  {names[c]:<36} {len(ps):>9,} units  pi {ps.min():.5f}-{ps.max():.5f}  "
                         f"expected {ps.sum():7.1f}")
    if short:
        lines.append(f"  under the minimum of {MEASURE_MIN} after the project cap: {', '.join(short)}")
    return lines


def measure_population(conn):
    """(Population of every published sentence x measure, [(label_set, unit_id, project_ids)] of the kept
    ones), read through a server-side cursor so the table is never all in memory at once."""
    pop, kept = Population(), []
    with conn.cursor(name="sample_measure_findings") as cur:
        cur.itersize = 20000
        cur.execute(f"SELECT label_set, label_id, unit_id, project_ids, score_first, score_context, "
                    f"second_grade, digital_p, is_committed, is_digital FROM {db.SCHEMA}.measure_findings")
        for lset, lid, uid, pids, first, ctx, grade, dig, committed, digital in cur:
            pop.add(lset, lid, uid, pids, first, ctx, grade, dig, committed, digital)
            if committed and digital:
                kept.append((pop.lsets[-1], uid, list(pids or [])))
    return pop, kept


def asset_units(mf, ua, own_scores):
    """Every kept sentence (is_committed and is_digital for some measure) with its published asset level,
    assets and types, its first-pass asset probabilities (`own_scores`, asset_map.asset_map) and the second
    look's assets."""
    kept = {}
    for lset, lid, uid, pids, *_rest in mf:
        committed, digital = _rest[4], _rest[5]
        if committed and digital:
            kept.setdefault(uid, pids)
    rows = defaultdict(list)
    for r in ua:
        rows[r[0]].append(r)
    out = []
    for uid, pids in sorted(kept.items()):
        rs = sorted(rows.get(uid, []), key=lambda r: r[1] or 0)
        level = rs[0][4] if rs else "none"
        assets = [(r[2], r[3] or "") for r in rs if r[2]]
        best = _f(rs[0][5]) if rs else None
        second = [a for a in ((rs[0][6] or "") if rs else "").split("|") if a]
        unspecified = any(st == "unspecified" for _, st in assets)
        project, ids = _cluster(pids)
        out.append({"key": uid, "unit_id": uid, "project": project, "project_ids": ids, "level": level,
                    "assets": assets, "own_best_probability": best, "own_scores": own_scores.get(uid, {}),
                    "second_look_assets": second, "unspecified": unspecified,
                    "region": f"{level}|{asset_band(best)}" + ("|unspecified" if unspecified else "")})
    return out


def asset_targets(units):
    """The asset targets, each (level, band) cell's split equally over its typed and unspecified parts."""
    parts = defaultdict(set)
    for u in units:
        parts[u["region"].split("|unspecified")[0]].add(u["region"])
    out = {}
    for cell, regions in parts.items():
        t = TARGETS["asset"].get(cell, UNKNOWN_TARGET)
        for r in regions:
            out[r] = t / len(regions)
    return out


def link_units(links, packages, commitments=None):
    """Every kept sentence x package linked, at the best level of its links (one per measure), read as
    published: level, same asset type, component relation, the package's cancelled flag, and the
    commitments the sentence belongs to under the link's measure."""
    commitments = commitments or {}
    pairs = defaultdict(list)
    for pid_, lset, uid, pkg, strength, shared, sp, level, rank, same, rel, sc, pc, cancelled in links:
        pairs[(uid, pkg)].append({"label_set": lset, "strength": strength, "shared": list(shared or []),
                                  "strong_p": _f(sp), "project": pid_, "level": level, "rank": rank or 9,
                                  "same_type": bool(same), "relation": rel, "sc": sc or "", "pc": pc or "",
                                  "cancelled": bool(cancelled)})
    out = []
    for (uid, pkg), rs in sorted(pairs.items()):
        p = packages.get(pkg, {})
        best = min(rs, key=lambda r: (r["rank"], -(r["strong_p"] or 0), r["label_set"]))
        out.append({"key": f"{uid}|{pkg}", "unit_id": uid, "package_id": pkg, "label_set": best["label_set"],
                    "label_sets": sorted({r["label_set"] for r in rs}), "project": best["project"],
                    "project_ids": [best["project"]], "strong": best["level"] == "strong",
                    "strong_p": max((r["strong_p"] for r in rs if r["strong_p"] is not None), default=None),
                    "shared_asset_ids": sorted({a for r in rs for a in r["shared"]}), "level": best["level"],
                    "same_type": best["same_type"], "sentence_component": best["sc"],
                    "package_component": best["pc"], "component_relation": best["relation"],
                    "commitment_ids": [c for c, _ in commitments.get((best["label_set"], uid), [])],
                    "commitment_keys": sorted({k for _, k in commitments.get((best["label_set"], uid), [])}),
                    "status": p.get("status", ""), "cancelled": best["cancelled"],
                    "region": link_region(best["level"], best["relation"])})
    return out


def package_measure_units(conn, mf, packages, seed):
    """Every scored package x measure by its score, and the packages never asked the question (no
    package_measure score for any measure), each paired with the kept measures of its project that its
    description matches a word pattern of, else with one of them chosen by the seed."""
    has = links.package_asset_sets(conn)
    scored = defaultdict(dict)
    for lset, _, pkg, score, *_ in scores.scores(conn, "package_measure"):
        scored[pkg][lset] = float(score)
    out = []
    for pkg, by in scored.items():
        project = packages.get(pkg, {}).get("project_id", "")
        for lset, sc in by.items():
            out.append({"key": f"{lset}|{pkg}", "label_set": lset, "package_id": pkg, "project": project,
                        "project_ids": [project], "score": sc, "has_asset": bool(has.get(pkg)),
                        "region": score_region(sc)})
    kept = defaultdict(set)
    for lset, lid, uid, pids, *_rest in mf:
        if _rest[4] and _rest[5]:
            for p in pids or []:
                kept[p].add(lset)
    pats = {n: labels.load_patterns(n) for n in sorted({m for v in kept.values() for m in v})}
    for pkg, p in sorted(packages.items()):
        if pkg in scored or not kept.get(p["project_id"]):
            continue
        measures = sorted(kept[p["project_id"]])
        hit = [m for m in measures if any(x["regex"].search(p["description"]) for x in pats.get(m, []))]
        chosen = hit or [measures[int(uniform(seed, f"measure\t{pkg}") * len(measures))]]
        for lset in chosen:
            out.append({"key": f"{lset}|{pkg}", "label_set": lset, "package_id": pkg, "project": p["project_id"],
                        "project_ids": [p["project_id"]], "score": None, "has_asset": bool(has.get(pkg)),
                        "region": "never asked|" + ("pattern match" if hit else "no match")})
    return out


def load_packages(data):
    """{package_id: the plan row's fields the graders read} of the non-placeholder packages
    of included projects with a description."""
    included = included_projects()
    out = {}
    for r in files.read_csv(where(data, "procurement", "packages.csv")):
        text = " ".join((r.get("description_clean") or r.get("description") or "").split())
        if r["project_id"] not in included or (r.get("is_placeholder") or "").lower() == "true" or not text:
            continue
        out[r["package_id"]] = {
            "project_id": r["project_id"], "description": text, "category": (r.get("category") or "").strip(),
            "method": (r.get("method") or "").strip(), "amount": (r.get("estimated_amount") or "").strip(),
            "status": (r.get("status") or "").strip(), "component_number": (r.get("component_number") or "").strip(),
            "component": " ".join(f"{r.get('component_number') or ''} {r.get('component') or ''}".split())}
    return out


# ------------------------------------------------------------------ text

def mark(paragraph, sentence):
    """The paragraph with the sentence marked >>> <<< (the trial ruler's mark), cut to PARAGRAPH_CHARS
    around the sentence."""
    p, s = paragraph or "", sentence or ""
    i = p.find(s)
    if i < 0:
        s2, p2 = re.sub(r"\s+", " ", s), re.sub(r"\s+", " ", p)
        i = p2.find(s2)
        if i >= 0:
            p, s = p2, s2
    if i < 0:
        return p[:PARAGRAPH_CHARS] + "\n>>> " + s + " <<<"
    lo, hi = window(len(p), i, i + len(s), PARAGRAPH_CHARS)
    return p[lo:i] + ">>> " + s + " <<<" + p[i + len(s):hi]


def sentence_text(corpus, uid):
    """The fields a grader is shown of a sentence."""
    text = corpus.texts[uid]
    parts = text.split("\n")
    body, lead = parts[-1], "\n".join(parts[:-1])
    r = corpus.row(uid)
    return {"sentence": body, "lead_in": lead,
            "section": corpus.paras.get(r["paragraph_id"], {}).get("section_title", ""),
            "component": corpus.component(uid),
            "paragraph": mark(corpus.paragraph_text(r["paragraph_id"]), body)}


# ------------------------------------------------------------------ the draw

def draw(conn, data, seed, corpus=None, log=print, dry_run=False):
    """Draw the sample for a seed (refuses a seed already drawn) or, with dry_run, print the expected counts
    per region only. Returns {kind: drawn rows}."""
    out_dir = folder(data, seed)
    if os.path.exists(os.path.join(out_dir, "sample.json")) and not dry_run:
        raise SystemExit(f"check sample: {out_dir} is drawn and may be graded; use another --seed")
    # The corpus first: building it is the largest moment of memory, and it settles before the
    # populations are read. The measure population is read as columns (Population), not a dict a pair.
    from wbg_portfolio.decide.corpus import Corpus
    corpus = corpus or Corpus(data)
    log("check sample: corpus read")
    pop, kept = measure_population(conn)
    log(f"check sample: {len(pop):,} sentence x measure pair(s) read, {len(kept):,} kept")
    # The kept pairs in the shape the other populations read (label_set, label_id, unit_id, project_ids,
    # four scores, is_committed, is_digital, component): only kept pairs are read from it.
    mf = [(lset, None, uid, pids, None, None, None, None, True, True, None) for lset, uid, pids in kept]
    kept_units = {uid for _, uid, _ in kept}
    s_ = db.SCHEMA
    need = ("measure_findings", "unit_assets", "commitment_package_links")
    missing = [t for t in need if not db.exists(conn, f"{s_}.{t}")]
    if missing:
        raise SystemExit(f"check sample: {s_} has no {', '.join(missing)}; publish first")
    ua = db.rows(conn, f"SELECT unit_id, asset_rank, asset_id, subtype_id, asset_level, own_best_probability, "
                       f"second_look_asset_id, project_ids FROM {s_}.unit_assets WHERE unit_id = ANY(%s)",
                 (sorted(kept_units),))
    links = db.rows(conn, f"SELECT project_id, label_set, unit_id, package_id, strength, shared_asset_ids, strong_p, "
                          f"level, level_rank, same_type, component_relation, sentence_component, package_component, "
                          f"package_cancelled FROM {s_}.commitment_package_links")
    # the type and asset probabilities as publish reads them (through a fitted layer when one is on)
    type_scores = {}
    for name in sorted(set(pop.lsets)):
        for uid, probs in types.types_of(conn, corpus, name).items():
            type_scores[(name, uid)] = dict(probs)
    pop.type_scores = type_scores
    own = asset_map.asset_map(conn, corpus, only=kept_units)
    packages = load_packages(data)
    units = {"asset": asset_units(mf, ua, own),
             "package_measure": package_measure_units(conn, mf, packages, seed),
             "link": link_units(links, packages, commitments_of(conn))}
    # A unit that cannot be shown to a grader (its sentence is not in this data folder's corpus, or its
    # package not in the package list) is left out of the population before the chances are set, so every
    # drawn unit is graded and the weighted totals are of the population that can be graded, not short
    # of it; how many were left out is reported and kept in the manifest.
    left_out = {}
    n = len(pop)
    pop.keep([u in corpus.texts for u in pop.uids])
    left_out["measure"] = n - len(pop)
    for kind in KINDS:
        if kind == "measure":
            continue
        ok = [u for u in units[kind]
              if (kind not in ("measure", "asset", "link") or u["unit_id"] in corpus.texts)
              and (kind not in ("package_measure", "link") or u["package_id"] in packages)]
        left_out[kind] = len(units[kind]) - len(ok)
        units[kind] = ok
    lines, short = [], {}
    for kind in KINDS:
        if left_out[kind]:
            lines.append(f"{kind}: {left_out[kind]:,} unit(s) left out of the population before the draw: not in the "
                         f"corpus or the package list of this data folder")
        if kind == "measure":
            short[kind] = chances_columns(pop, TARGETS["measure"], minimum=MEASURE_MIN)
            lines += expected_lines_columns(kind, pop, short[kind])
            continue
        targets = asset_targets(units[kind]) if kind == "asset" else TARGETS[kind]
        short[kind] = chances(units[kind], targets)
        lines += expected_lines(kind, units[kind], short[kind])
    kept_e = float(sum(pop.pi[i] for i in range(len(pop)) if pop.kept(i)
                       and (pop.lsets[i], pop.uids[i]) in type_scores))
    q_types = min(1.0, TYPES_ASKED / kept_e) if kept_e else 0.0
    lines.append(f"types: about {min(TYPES_ASKED, kept_e):,.0f} kept measure pair(s) of the sample also asked "
                 f"their measure's types (chance {q_types:.3f} each)")
    for line in lines:
        log(line)
    if dry_run:
        log("check sample: --dry-run: nothing drawn or written")
        return {}
    rows = {}
    for kind in KINDS:
        got = []
        for u in (drawn_columns(pop, seed) if kind == "measure" else drawn(units[kind], seed, kind)):
            u = dict(u, kind=kind)
            u.pop("group", None)
            if kind in ("measure", "asset", "link"):
                u.update(sentence_text(corpus, u["unit_id"]))
            if kind in ("package_measure", "link"):
                p = packages[u["package_id"]]
                u.update(package=p["description"], category=p["category"], method=p["method"], amount=p["amount"],
                         package_component=p["component"], status=p["status"])
            if kind == "measure":
                u["ask_types"] = bool(u["kept"] and u["type_scores"]
                                      and uniform(seed, f"types\t{u['key']}") < q_types)
                u["types_pi"] = u["pi"] * q_types if u["ask_types"] else None
            got.append(u)
        rows[kind] = got
    for kind in KINDS:
        files.write_atomic(path_of(data, seed, kind),
                            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows[kind]))
        sets = Counter(r["set"] for r in rows[kind])
        log(f"check sample: {kind}: {len(rows[kind]):,} drawn ({sets['tuning']:,} tuning, {sets['holdout']:,} "
            f"holdout) -> {path_of(data, seed, kind)}")
    manifest = {"seed": seed, "schema": db.SCHEMA, "store": db.STORE,
                "drawn": {k: len(v) for k, v in rows.items()},
                "expected": dict({k: round(sum(u["pi"] for u in units[k]), 1) for k in units},
                                 measure=round(float(pop.pi.sum()), 1)),
                "population": dict({k: len(units[k]) for k in units}, measure=len(pop)),
                "left_out_before_draw": left_out,
                "types_chance": q_types,
                "short_of_minimum": short["measure"]}
    files.write_atomic(os.path.join(out_dir, "sample.json"), json.dumps(manifest, indent=1, sort_keys=True))
    return rows
