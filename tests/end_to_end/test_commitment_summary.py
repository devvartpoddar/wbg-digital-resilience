"""wbg.commitment_summary, the one summary of a commitment the dashboards and the app read (the invented
dataset of tests/demo_seed.py, published with the real views)."""
import pytest

from wbg_portfolio.shared import db

import demo_seed


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


def test_asset_from_is_the_best_place_any_sentence_found_its_asset(demo):
    s = db.SCHEMA
    order = {"sentence": 0, "second_look": 1, "paragraph": 2, "none": 3}
    units = {}
    for cid, af in db.rows(demo, f"SELECT commitment_id, asset_from FROM {s}.commitment_units"):
        units.setdefault(cid, set()).add(af)
    got = dict(db.rows(demo, f"SELECT commitment_id, asset_from FROM {s}.commitment_summary"))
    assert got and set(got) == set(units)
    for cid, afs in units.items():
        assert got[cid] == min(afs, key=order.get), cid
    assert any(len(a) > 1 and "none" in a for a in units.values()), "the demo mixes a found asset and none"


def test_the_app_reads_its_commitment_figures_from_the_summary(demo):
    from fixtures import query
    from wbg_portfolio.reader import lists
    d = lists.commitment_detail(query(demo)).set_index("commitment_id")
    s = {r[0]: r[1:] for r in db.rows(demo, f"SELECT commitment_id, sentences, paragraphs, documents, linked_packages, "
                                            f"first_seen_date, next_date FROM {db.SCHEMA}.commitment_summary")}
    assert set(d.index) == set(s)
    for cid, (n, p, docs, linked, first, nxt) in s.items():
        r = d.loc[cid]
        assert (r["n_sentences"], r["n_paragraphs"], r["n_documents"], r["linked_packages"]) == (n, p, docs, linked)
        assert str(r["first_document_date"])[:10] == str(first)[:10]


def test_commitment_counts_say_whether_paragraph_groups_are_included(demo):
    from fixtures import query
    from wbg_portfolio.reader import counts
    from wbg_portfolio.reader import downloads
    from wbg_portfolio.reader import lists
    q = query(demo)
    m = lists.measures(q)
    assert (m["commitments"] == m["keyed_commitments"] + m["paragraph_groups"]).all()
    assert m["paragraph_groups"].sum() > 0 and "graded_scope" in m.columns
    h = counts.headline(lists.commitments(q))
    assert h["commitments"] == h["keyed_commitments"] + h["paragraph_groups"] and h["paragraph_groups"] > 0
    proj = downloads.download(q, "project")
    assert (proj["commitments"] == proj["keyed_commitments"] + proj["paragraph_groups"]).all()
    notes = downloads.download_notes(q, "project").set_index("item")["text"]
    assert "paragraph groups included" in notes["commitments"]


def test_a_measure_page_says_when_its_precision_is_the_overall_figure(demo):
    from fixtures import query
    from wbg_portfolio.reader import lists
    s = db.SCHEMA
    demo.execute(f"INSERT INTO {s}.measure_quality (label_set, question_sha256, sheet, graded_units, precision, "
                 f"scope, evaluated_at) SELECT label_set, 'q', 'holdout', 12, 0.81, 'overall', '2030-01-01' "
                 f"FROM {s}.measure_summary LIMIT 1")
    demo.commit()
    m = lists.measures(query(demo))
    assert (m["graded_scope"] == "overall").sum() == 1


def test_a_status_that_turns_on_the_day_is_worked_out_at_the_read_and_never_stored(demo):
    s = db.SCHEMA
    on = lambda fn, *a: db.one(demo, f"SELECT {s}.{fn}({', '.join(['%s'] * len(a))})", a)[0]   # noqa: E731
    # A pending package in the latest plan, nothing linked, due 10 Jan: planned the day before, overdue the day after.
    pending = ("Pending", True, "2026-01-10", False, None)
    assert on("package_status_on", *pending, "2026-01-09") == "Planned"
    assert on("package_status_on", *pending, "2026-01-11") == "Overdue"
    assert str(on("next_date_on", *pending[:4], None, None, "2026-01-09")) == "2026-01-10"
    assert on("next_date_on", *pending[:4], None, None, "2026-01-11") is None
    # A tendered one: its next date is the bid deadline while that is ahead, whatever its due date.
    assert on("package_status_on", "Pending", True, "2026-01-10", True, None, "2026-01-11") == "Tendered"
    assert str(on("next_date_on", "Pending", True, "2026-01-10", True, "2026-02-01", None, "2026-01-11")) == "2026-02-01"
    # What is stored holds neither column; the views that add them are plain views.
    kinds = dict(db.rows(demo, "SELECT c.relname, c.relkind::text FROM pg_class c JOIN pg_namespace n "
                               "ON n.oid = c.relnamespace WHERE n.nspname = %s", (s,)))
    assert (kinds["commitment_packages"], kinds["commitment_base"]) == ("m", "m")
    assert (kinds["commitment_package_status"], kinds["commitment_summary"]) == ("v", "v")
    stored = {r[0] for r in db.rows(demo, "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                                          "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s "
                                          "AND c.relname IN ('commitment_packages', 'commitment_base') "
                                          "AND a.attnum > 0", (s,))}
    assert not stored & {"package_status", "status", "next_date"}
    # The three readers agree today: a package, its row beside a commitment, and the commitment's own status.
    differ = db.one(demo, f"SELECT count(*) FROM {s}.commitment_package_status c JOIN {s}.package_status p "
                          f"USING (package_id) WHERE c.package_status <> p.package_status "
                          f"OR c.next_date IS DISTINCT FROM p.next_date")[0]
    assert differ == 0 and db.one(demo, f"SELECT count(*) FROM {s}.commitment_package_status")[0] > 0
    past = db.one(demo, f"SELECT count(*) FROM {s}.commitment_summary WHERE next_date < current_date")[0]
    assert past == 0
    order = dict(db.rows(demo, f"SELECT package_status, status_rank FROM {s}.package_status_order"))
    first = {}
    for cid, st in db.rows(demo, f"SELECT commitment_id, package_status FROM {s}.commitment_package_status"):
        first[cid] = min(first.get(cid, st), st, key=order.get)
    got = dict(db.rows(demo, f"SELECT commitment_id, status FROM {s}.commitment_summary"))
    assert first and all(got[c] == st for c, st in first.items())
    assert all(st == "No package found" for c, st in got.items() if c not in first)
