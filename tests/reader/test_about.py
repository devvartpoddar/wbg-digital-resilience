"""The About page's whole-store counts are counted once at publish (wbg.about_counts) and read from there;
they must equal a live count. Its thresholds, models and sectors are the published store's."""
import pytest

from wbg_portfolio.publish import views
from wbg_portfolio.reader import about
from wbg_portfolio.shared import control_panel, db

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
    stored = about.about(query(demo))
    for g, statement in views.ABOUT_COUNTS.items():
        cur = demo.execute(db.in_schema(statement))
        live = dict(zip([d.name for d in cur.description], cur.fetchone()))
        _same({k: stored[g][k] for k in live}, live)


def test_the_page_reads_its_models_sectors_and_overlap_from_the_store(demo):
    n = about.about(query(demo))
    assert n["models"]["decision"]                                     # the version the findings were answered by
    # the embedding and chat models and the vector size are the publish's copy of the panel
    assert n["models"]["embedding"] == control_panel.require("embed.model")
    assert n["models"]["chat"] == control_panel.require("second.model")
    assert int(n["models"]["embedding_dimensions"]) == control_panel.require("embed.dimensions")
    assert n["sectors"] and all(s == s.strip() and s for s in n["sectors"])
    o = n["overlap"]
    assert 0 <= o["under_three_or_more"] <= o["kept"] == n["measures"]["kept"]
    assert float(o["share_pct"]) == round(100 * o["under_three_or_more"] / o["kept"], 1)
    p = n["projects"]
    assert p["no_document_found"] == p["cohort"] - p["with_document"] - p["not_approved"] - p["other_instrument"]


def test_the_strength_marker_reads_the_published_band():
    levels = about.strength_levels({"band.low": 0.5, "band.context": 0.8})
    assert about.strength(0.85, levels)[0] == 3 and about.strength(0.8, levels)[0] == 3
    assert about.strength(0.6, levels)[0] == 2 and about.strength(0.2, levels)[0] == 1
    assert "0.80" in about.strength(0.9, levels)[1] and about.strength(None, levels) is None
    moved = about.strength_levels({"band.low": 0.5, "band.context": 0.9})
    assert about.strength(0.85, moved)[0] == 2                          # the marker moves with the panel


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
