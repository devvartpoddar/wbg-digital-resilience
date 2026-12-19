"""The chances and the draw by them (src/wbg_portfolio/evaluate/chances.py). Everything here is invented.

The measure population as columns gives the same chances and the same draw as one dict a pair."""
import random
from collections import Counter

import numpy
import pytest

from wbg_portfolio.evaluate import chances, estimates, populations, regions


def population(n_projects=60, seed=0):
    """Measure pairs over 8 measures and n_projects projects, with scores spread like the real ones:
    many low first scores, fewer in the band, some near certain."""
    rng = random.Random(seed)
    out = []
    for i in range(30000):
        m = "rare" if i % 1000 == 0 else f"m{i % 8}"
        first = rng.choice([rng.random() * 0.3] * 6 + [0.3 + rng.random() * 0.2] * 2 + [0.5 + rng.random() * 0.35] * 3
                           + [0.85 + rng.random() * 0.15] * 2)
        ctx = rng.random() if first >= 0.5 else None
        grade = rng.randint(0, 3) if first >= 0.5 else None
        dig = rng.random() if first >= 0.5 else None
        proj = "BIG" if i % 7 == 0 else f"P{rng.randrange(n_projects)}"
        out.append({"key": f"{m}|u{i}", "group": m, "project": proj,
                    "region": regions.measure_region(first, ctx, grade, dig), "first": first})
    return out


def give_chances(units):
    """Set pi on dict units by the one rule (chances.inclusion), with the measure minimum; the groups left short."""
    region, names = chances._codes([u["region"] for u in units])
    group, gnames = chances._codes([u["group"] for u in units])
    project, _ = chances._codes([u["project"] for u in units])
    pi, short = chances.inclusion(region, names, group, project, regions.TARGETS["measure"], chances.MEASURE_MIN)
    for u, p in zip(units, pi):
        u["pi"] = float(p)
    return [gnames[c] for c in short]


def test_pi_is_between_zero_and_one_the_minimum_and_the_cap_hold():
    units = population()
    short = give_chances(units)
    assert all(0 < u["pi"] <= 1 for u in units)
    total = sum(u["pi"] for u in units)
    by_p = Counter()
    for u in units:
        by_p[u["project"]] += u["pi"]
    assert max(by_p.values()) <= chances.PROJECT_CAP * total * 1.0001
    by_m = Counter()
    n_m = Counter()
    for u in units:
        if u["region"] not in regions.NOT_RAISED:
            by_m[u["group"]] += u["pi"]
            n_m[u["group"]] += 1
    for m, e in by_m.items():
        assert e >= chances.MEASURE_MIN - 0.5 or m in short or n_m[m] < chances.MEASURE_MIN
    assert "rare" in by_m and by_m["rare"] == pytest.approx(min(n_m["rare"], 25), abs=1)


def test_the_draw_is_deterministic_and_matches_the_expected_count():
    units = population()
    give_chances(units)
    a = chances.drawn(units, 7, "measure")
    b = chances.drawn(units, 7, "measure")
    assert [u["key"] for u in a] == [u["key"] for u in b]
    assert [u["key"] for u in chances.drawn(units, 8, "measure")] != [u["key"] for u in a]
    e = sum(u["pi"] for u in units)
    sd = sum(u["pi"] * (1 - u["pi"]) for u in units) ** 0.5
    for seed in range(5):
        assert abs(len(chances.drawn(units, seed, "measure")) - e) < 4 * sd
    # per region too
    by = Counter(u["region"] for u in a)
    for r in set(u["region"] for u in units):
        er = sum(u["pi"] for u in units if u["region"] == r)
        sr = sum(u["pi"] * (1 - u["pi"]) for u in units if u["region"] == r) ** 0.5
        assert abs(by[r] - er) <= 4 * sr + 1


def test_the_tuning_split_is_independent_of_inclusion():
    units = population()
    give_chances(units)
    got = [u for s in range(6) for u in chances.drawn(units, s, "measure")]
    share = sum(u["set"] == "tuning" for u in got) / len(got)
    assert abs(share - chances.TUNING) < 0.03
    hi = [u for u in got if u["pi"] >= 0.05]
    lo = [u for u in got if u["pi"] < 0.05]
    assert abs(sum(u["set"] == "tuning" for u in hi) / len(hi) - sum(u["set"] == "tuning" for u in lo) / len(lo)) < 0.06


def test_horvitz_thompson_recovers_known_rates_over_many_seeds():
    units = population()
    give_chances(units)
    rng = random.Random(3)
    for u in units:                                  # the truth: right more often at higher first scores
        u["right"] = rng.random() < (0.05 + 0.9 * u["first"])
        u["kept"] = u["first"] >= 0.7
    true_p = sum(u["right"] and u["kept"] for u in units) / sum(u["kept"] for u in units)
    true_total = sum(u["right"] for u in units)
    est_p, est_total = [], []
    for s in range(150):
        d = chances.drawn(units, s, "measure")
        f = estimates.Frame(d)
        kept = f.col(lambda r: r["kept"])
        right = f.col(lambda r: r["right"])
        est_p.append(f.ratio(kept * right, kept))
        est_total.append(float(f.w @ right))
    assert numpy.mean(est_p) == pytest.approx(true_p, abs=0.01)
    assert numpy.mean(est_total) == pytest.approx(true_total, rel=0.03)
    lo, hi = estimates.Frame(chances.drawn(units, 1, "measure")).boot(
        *(lambda f: (f.col(lambda r: r["kept"]) * f.col(lambda r: r["right"]), f.col(lambda r: r["kept"])))(
            estimates.Frame(chances.drawn(units, 1, "measure"))))
    assert lo <= hi


def findings(n=20000, seed=4):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        m = "rare" if i % 997 == 0 else f"m{i % 8}"
        first = rng.choice([rng.random() * 0.3] * 6 + [0.3 + rng.random() * 0.2] * 2
                           + [0.5 + rng.random() * 0.35] * 3 + [0.85 + rng.random() * 0.15] * 2)
        band = first >= 0.5
        ctx = rng.random() if band and rng.random() < 0.9 else None
        grade = rng.randint(0, 3) if band and rng.random() < 0.9 else None
        dig = rng.random() if band and rng.random() < 0.95 else None
        pids = ["BIG"] if i % 7 == 0 else sorted({f"P{rng.randrange(60)}" for _ in range(rng.randint(0, 2))})
        committed = band and rng.random() < 0.5
        out.append((m, f"{m}_l", f"u{i}", pids, first, ctx, grade, dig, committed, committed and dig is not None
                    and dig >= 0.5, None))
    return out


def both():
    """The same pairs as dict units (what the other kinds are drawn from) and as a Population."""
    mf = findings()
    pop = populations.Population()
    for r in mf:
        pop.add(*r[:10])
    units = []
    for lset, _, uid, pids, first, ctx, grade, dig, committed, digital, _ in mf:
        project, ids = populations._cluster(pids)
        units.append({"key": f"{lset}|{uid}", "label_set": lset, "unit_id": uid, "project": project,
                      "project_ids": ids, "group": lset,
                      "region": regions.measure_region(first, ctx, grade, dig)})
    return units, pop


def test_columns_give_the_same_chances():
    units, pop = both()
    short = give_chances(units)
    short_c = chances.chances_columns(pop, regions.TARGETS["measure"], minimum=chances.MEASURE_MIN)
    assert short == short_c
    assert [u["pi"] for u in units] == pytest.approx(list(pop.pi), rel=1e-9, abs=1e-12)


def test_columns_give_the_same_draw_and_rows():
    units, pop = both()
    give_chances(units)
    chances.chances_columns(pop, regions.TARGETS["measure"], minimum=chances.MEASURE_MIN)
    for seed in (1, 5):
        a = chances.drawn(units, seed, "measure")
        b = chances.drawn_columns(pop, seed)
        assert [u["key"] for u in a] == [u["key"] for u in b]
        for x, y in zip(a, b):
            assert x["set"] == y["set"]
            assert x["pi"] == pytest.approx(y["pi"], rel=1e-9) and x["weight"] == pytest.approx(y["weight"], rel=1e-9)


def test_keep_drops_pairs_and_the_lines_add_up():
    _, pop = both()
    n = len(pop)
    pop.keep([i % 3 != 0 for i in range(n)])
    assert len(pop) == n - len(range(0, n, 3))
    chances.chances_columns(pop, regions.TARGETS["measure"], minimum=chances.MEASURE_MIN)
    lines = chances.expected_lines_columns("measure", pop)
    assert lines[0].startswith(f"measure: {len(pop):,} unit(s)")


def test_a_region_with_no_target_stops_the_draw_instead_of_taking_a_made_up_one():
    units = [{"region": "a region nobody gave a target", "project": "P"}]
    with pytest.raises(SystemExit, match="no target"):
        chances.chances(units, regions.TARGETS["measure"])
