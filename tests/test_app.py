"""What the Shiny app reads (src/wbg_portfolio/reader/), end to end on the
invented corpus: every function runs against the views a publish builds."""
import pandas as pd

from wbg_portfolio.reader import counts
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db
from wbg_portfolio.publish import tables
from wbg_portfolio.publish import corpus_tables
from wbg_portfolio.publish import postgres

from test_decide import run_all


def _q(pg):
    def q(sql, params=None):
        cur = pg.execute(sql, params)
        return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    return q


def _published(pg, corpus):
    c = run_all(pg, corpus)
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    return _q(pg)


def test_the_app_reads_commitments_with_stage_place_and_sentences(pg, corpus, fake_model, fake_chat):
    q = _published(pg, corpus)
    df = lists.commitments(q)
    # an investment sentence on towers of type mast: one commitment keyed on the asset type
    assert list(df[["project_id", "label_set", "commitment_key", "asset_id", "subtype_id", "type_id"]].itertuples(
        index=False, name=None)) == [("P1", "cra", "asset_type", "towers", "mast", "(no type)")]
    assert df["commitment_label"].iloc[0] == "Mobile networks: Masts" and df["instrument"].iloc[0] == "investment"
    assert df["stage"].iloc[0] in lists.STAGES and df["place"].iloc[0]
    assert lists.commitments(q, cohort="no such set").empty
    assert "family" in df and "family" in lists.measures(q)
    pg.execute(f"ALTER VIEW {db.SCHEMA}.commitment_summary RENAME COLUMN family TO was_family")
    assert lists.commitments(q)["family"].isna().all()        # a store published before families
    pg.execute(f"ALTER VIEW {db.SCHEMA}.commitment_summary RENAME COLUMN was_family TO family")
    h = counts.headline(df)
    assert h["commitments"] == 1 and h["projects"] == 1 and h["measures"] == 1
    b = counts.board(df)
    assert b["project_id"].tolist() == ["P1"] and b["commitments"].tolist() == [1]
    assert counts.count(df, "measure_name")["commitments"].tolist() == [1]
    base = lists.projects(q)
    assert "P1" in base["project_id"].tolist() and base["place"].notna().all()
    assert lists.projects(q, cohort="no such set").empty
    s = lists.sentences(q, df["commitment_id"])
    assert len(s) >= 1 and set(s["commitment_id"]) == set(df["commitment_id"])
    assert lists.sentences(q, []).empty
    every = lists.sentences(q)                                 # every commitment's, in the same order
    assert every[every["commitment_id"].isin(df["commitment_id"])].reset_index(drop=True).equals(s.reset_index(drop=True))
    assert lists.publish_stamp(q) is not None
    t = counts.tally(df, "measure_name", unit="projects", base=base)
    assert t["n"].tolist() == [1] and t["of"].tolist() == [len(base)]


def test_the_app_reads_measures_types_assets_and_a_project(pg, corpus, fake_model, fake_chat):
    q = _published(pg, corpus)
    m = lists.measures(q)
    assert "cra" in m["label_set"].tolist()
    assert set(lists.measure_types(q, "cra")["type_id"]) >= {"site"}
    assert {"towers", "fiber"} <= set(lists.assets(q)["asset_id"])
    p = lists.project(q, "P1")
    assert p["header"]["project_id"].tolist() == ["P1"]
    assert p["packages"]["package_id"].tolist() == ["P1-1"] and p["packages"]["stage"].iloc[0] in lists.STAGES
    assert {"assets", "components", "documents"} <= set(p)


def test_the_frame_helpers_take_an_empty_frame():
    empty = pd.DataFrame(columns=["commitment_id", "project_id", "project_name", "place", "stage", "type_name",
                                  "label_set", "country_code", "is_regional"])
    assert counts.headline(empty)["commitments"] == 0
    assert counts.board(empty).empty and counts.count(empty, "stage").empty
    assert db.SCHEMA                                                                # the store under test


def test_tally_counts_a_project_once_and_takes_its_share_of_the_right_base():
    df = pd.DataFrame({"project_id": ["A", "A", "A", "B"], "measure_name": ["m1", "m1", "m2", "m1"],
                       "region": ["North", "North", "North", "South"]})
    base = pd.DataFrame({"project_id": ["A", "B", "C", "D"], "region": ["North", "South", "South", "South"]})
    c = counts.tally(df, "measure_name")
    assert c[["measure_name", "n"]].values.tolist() == [["m1", 3], ["m2", 1]] and c["share"].isna().all()
    p = counts.tally(df, "measure_name", unit="projects", base=base)
    assert p[["measure_name", "n", "of"]].values.tolist() == [["m1", 2, 4], ["m2", 1, 4]]
    assert p["share"].tolist() == [0.5, 0.25]
    # Grouped by something about the project, the base is the projects sharing it.
    r = counts.tally(df, "region", unit="projects", base=base).set_index("region")
    assert r.loc["North", ["n", "of"]].tolist() == [1, 1] and r.loc["South", ["n", "of"]].tolist() == [1, 3]
    both = counts.tally(df, "measure_name", "region", unit="projects", base=base)
    assert both[both["region"] == "South"]["of"].tolist() == [3]
    assert counts.tally(df.iloc[0:0], "measure_name", unit="projects", base=base).empty


def test_sentences_by_counts_a_sentence_once_however_many_commitments_hold_it():
    # Project A: one sentence under two commitments of the same asset (two measures), one more under the first.
    df = pd.DataFrame({"commitment_id": ["c1", "c2", "c3", "c4"], "project_id": ["A", "A", "A", "B"],
                       "asset_name": ["Towers", "Towers", "Fibre", "Towers"], "sentences": [2, 1, 1, 1]})
    sentences = pd.DataFrame({"commitment_id": ["c1", "c1", "c2", "c3", "c4"],
                              "text": ["Masts are raised.", "Sites are assessed.", "Masts are raised.",
                                       "Masts are raised.", "Masts are raised."]})
    got = counts.sentences_by(df, sentences, "asset_name")
    # Towers: two distinct in A and the same words again in B, a different project; a sum of `sentences` gives 4.
    assert got.values.tolist() == [["Towers", 3], ["Fibre", 1]]
    assert df.groupby("asset_name")["sentences"].sum()["Towers"] == 4
    assert counts.sentences_by(df.iloc[0:0], sentences, "asset_name").empty
    assert counts.sentences_by(df, sentences.iloc[0:0], "asset_name").empty
