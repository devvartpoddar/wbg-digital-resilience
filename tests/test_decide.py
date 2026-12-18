"""The classify, measure and link stages and the one decision (src/wbg_portfolio/decide/,
src/wbg_portfolio/publish/tables.py), end to end on the invented corpus: funnel, second looks, types, package assets and links, publish, views."""
from wbg_portfolio.shared import db
from wbg_portfolio.decide import links
from wbg_portfolio.decide import types
from wbg_portfolio.publish import tables
from wbg_portfolio.decide import funnel
from wbg_portfolio.publish import corpus_tables
from wbg_portfolio.publish import postgres
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide import second_look


def run_all(pg, corpus, log=lambda *_: None):
    c = Q.Corpus(corpus)
    funnel.run(pg, corpus, "assets", corpus=c, api_key="k", log=log)
    funnel.run(pg, corpus, "cra", corpus=c, api_key="k", log=log)
    second_look.digital(pg, corpus, c, ["cra"], api_key="k", log=log)
    second_look.measure_second(pg, corpus, c, "cra", api_key="k", log=log)
    for step in (second_look.policy, second_look.asset_second, second_look.asset_subtype):
        step(pg, corpus, c, ["cra"], api_key="k", log=log)
    types.types(pg, corpus, c, "cra", api_key="k", log=log)
    links.package_assets(pg, corpus, c, api_key="k", log=log)
    second_look.package_asset_second(pg, corpus, c, ["cra"], api_key="k", log=log)
    links.package_measure(pg, corpus, c, ["cra"], api_key="k", log=log)
    return c


def test_types_are_asked_of_committed_units_with_the_sentence_state(pg, corpus, fake_model, fake_chat):
    c = run_all(pg, corpus)
    u0 = c.index[0]["unit_id"]
    rows = db.rows(pg, f"SELECT label_id, item_id, score FROM {db.SCHEMA}.scores WHERE kind = 'type'")
    assert {(l, u) for l, u, _ in rows} == {("site", u0), ("route", u0)}
    assert max(float(s) for l, _, s in rows if l == "site") >= 0.89 > min(float(s) for l, _, s in rows if l == "route")
    typed = [b for b in fake_model if any(q.startswith("Does Site") for q in
                                          (x["instructions"] for x in b["questions"].values()))]
    assert typed and typed[0]["state"]["section"] == "Project Components"     # the same state as the measure


def test_packages_get_their_best_assets_and_commitments_their_packages(pg, corpus, fake_model, fake_chat):
    run_all(pg, corpus)
    pa = db.rows(pg, f"SELECT item_id, label_id, score, rank FROM {db.SCHEMA}.scores WHERE kind = 'package_asset'")
    assert {(p, a) for p, a, _, _ in pa} == {("P1-1", "towers"), ("P1-1", "fiber"), ("P1-2", "towers"), ("P1-2", "fiber")}
    assert float(next(s for p, a, s, _ in pa if (p, a) == ("P1-1", "towers"))) >= 0.89
    pm = {p: float(s) for m, p, s in db.rows(
        pg, f"SELECT label_set, item_id, score FROM {db.SCHEMA}.scores WHERE kind = 'package_measure'")}
    assert pm["P1-1"] >= 0.89 > pm["P1-2"]          # every package is asked, with an asset or not


def test_publish_writes_the_decision_tables_and_the_views_build(pg, corpus, fake_model, fake_chat):
    c = run_all(pg, corpus)
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    f = db.rows(pg, f"SELECT unit_id, is_committed, posterior_probability, linked_asset_id, type_ids_above_threshold "
                    f"FROM {db.SCHEMA}.measure_findings ORDER BY unit_id")
    u0 = c.index[0]["unit_id"]
    assert [r[0] for r in f] == [u0]                       # the funnel asked the one sentence the gate let in
    row = next(r for r in f if r[0] == u0)
    assert row[1] is True and float(row[2]) > 0.85 and row[3] == "towers" and row[4] == ["site"]
    assert all(r[1] is False for r in f if r[0] != u0)
    ua = db.rows(pg, f"SELECT unit_id, asset_id, asset_level FROM {db.SCHEMA}.unit_assets WHERE asset_level = 'unit'")
    assert set(ua) == {(u0, "towers", "unit"), (c.index[1]["unit_id"], "fiber", "unit")}
    com = db.rows(pg, f"SELECT project_id, label_set, commitment_key, asset_id, subtype_id, type_ids, sentences, "
                      f"best_link_level FROM {db.SCHEMA}.commitments")
    assert com == [("P1", "cra", "asset_type", "towers", "mast", ["site"], 1, "strong")]
    assert db.rows(pg, f"SELECT unit_id FROM {db.SCHEMA}.commitment_members") == [(u0,)]
    pk = db.rows(pg, f"SELECT package_id FROM {db.SCHEMA}.commitment_package_status")
    assert pk == [("P1-1",)]


def test_a_moved_threshold_is_a_publish_not_a_run(pg, corpus, fake_model, fake_chat, monkeypatch):
    c = run_all(pg, corpus)
    n = len(fake_model)
    from wbg_portfolio.shared import control_panel
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "band.second_grade": 4})
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    tables.publish(pg, corpus, corpus=c, log=lambda *_: None, with_views=False)
    assert len(fake_model) == n
    assert db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.measure_findings WHERE is_committed")[0] == 0
