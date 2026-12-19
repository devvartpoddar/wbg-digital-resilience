"""Writing measure_quality (check tune, check evaluate) keeps the views over it: on 2026-12-02 a
DROP TABLE ... CASCADE there took the measure_summary view away and the app's measure page failed."""
import pytest

from wbg_portfolio.shared import db
from wbg_portfolio.publish import tables

import demo_seed


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


def _row(label_set, sheet, precision):
    r = {c: "" for c in tables.QUALITY_COLS}
    r.update(label_set=label_set, sheet=sheet, version="1", question_sha256="q" + label_set,
             graded_units="40", precision=str(precision), recall="0.3", scope="measure",
             evaluated_at="2026-12-02T00:00:00+00:00")
    return r


def test_writing_quality_keeps_measure_summary_and_other_sheets(demo):
    s = db.SCHEMA
    sets = [r[0] for r in db.rows(demo, f"SELECT DISTINCT label_set FROM {s}.measure_summary")]
    assert sets
    tables.replace_quality(demo, [_row(x, "evaluation", 0.7) for x in sets], {"evaluation"}, "test")
    tables.replace_quality(demo, [_row(x, "holdout", 0.9) for x in sets], {"holdout"}, "test")
    tables.replace_quality(demo, [_row(x, "holdout", 0.8) for x in sets], {"holdout"}, "test")
    demo.commit()
    got = db.rows(demo, f"SELECT sheet, count(*), min(precision) FROM {s}.measure_quality GROUP BY sheet ORDER BY 1")
    assert [(a, n, float(p)) for a, n, p in got] == [("evaluation", len(sets), 0.7), ("holdout", len(sets), 0.8)]
    m = db.rows(demo, f"SELECT DISTINCT graded_sheet, precision FROM {s}.measure_summary")
    assert [(a, float(p)) for a, p in m] == [("holdout", 0.8)]


def test_a_publish_without_the_views_is_refused_where_views_stand(demo):
    """Replacing a table drops every view over it: the app's pages would fail until the next publish."""
    with pytest.raises(SystemExit, match="publish with the views"):
        tables.publish(demo, "/nonexistent", log=lambda *_: None, with_views=False)
    assert db.one(demo, f"SELECT to_regclass('{db.SCHEMA}.measure_summary') IS NOT NULL")[0]
