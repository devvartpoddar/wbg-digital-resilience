"""The About page's whole-store counts are counted once at publish (wbg.about_counts) and read from there;
they must equal a live count, and a store without the table still gives them."""
import pytest

from wbg_portfolio.publish import views
from wbg_portfolio.reader import about
from wbg_portfolio.shared import db

import demo_seed
from fixtures import query


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


def _same(a, b):
    assert set(a) == set(b)
    for k in a:
        x, y = a[k], b[k]
        assert (x is None and y is None) or float(x) == float(y), (k, x, y)


def test_the_publish_stores_every_whole_store_group(demo):
    got = dict(db.rows(demo, f"SELECT grp, counts FROM {db.SCHEMA}.about_counts"))
    assert set(got) == set(views.ABOUT_COUNTS)
    assert got["projects"]["cohort"] > 0 and got["measures"]["commitments"] > 0


def test_stored_counts_equal_a_live_count(demo):
    q = query(demo)
    stored = about.about(q)
    demo.execute(f"DROP TABLE {db.SCHEMA}.about_counts")
    live = about.about(q)
    demo.rollback()
    for g in views.ABOUT_COUNTS:
        _same(stored[g], live[g])
    for g in ("labels", "as_of", "settings", "floors", "grades"):
        assert stored[g] == live[g]


def test_the_thresholds_are_the_ones_the_published_data_was_made_with(demo, monkeypatch):
    from wbg_portfolio.shared import control_panel
    published = about.about(query(demo))["floors"]
    moved = dict(control_panel.settings(), **{k: 0.123 for k in about.FLOORS})
    monkeypatch.setattr(control_panel, "settings", lambda: moved)    # the panel edited since the publish
    assert about.about(query(demo))["floors"] == published
    assert set(published) == set(about.FLOORS) and 0.123 not in published.values()


def test_a_count_that_fails_stops_the_page(demo):
    q = query(demo)

    def failing(sql, params):
        if "data_as_of" in sql:
            raise RuntimeError("no such view")
        return q(sql, params)
    with pytest.raises(RuntimeError, match="no such view"):
        about.about(failing)
