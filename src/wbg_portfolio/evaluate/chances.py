"""The chances of the evaluation sample's units and the draw by them (docs/method/evaluation.md): a unit's chance
pi is its region's target over the region's size (at most 1); a measure under its minimum is raised to it and
a project over the cap of a kind's total is scaled down. A unit is in the sample when a hash of the seed, the
kind and its key is below pi; a second hash puts it in the tuning set or the holdout set.

The measure pairs are read as columns (populations.Population) and the other kinds as dict units; each has its
own functions here (chances / chances_columns, drawn / drawn_columns, expected_lines / expected_lines_columns)
over the one rule, inclusion().
"""
from collections import defaultdict

from wbg_portfolio.evaluate.hashing import uniform
from wbg_portfolio.evaluate.regions import NOT_RAISED
from wbg_portfolio.shared import control_panel

TUNING = float(control_panel.require("evaluation.tuning_share"))         # the rest is the holdout set
PROJECT_CAP = float(control_panel.require("evaluation.project_cap"))     # of a kind's expected count
MEASURE_MIN = int(control_panel.require("evaluation.measure_min"))       # expected measure pairs a measure should have


def _fill_to(pis, want):
    """The factor f with sum(min(1, f * pi)) = want (all 1 when there are no more units than want)."""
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


def inclusion(region, names, group, project, targets, minimum=0, cap=PROJECT_CAP, rounds=4):
    """The one rule for every kind's chances, on integer codes (region indexes `names`): (pi, short). A unit's
    pi is its region's target over the region's size (at most 1); the units of a group whose expected count is
    under `minimum` are raised to it; a project over `cap` of the total is scaled down (never below twice an
    average project's share, so a population of few projects keeps its sample). short lists the group codes
    left under their minimum."""
    import numpy
    region, group, project = (numpy.asarray(x, dtype=numpy.int64) for x in (region, group, project))
    size = numpy.bincount(region, minlength=len(names)).astype(float)
    unknown = [r for r in names if r not in targets]
    if unknown:
        raise SystemExit(f"check sample: no target for region(s) {', '.join(map(repr, unknown))}; add them to regions.TARGETS")
    target = numpy.array([targets[r] for r in names], dtype=float)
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
                pi[sel] = numpy.minimum(1.0, _fill_to(ps, minimum) * ps)
        for _ in range(100):                 # scaling a project down lowers the total: repeat until none is over
            total = pi.sum()
            e = numpy.bincount(project, weights=pi, minlength=project.max() + 1 if len(project) else 0)
            over = e > share * total * (1 + 1e-6)
            if not over.any():
                break
            factor = numpy.ones_like(e)
            factor[over] = share * total / e[over]
            pi = pi * factor[project]
    short = []
    if minimum:
        e = numpy.bincount(group[raisable], weights=pi[raisable], minlength=int(group.max()) + 1 if len(group) else 0)
        short = sorted(int(c) for c in numpy.unique(group[raisable]) if e[c] < minimum - 0.5)
    return pi, short


def _codes(values):
    """(integer codes, names) of a list of labels."""
    names = sorted(set(values))
    at = {n: i for i, n in enumerate(names)}
    return [at[v] for v in values], names


def chances(units, targets, cap=PROJECT_CAP):
    """Set u["pi"] for every unit (a dict with region and project), by the rule of inclusion()."""
    region, names = _codes([u["region"] for u in units])
    project, _ = _codes([u["project"] for u in units])
    pi, _ = inclusion(region, names, [0] * len(units), project, targets, cap=cap)
    for u, p in zip(units, pi):
        u["pi"] = float(p)


def drawn(units, seed, kind):
    """The units the seed draws (hash below pi), each with its set (an independent hash)."""
    out = []
    for u in units:
        if uniform(seed, f"{kind}\t{u['key']}") < u["pi"]:
            out.append(dict(u, set="tuning" if uniform(seed, f"set\t{kind}\t{u['key']}") < TUNING else "holdout",
                            weight=1.0 / u["pi"]))
    return out


def expected_lines(kind, units):
    """The expected count per region (size, chance, expected), and the total."""
    by = defaultdict(list)
    for u in units:
        by[u["region"]].append(u["pi"])
    lines = [f"{kind}: {len(units):,} unit(s) in the population, {sum(u['pi'] for u in units):,.0f} expected "
             f"in the sample"]
    for r in sorted(by):
        ps = by[r]
        lines.append(f"  {r:<36} {len(ps):>9,} units  pi {min(ps):.5f}-{max(ps):.5f}  expected {sum(ps):7.1f}")
    return lines


def chances_columns(pop, targets, minimum=0, cap=PROJECT_CAP, rounds=4):
    """inclusion() over a Population. Sets pop.pi; returns the measures (groups) left under their minimum."""
    names_g = {c: g for g, c in pop.codes["group"].items()}
    pop.pi, short = inclusion(pop.region, pop.regions(), pop.group, pop.project, targets, minimum, cap, rounds)
    return sorted(names_g[c] for c in short)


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
