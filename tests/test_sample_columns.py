"""The measure population as columns gives the same chances and the same draw as one dict a pair."""
import random

import pytest

from wbg_portfolio.evaluate import sample as sampling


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
    mf = findings()
    units = sampling.measure_units(mf, {})
    pop = sampling.Population()
    for r in mf:
        pop.add(*r[:10])
    return units, pop


def test_columns_give_the_same_chances():
    units, pop = both()
    short = sampling.chances(units, sampling.TARGETS["measure"], minimum=sampling.MEASURE_MIN, group="group")
    short_c = sampling.chances_columns(pop, sampling.TARGETS["measure"], minimum=sampling.MEASURE_MIN)
    assert short == short_c
    assert [u["pi"] for u in units] == pytest.approx(list(pop.pi), rel=1e-9, abs=1e-12)


def test_columns_give_the_same_draw_and_rows():
    units, pop = both()
    sampling.chances(units, sampling.TARGETS["measure"], minimum=sampling.MEASURE_MIN, group="group")
    sampling.chances_columns(pop, sampling.TARGETS["measure"], minimum=sampling.MEASURE_MIN)
    for seed in (1, 5):
        a = sampling.drawn(units, seed, "measure")
        b = sampling.drawn_columns(pop, seed)
        assert [u["key"] for u in a] == [u["key"] for u in b]
        for x, y in zip(a, b):
            assert set(x) == set(y)
            for k in x:
                if isinstance(x[k], float):
                    assert x[k] == pytest.approx(y[k], rel=1e-9)
                else:
                    assert x[k] == y[k], k


def test_keep_drops_pairs_and_the_lines_add_up():
    _, pop = both()
    n = len(pop)
    pop.keep([i % 3 != 0 for i in range(n)])
    assert len(pop) == n - len(range(0, n, 3))
    sampling.chances_columns(pop, sampling.TARGETS["measure"], minimum=sampling.MEASURE_MIN)
    lines = sampling.expected_lines_columns("measure", pop)
    assert lines[0].startswith(f"measure: {len(pop):,} unit(s)")
