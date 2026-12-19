"""Package assets with a second look, the strong package-measure question, the
asset-level links and the table they publish (src/wbg_portfolio/decide/second_look.py,
decide/links.py, publish/decision_tables.py). The fake decision and chat models only.

The package texts' vectors in the link stage (src/wbg_portfolio/decide/links.py).

A text with no cached vector is embedded on a real run (a key must be to hand, or the
package would be scored against nothing); on a dry run it is reported and left as a zero
vector, so an estimate can be read without calling the model. Invented hashes and texts."""
import os
import pytest
import struct
import numpy

from wbg_portfolio.decide import links
from wbg_portfolio.shared import db
from wbg_portfolio.publish import decision_tables
from wbg_portfolio.shared import join_keys
from wbg_portfolio.decide import funnel
from wbg_portfolio.publish import corpus_tables
from wbg_portfolio.publish import postgres
from wbg_portfolio.decide import second_look
from wbg_portfolio.search import embed

from fixtures import QUIET, count, first_pass, looks


NAMES = ["cra"]


@pytest.fixture
def asked_where_it_decides(monkeypatch):
    """The package asset second look asked only for first-pass P(yes) in [link.asset_band_low, link.asset_yes)."""
    from wbg_portfolio.shared import control_panel
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.asset_ask_low": live()["link.asset_band_low"],
                                                    "link.asset_ask_high": live()["link.asset_yes"]})


def ready(pg, corpus):
    c = first_pass(pg, corpus, 0.95, units=(0, 1))
    funnel.run(pg, corpus, "assets", corpus=c, api_key="k", **QUIET)
    looks(pg, corpus, c, NAMES)
    assert links.package_assets(pg, corpus, c, api_key="k", **QUIET) is not None
    return c


def set_first_pass(pg, package, asset, score):
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = %s WHERE kind = 'package_asset' AND item_id = %s "
               f"AND label_id = %s", (score, package, asset))
    pg.commit()


def test_no_commitment_to_package_question_is_asked(pg, corpus, fake_model, fake_chat):
    ready(pg, corpus)
    assert count(pg, "package_asset") == 4 and count(pg, "link") == 0
    assert not any("carrying out" in json_q for b in fake_model for json_q in
                   (q["instructions"] for q in b["questions"].values()))


def test_a_package_asset_in_the_band_needs_the_chat_models_yes(pg, corpus, fake_chat, asked_where_it_decides):
    c = ready(pg, corpus)
    set_first_pass(pg, "P1-1", "fiber", 0.4)
    assert links.package_asset_sets(pg) == {"P1-1": {"towers"}}
    assert second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET) == 1
    assert len(fake_chat.calls) == 1                                    # only the pair in the band
    prompt = fake_chat.prompts()[0]
    assert "Supply of towers" in prompt and "[category]\nGoods" in prompt and "Fibre networks" in prompt
    assert links.package_asset_sets(pg) == {"P1-1": {"towers", "fiber"}}
    second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET)
    assert len(fake_chat.calls) == 1                                    # a rerun asks nothing
    # a no, an unreadable reply and a missing look are never a yes
    for reply in ('{"answer": "no"}', "yes please"):
        pg.execute(f"DELETE FROM {db.SCHEMA}.scores WHERE kind = 'package_asset_second'")
        pg.execute(f"DELETE FROM {db.STORE}.answers WHERE model = 'anthropic/claude-haiku-5.5'")
        pg.commit()
        fake_chat.reply = lambda p, r=reply: r
        second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET)
        assert links.package_asset_sets(pg) == {"P1-1": {"towers"}}


def test_the_package_pair_above_the_yes_line_is_asked_and_moving_the_line_up_asks_nothing(
        pg, corpus, fake_chat, monkeypatch):
    from wbg_portfolio.shared import control_panel
    c = ready(pg, corpus)
    set_first_pass(pg, "P1-1", "fiber", 0.8)                            # above link.asset_yes (0.67)
    fake_chat.reply = lambda p: '{"answer": "no"}'
    assert second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET) == 2
    assert links.package_asset_sets(pg) == {"P1-1": {"towers", "fiber"}}      # a stored no changes nothing at 0.8
    n = len(fake_chat.calls)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.asset_yes": 0.9})
    assert links.package_asset_sets(pg) == {"P1-1": {"towers"}}               # now in the band: the chat no counts
    fake_chat.reply = lambda p: '{"answer": "yes"}'
    pg.execute(f"DELETE FROM {db.SCHEMA}.scores WHERE kind = 'package_asset_second' AND label_id = 'fiber'")
    pg.execute(f"DELETE FROM {db.STORE}.answers WHERE model = 'anthropic/claude-haiku-5.5'")
    pg.commit()
    second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET)
    assert links.package_asset_sets(pg) == {"P1-1": {"towers", "fiber"}}
    assert len(fake_chat.calls) > n                                     # (that last run re-asked: the answers were deleted)
    n = len(fake_chat.calls)
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.asset_yes": 0.95})
    links.package_asset_sets(pg)
    assert second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET) is not None
    assert len(fake_chat.calls) == n                                    # a decision line moved: nothing asked


def test_a_dry_run_asks_nothing(pg, corpus, fake_chat):
    c = ready(pg, corpus)
    set_first_pass(pg, "P1-1", "fiber", 0.4)
    assert second_look.package_asset_second(pg, corpus, c, NAMES, dry_run=True, **QUIET) is None
    assert not fake_chat.calls and links.package_asset_sets(pg) == {"P1-1": {"towers"}}


def test_the_strong_question_is_asked_of_every_package_with_or_without_an_asset(pg, corpus, fake_model, fake_chat):
    c = ready(pg, corpus)
    assert links.package_asset_sets(pg) == {"P1-1": {"towers"}}          # the roads package has no asset
    n = len(fake_model)
    assert links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET) == 2
    asked = [b for b in fake_model[n:]]
    assert sorted(b["state"]["package"] for b in asked) == ["Consulting on roads", "Supply of towers"]
    q = list(asked[0]["questions"].values())[0]["instructions"]
    assert q.startswith("Does Hazard assessment apply to the procurement package in the 'package' field?")
    assert "named or clearly implied in the package's own description" in q
    assert links.package_measure_scores(pg)[("cra", "P1-1")] >= 0.7 > links.package_measure_scores(pg)[("cra", "P1-2")]
    n = len(fake_model)
    links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET)
    assert len(fake_model) == n                                          # stored: nothing asked again
    assert links.package_measure(pg, corpus, c, NAMES, dry_run=True, **QUIET) is None and len(fake_model) == n


def test_a_package_is_asked_only_its_likeliest_measures_and_what_is_stored_stays(pg, corpus, fake_model, monkeypatch, fake_chat):
    from wbg_portfolio.shared import control_panel
    c = ready(pg, corpus)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.package_measure_top": 0})
    n = len(fake_model)
    assert links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET) == 0 and len(fake_model) == n
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.package_measure_top": 1})
    assert links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET) == 2
    n = len(fake_model)
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "link.package_measure_top": 0})
    assert links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET) == 2      # kept from the store
    assert len(fake_model) == n


def test_a_package_with_no_asset_can_have_a_strong_link(pg, corpus, fake_model, fake_chat):
    c = ready(pg, corpus)
    u0 = c.index[0]["unit_id"]
    links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET)
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = 0.9 WHERE kind = 'package_measure' AND item_id = 'P1-2'")
    pg.commit()
    publish(pg, corpus, c)
    assert "P1-2" not in links.package_asset_sets(pg)
    assert link_rows(pg)[(u0, "P1-2")][0] == "strong" and not link_rows(pg)[(u0, "P1-2")][1]


def test_a_measure_with_no_committed_digital_sentence_in_the_project_is_not_asked(pg, corpus, fake_model):
    c = first_pass(pg, corpus, 0.95, units=(0,))
    funnel.run(pg, corpus, "assets", corpus=c, api_key="k", **QUIET)
    links.package_assets(pg, corpus, c, api_key="k", **QUIET)         # digital never asked: not digital
    n = len(fake_model)
    assert links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET) == 0
    assert len(fake_model) == n


def publish(pg, corpus, c):
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)


def link_rows(pg):
    return {(u, p): (s, sh, sp) for u, p, s, sh, sp in db.rows(
        pg, f"SELECT unit_id, package_id, strength, shared_asset_ids, strong_p FROM {db.SCHEMA}.commitment_package_links")}


def test_strong_and_asset_links_are_one_row_per_pair(pg, corpus, fake_chat):
    c = ready(pg, corpus)
    u0, u1 = c.index[0]["unit_id"], c.index[1]["unit_id"]
    set_first_pass(pg, "P1-1", "fiber", 0.4)
    second_look.package_asset_second(pg, corpus, c, NAMES, api_key="k", **QUIET)
    links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET)
    publish(pg, corpus, c)
    got = link_rows(pg)
    # strong and sharing an asset: one row, strong, shared assets filled
    assert got[(u0, "P1-1")][0] == "strong" and got[(u0, "P1-1")][1] == ["towers"]
    assert got[(u1, "P1-1")][0] == "strong" and got[(u1, "P1-1")][1] == ["fiber"]
    assert float(got[(u0, "P1-1")][2]) >= 0.7 and set(got) == {(u0, "P1-1"), (u1, "P1-1")}
    assert db.one(pg, f"SELECT package_category FROM {db.SCHEMA}.commitment_package_links LIMIT 1")[0] == "Goods"
    v = db.rows(pg, f"SELECT unit_id, strength FROM {db.SCHEMA}.commitment_package_links")
    assert set(v) == {(u0, "strong"), (u1, "strong")}
    # below link.strong_yes the same pairs are asset-level links: the label says only "same asset"
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = 0.5 WHERE kind = 'package_measure'")
    pg.commit()
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    got = link_rows(pg)
    assert got[(u0, "P1-1")][0] == "asset" and got[(u1, "P1-1")][0] == "asset"
    assert float(got[(u0, "P1-1")][2]) == 0.5
    # without the chat model's yes on the band, the fibre sentence shares nothing with the package
    pg.execute(f"DELETE FROM {db.SCHEMA}.scores WHERE kind = 'package_asset_second'")
    pg.commit()
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    assert set(link_rows(pg)) == {(u0, "P1-1")}


def test_the_views_the_app_reads_carry_both_kinds_of_link(pg, corpus, fake_chat):
    """commitment_package_status (read by lists.packages) is fed by the links: strength
    strong with the strong-link probability, or asset with none."""
    c = ready(pg, corpus)
    links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET)
    publish(pg, corpus, c)
    q = f"SELECT package_id, strength, link_probability, units_linked FROM {db.SCHEMA}.commitment_package_status"
    got = db.rows(pg, q)
    assert {(p, s, n) for p, s, _, n in got} == {("P1-1", "strong", 1)} and len(got) == 2   # a commitment each
    assert all(float(pr) >= 0.7 for _, _, pr, _ in got)
    link_floor = db.one(pg, f"SELECT package_link_min_probability FROM {db.SCHEMA}.dashboard_settings")[0]
    assert float(link_floor) == 0.7
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = 0.5 WHERE kind = 'package_measure'")
    pg.commit()
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    assert db.rows(pg, q) == [("P1-1", "asset", None, 1)]      # the tower sentence shares an asset; the fibre one does not
    assert db.one(pg, f"SELECT measures_linked, commitments_linked, best_commitment_probability "
                      f"FROM {db.SCHEMA}.packages_with_commitments WHERE package_id = 'P1-1'") == (["cra"], 1, None)
    assert db.one(pg, f"SELECT count(*), min(strength) FROM {db.SCHEMA}.commitment_package_links") == (1, "asset")


def test_a_package_asset_has_its_type_asked_stored_and_published(pg, corpus, fake_chat):
    from wbg_portfolio.evaluate import populations
    c = ready(pg, corpus)
    assert second_look.package_asset_subtype(pg, corpus, c, NAMES, api_key="k", **QUIET) == 1      # P1-1 towers only
    prompt = fake_chat.prompts()[-1]
    assert prompt.startswith("Which type of Mobile networks is the procurement package in the 'package' field about?")
    assert "- mast: Masts: tall masts\n- unspecified: not stated" in prompt and "[package]\nSupply of towers" in prompt
    assert links.package_asset_types(pg) == {("P1-1", "towers"): "mast"}
    n = len(fake_chat.calls)
    second_look.package_asset_subtype(pg, corpus, c, NAMES, api_key="k", **QUIET)
    assert len(fake_chat.calls) == n                                        # a rerun asks nothing
    assert second_look.package_asset_subtype(pg, corpus, c, NAMES, dry_run=True, **QUIET) is None
    publish(pg, corpus, c)
    got = {(p, a): (h, st) for p, a, h, st in db.rows(
        pg, f"SELECT package_id, label_id, has_asset, subtype_id FROM {db.SCHEMA}.package_assets")}
    assert got[("P1-1", "towers")] == (True, "mast") and got[("P1-1", "fiber")] == (False, None)
    # the evaluation sampler reads the published link levels, which use the published type
    lk = db.rows(pg, f"SELECT project_id, label_set, unit_id, package_id, strength, shared_asset_ids, strong_p, "
                     f"level, level_rank, same_type, component_relation, sentence_component, package_component, "
                     f"package_cancelled FROM {db.SCHEMA}.commitment_package_links "
                     f"ORDER BY label_set, unit_id, package_id, project_id")
    units = populations.link_units(lk, populations.load_packages(corpus), populations.commitments_of(pg))
    assert units and all(u["region"] and u["level"] for u in units)


def test_generic_and_component_rules():
    assert not links.is_generic("Unified Communication Tools")
    assert links.is_generic("Project management consultant") and links.is_generic("External audit of accounts")
    assert links.is_generic("Purchase of vehicles") and links.is_generic("Per diem for workshops")
    assert not links.is_generic("Security audit of the data centre") and not links.is_generic("Supply of towers")
    # a package that names a digital thing is never generic (the reviewer's false hits)
    for d in ("Project Management Information System (PMIS)", "Accounting software ERP", "project management software",
              "Audit of the information system", "Data center audit", "Training workshops for SCADA operators",
              "Supply of vehicles for monitoring network", "IT audit services", "Cybersecurity audit",
              "Security audit and audit of accounts"):
        assert not links.is_generic(d), d
    for d in ("Supply of PIU office furniture", "Financial audit", "PIU staff salaries", "Audit",
              "Vehicles to carry it to the site"):
        assert links.is_generic(d), d
    assert join_keys.top_component("Component 2.1: Data") == "2" and join_keys.top_component("D") == "D"
    assert join_keys.top_component("C.1 Platforms") == "C" and join_keys.top_component("") == ""
    assert join_keys.component_relation("2", "2") == "same" and join_keys.component_relation("2", "") == "unknown"
    assert join_keys.component_relation("1", "2") == "different"
    # the forms the reviewer found unread, and roman numerals, read by the one function (join_keys.top_component)
    for x, want in (("C1", "C"), ("A1", "A"), ("B2", "B"), ("(a)", "A"), ("Component (b)", "B"),
                    ("Component IIa", "2"), ("Part A", "A"), ("iii)", "3"), ("IV.2", "4"), ("ix", "9"),
                    ("Annex", ""), ("Component One", "")):
        assert join_keys.top_component(x) == want, x
    # letters on one side and numbers on the other: unknown, never different
    assert join_keys.component_relation("A", "1") == "unknown" == join_keys.component_relation("2", "B")
    assert join_keys.component_relation("A", "B") == "different" and join_keys.component_relation("B", "B") == "same"
    # one rule for two names of one component, in Python and in the views
    assert join_keys.same_component("projectmanagement", "projectmanagementandinstitutions")
    assert not join_keys.same_component("roads", "roadsandbridges") and not join_keys.same_component("", "")


def level_of(pg, u, pkg):
    return db.one(pg, f"SELECT level, level_rank, same_type, component_relation, package_cancelled, package_generic "
                      f"FROM {db.SCHEMA}.commitment_package_links WHERE unit_id = %s AND package_id = %s", (u, pkg))


def test_each_link_has_a_level_from_its_type_and_component_and_no_link_is_added_or_removed(pg, corpus, fake_chat):
    c = ready(pg, corpus)
    u0 = c.index[0]["unit_id"]
    second_look.asset_subtype(pg, corpus, c, NAMES, api_key="k", **QUIET)            # the tower sentence: mast
    second_look.package_asset_subtype(pg, corpus, c, NAMES, api_key="k", **QUIET)    # the tower package: mast
    links.package_measure(pg, corpus, c, NAMES, api_key="k", **QUIET)
    publish(pg, corpus, c)
    assert level_of(pg, u0, "P1-1") == ("strong", 1, True, "same", False, False)
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = 0.5 WHERE kind = 'package_measure'")
    pg.commit()
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    assert level_of(pg, u0, "P1-1")[:4] == ("type_and_component", 2, True, "same")
    before = set(link_rows(pg))
    # an unspecified type never counts as the same type
    pg.execute(f"UPDATE {db.SCHEMA}.scores SET answer = jsonb_set(answer, '{{labels}}', '[\"unspecified\"]') "
               f"WHERE kind = 'package_asset_subtype'")
    pg.commit()
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    assert level_of(pg, u0, "P1-1")[:4] == ("component", 4, False, "same")
    # the types moved the level; the set of links did not move
    assert set(link_rows(pg)) == before
    st = db.one(pg, f"SELECT level, level_rank FROM {db.SCHEMA}.commitment_package_status WHERE package_id = 'P1-1' "
                    f"ORDER BY level_rank LIMIT 1")
    assert st == ("component", 4)


PACKAGES = [{"package_id": "P1:ab-g-1", "text": "supply of radios",
             "sha": "a" * 64},
            {"package_id": "P1:cd-h-2", "text": "supply of masts",
             "sha": "b" * 64}]


def test_a_dry_run_reports_the_unembedded_texts_and_carries_on(tmp_path):
    said = []
    out = links.package_vectors(None, str(tmp_path), PACKAGES, "", said.append, dry_run=True)
    assert out.shape == (len(PACKAGES), embed.DEFAULT_DIM)
    assert not out.any()                                    # no vector: zeros, not a crash
    assert said and "2 package description(s) are not embedded yet" in said[0]
    assert "dry run does not embed them" in said[0]


def test_a_real_run_with_no_key_stops_before_scoring_against_nothing(tmp_path):
    with pytest.raises(SystemExit) as caught:
        links.package_vectors(None, str(tmp_path), PACKAGES, "", lambda line: None)
    assert "are not embedded yet and no key is set" in str(caught.value)


def test_the_strong_link_cosines_carry_a_dry_run_too(tmp_path, monkeypatch):
    # package_measure -> measure_cosines must not refuse a dry run for want of a key.
    monkeypatch.setattr(links.labels, "folder", lambda name: name)
    monkeypatch.setattr(links.search, "load_queries", lambda name, folder: [{"text": "x"}])
    monkeypatch.setattr(links.search, "query_vectors",
                        lambda queries, *a, **k: numpy.zeros((len(queries), embed.DEFAULT_DIM), dtype="float32"))
    said = []
    cos = links.measure_cosines(None, str(tmp_path), PACKAGES, ["renewable_energy"], "", said.append,
                                 dry_run=True)
    assert cos["renewable_energy"].shape == (len(PACKAGES),)
    assert said and "2 package description(s) are not embedded yet" in said[0]


def test_a_cached_text_keeps_its_vector_on_a_dry_run(tmp_path):
    root = embed.cache_root(str(tmp_path), embed.DEFAULT_MODEL, embed.DEFAULT_DIM)
    blob = struct.pack("<f", 1.0) * embed.DEFAULT_DIM
    embed.write_cached(root, PACKAGES[0]["sha"], blob)
    said = []
    out = links.package_vectors(None, str(tmp_path), PACKAGES, "", said.append, dry_run=True)
    assert out[0][0] == 1.0                                 # read from the cache
    assert not out[1].any()                                 # the one not embedded yet
    assert said and "1 package description(s)" in said[0]


def test_a_missing_packages_file_is_an_error_and_a_file_with_no_rows_is_no_packages(corpus):
    path = os.path.join(corpus, "procurement", "packages.csv")
    with open(path, encoding="utf-8") as fh:
        header = fh.readline()
    os.remove(path)
    with pytest.raises(SystemExit, match="packages.csv is missing"):
        links.load_packages(corpus)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(header)
    assert links.load_packages(corpus) == []


def test_every_link_level_comes_from_the_one_list_of_levels():
    got = {links.link_level(s, t, r) for s in (True, False) for t in (True, False) for r in ("same", "different", "unknown")}
    assert got == set(links.LINK_LEVELS)
