"""What the Shiny app reads (src/wbg_portfolio/reader/), end to end on the
invented corpus: every function runs against the views a publish builds."""
import pandas as pd

from wbg_portfolio.reader import counts
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db

from fixtures import published_query


def test_the_app_reads_commitments_with_stage_place_and_sentences(pg, corpus, fake_model, fake_chat):
    q = published_query(pg, corpus)
    df = lists.commitments(q)
    # an investment sentence on towers of type mast: one commitment keyed on the asset type
    assert list(df[["project_id", "label_set", "commitment_key", "asset_id", "subtype_id", "type_id"]].itertuples(
        index=False, name=None)) == [("P1", "cra", "asset_type", "towers", "mast", "(no type)")]
    assert df["commitment_label"].iloc[0] == "Mobile networks: Masts" and df["instrument"].iloc[0] == "investment"
    assert df["stage"].iloc[0] in lists.STAGES and df["place"].iloc[0]
    assert lists.commitments(q, cohort="no such set").empty
    assert "family" in df and "family" in lists.measures(q)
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
    q = published_query(pg, corpus)
    m = lists.measures(q)
    assert "cra" in m["label_set"].tolist()
    assert set(lists.measure_types(q, "cra")["type_id"]) >= {"site"}
    assert {"towers", "fiber"} <= set(lists.assets(q)["asset_id"])
    p = lists.project(q, "P1")
    assert p["header"]["project_id"].tolist() == ["P1"]
    assert set(p) == {"header", "components", "documents"}       # what the project page shows, one query each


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


def _frame():
    return pd.DataFrame({
        "commitment_id": ["c1", "c2", "c3", "c4", "c5"], "project_id": ["A", "A", "B", "C", "C"],
        "project_name": ["Roads", "Roads", "Roads", "Power", "Power"], "place": ["North", "North", "South", "East", "East"],
        "instrument": ["investment", "policy", "investment", "investment", "investment"],
        "measure_name": ["m1", "m2", "m1", "m1", "m1"], "type_name": ["t1", "t1", "t2", lists.NO_TYPE, "t1"],
        "stage": ["Coming up", "No package linked", "No package linked", "No package linked", "Completed"],
        "label_set": ["m1", "m2", "m1", "m1", "m1"], "commitment_key": ["type"] * 5,
        "country_code": ["NN", "NN", "SS", "EE", "EE"], "is_regional": [False] * 5})


def test_a_count_is_in_the_unit_the_page_says_and_the_linked_share_has_one_definition():
    df = _frame()
    assert counts.n_in_unit(df, "commitments") == 5 and counts.n_in_unit(df, "projects") == 3
    assert counts.instruments(df) == (4, 1)
    assert counts.linked_share(df, "commitments") == 0.4
    assert counts.linked_share(df, "projects") == 2 / 3                 # A and C have a linked package
    assert counts.linked_share(df.iloc[0:0], "projects") is None
    assert counts.headline(df)["linked_share"] == counts.linked_share(df, "commitments")
    assert counts.split_counts(df, "measure_name", "commitments") == {"m1": (4, 0), "m2": (0, 1)}
    assert counts.split_counts(df, "measure_name", "projects") == {"m1": (3, 0), "m2": (0, 1)}


def test_projects_of_one_name_are_told_apart_by_place_and_counted_each():
    df = _frame()
    assert counts.project_names(df) == {"A": "Roads · North", "B": "Roads · South", "C": "Power"}
    p = counts.by_project(df).set_index("project_id")
    assert p.index.tolist() == ["C", "A", "B"]                         # most commitments, then by name
    assert p.loc["A", ["commitments", "investment", "policy"]].tolist() == [2, 1, 1]
    assert p.loc["A", "measures"] == ["m1", "m2"]
    t = counts.by_type(df).set_index("type_name")
    assert t.loc["t1", ["commitments", "projects"]].tolist() == [3, 2]


def test_a_sentence_behind_two_commitments_is_shown_once_under_its_most_pressing_stage():
    sent = pd.DataFrame({
        "project_id": ["A", "A", "A"], "text": ["Masts.", "Masts.", "Power."], "posterior_probability": [0.9, 0.9, 0.7],
        "measure_name": ["m1", "m2", "m1"], "type_name": ["t1", "t2", "t1"], "asset_name": ["Towers"] * 3,
        "instrument": ["investment", "policy", None], "stage": ["Completed", "Coming up", "No package linked"],
        "page_number": [3, 3, 4], "pdf_url": ["u"] * 3, "document_kind": ["pad"] * 3, "document_date": [None] * 3})
    d = counts.drill_sentences(sent)
    assert d["text"].tolist() == ["Masts.", "Power."]
    assert d.loc[0, "stage"] == "Coming up" and d.loc[0, "measures"] == ["m1", "m2"]
    assert d.loc[0, "instruments"] == ["investment", "policy"] and d.loc[1, "instruments"] == []
    best = counts.strongest_by(sent.assign(posterior_probability=[0.6, 0.9, 0.8]), "measure_name")
    assert best.set_index("measure_name")["text"].to_dict() == {"m2": "Masts.", "m1": "Power."}


def test_still_ahead_is_the_readers_column_not_a_date_on_the_page():
    pk = pd.DataFrame({
        "package_id": ["a", "b", "c", "d", "e"], "project_name": ["P"] * 5,
        "stage": ["Coming up", "Coming up", "Coming up", "Coming up", "Under way"],
        # b: a tendered package whose bid deadline has passed though its plan date is ahead: not still ahead
        "is_still_ahead": [True, False, False, False, False],
        "date": pd.to_datetime(["2031-01-01", "2032-01-01", "2020-01-01", None, "2020-01-01"])})
    assert counts.coming_up(pk)["package_id"].tolist() == ["a"]
    assert counts.coming_counts(pk) == {"ahead": 1, "past": 2, "undated": 1}


# ---- counts on invented frames, no database

def _invented():
    return pd.DataFrame({
        "commitment_id": list("abcdef"), "project_id": ["p1", "p1", "p2", "p3", "p3", "p4"],
        "instrument": ["investment", "policy", "investment", "investment", "policy", "policy"],
        "place": ["Aland", "Aland", "Aland", "Bland", "Bland", "Africa"],
        "is_regional": [False, False, False, False, False, True],
        "approval_fiscal_year": [2020, 2020, None, 2021, 2021, None],
        "stage": ["Coming up", "No package linked", "No package linked", "Completed", "No package linked", "No package linked"],
        "label_set": ["m1", "m2", "m1", "m1", "m1", "m2"], "country_code": ["AA", "AA", "AA", "BB", "BB", None]})


def test_regional_and_undated_counts_are_in_the_unit_the_page_counts_in():
    df = _invented()
    assert counts.regional(df, "commitments") == 1 and counts.regional(df, "projects") == 1
    assert counts.without_approval_year(df, "commitments") == 2
    assert counts.without_approval_year(df, "projects") == 2
    assert counts.places(df) == 3
    assert counts.instrument_n(df, "investment", "commitments") == 3 and counts.instrument_n(df, "policy", "projects") == 3


def test_a_share_with_a_linked_package_comes_with_its_base():
    df = _invented()
    assert counts.linked_count(df, "commitments") == (2, 6)
    assert counts.linked_count(df, "projects") == (2, 4)
    assert counts.linked_share(df, "commitments") == 2 / 6 and counts.linked_share(df.iloc[0:0], "projects") is None


def test_measures_in_a_family_count_each_measure_once():
    ft = pd.DataFrame({"family": ["a", "a", "b", "b"], "label_set": ["m1", "m2", "m2", "m2"]})
    assert counts.measures_in(ft, "a") == 2 and counts.measures_in(ft, "b") == 1 and counts.measures_in(ft) == 2


def test_distinct_sentences_behind_commitments_count_once_per_project():
    df = _invented()[["commitment_id", "project_id"]]
    s = pd.DataFrame({"commitment_id": ["a", "b", "c"], "text": ["x", "x", "x"]})
    assert counts.sentence_total(df, s) == 2          # one wording in p1 (two commitments) and one in p2
    assert counts.sentence_total(df.iloc[0:0], s) == 0


def test_the_numbers_a_page_prints_come_from_these_functions():
    base = pd.DataFrame({"project_id": ["p1", "p2", "p3"]})
    assert counts.n_projects(base) == 3 and counts.n_projects(base.iloc[0:0]) == 0
    assert counts.n_projects(pd.DataFrame({"project_id": ["p1", "p1"]})) == 1       # a project counts once
    assert counts.n_commitments(pd.DataFrame({"commitment_id": ["a", "b"]})) == 2
    assert counts.n_sentences(pd.DataFrame({"text": ["x", "y", "z"]})) == 3
    assert counts.n_packages(pd.DataFrame({"package_id": ["k1", "k2"]})) == 2
    assert counts.n_distinct(["a", "b", "a"]) == 2 and counts.n_distinct([]) == 0


def test_the_counts_on_the_demo_frames_are_the_row_counts_the_pages_used_to_take(demo):
    from fixtures import query
    q = query(demo)
    base, df, pk = lists.projects(q), lists.commitments(q), lists.packages_detail(q)
    assert counts.n_projects(base) == len(base) > 0
    assert pk["package_id"].is_unique and counts.n_packages(pk) == pk["package_id"].nunique() > 0
    assert counts.n_commitments(df) == df["commitment_id"].nunique()
    assert counts.instruments(df) == tuple(int((df["instrument"] == i).sum()) for i in ("investment", "policy"))
