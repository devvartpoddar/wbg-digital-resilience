"""An instrument filter on packages reads the links' own instrument instead of building every commitment's
profile (2026-12-02: that made the Overview's instrument filter take 9 to 11 s). It must give the same
packages, columns and order as the full path."""
import pandas as pd
import pytest

import demo_seed
from test_app import _q
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


@pytest.mark.parametrize("instrument", ["investment", "policy"])
@pytest.mark.parametrize("linked_only", [True, False])
def test_instrument_alone_matches_the_full_path(demo, instrument, linked_only):
    q = _q(demo)
    every = [r[0] for r in db.rows(demo, f"SELECT DISTINCT type_id FROM {db.SCHEMA}.measure_types")]
    every.append(lists.NO_TYPE)
    for family in [None] + sorted({f for (f,) in db.rows(demo, f"SELECT DISTINCT family FROM {db.SCHEMA}.labels "
                                                               "WHERE family IS NOT NULL")}):
        for status in (None, "Coming up"):
            extra = {"status": status} if status else {}
            fast = lists._packages(q, family, linked_only, {"instrument": instrument, **extra})
            # a type filter that every commitment meets forces the full path: the commitments' reading
            full = lists._packages(q, family, linked_only, {"instrument": instrument, "type": every, **extra})
            pd.testing.assert_frame_equal(fast.reset_index(drop=True), full.reset_index(drop=True))
    both = lists._packages(q, None, linked_only, {})
    some = lists._packages(q, None, linked_only, {"instrument": instrument})
    assert 0 < len(some) <= len(both)
