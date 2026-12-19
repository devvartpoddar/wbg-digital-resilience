"""The status brief never reads an error as an empty store, and counts each thing once."""
import psycopg
import pytest

from wbg_portfolio.publish import brief
from wbg_portfolio.shared import db

from fixtures import publish_demo


def test_a_broken_query_is_raised_and_a_missing_table_is_not_made_yet(pg):
    assert brief._n(pg, "SELECT count(*) FROM no_such_table_here") is None
    with pytest.raises(psycopg.errors.SyntaxError):
        brief._n(pg, "SELECT count(* FROM pg_class")


def test_the_brief_lists_every_score_kind_the_store_holds_and_counts_commitments_once(pg):
    publish_demo(pg, 5, 4)
    pg.execute(f"INSERT INTO {db.SCHEMA}.scores (kind, label_set, label_id, item_id, score) "
               "VALUES ('kind_made_up_later', 's', 'l', 'i', 0.5)")
    pg.commit()
    lines = brief.brief()
    assert any(line.startswith("scores:   kind_made_up_later") for line in lines)
    assert not any("commitments" in line for line in lines if line.startswith("links:"))
    assert any("on the dashboards" in line for line in lines)
