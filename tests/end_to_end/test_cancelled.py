"""One rule in Python and in the views: which plan statuses mean a package was cancelled (links.CANCELLED:
the links' package_cancelled flag and the views' wbg.is_cancelled read the same list), and when two
component names are one component (join_keys.same_component and wbg.same_component)."""
from wbg_portfolio.shared import db
from wbg_portfolio.decide import links

import demo_seed


def test_the_python_list_names_canceled_and_terminated():
    assert links.CANCELLED == ("Canceled", "Terminated")
    assert links.is_cancelled("Terminated") and links.is_cancelled("Canceled")
    assert not any(links.is_cancelled(s) for s in ("Pending", "Signed", "Completed", "", None))


def test_the_views_read_the_same_list(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=6).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    for status in ("Canceled", "Terminated", "Pending", "Signed", None):
        got = db.one(pg, f"SELECT {db.SCHEMA}.is_cancelled(%s)", (status,))[0]
        assert got == links.is_cancelled(status), status


def test_the_views_name_rule_is_the_component_readers(pg):
    from wbg_portfolio.shared import join_keys
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=6).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    for a, b in (("projectmanagement", "projectmanagementandinstitutions"), ("roads", "roadsandbridges"),
                 ("datacentre", "datacentre"), ("", ""), ("abcdefghijkl", "abcdefghijklm"),
                 ("abcdefghijk", "abcdefghijkm")):
        assert db.one(pg, f"SELECT {db.SCHEMA}.same_component(%s, %s)", (a, b))[0] == join_keys.same_component(a, b), (a, b)
