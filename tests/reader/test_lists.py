"""The parts of the app's reader that need no Postgres: a stand-in for the
query function returns invented rows.

An instrument filter on packages reads the links' own instrument instead of building every commitment's
profile (2026-12-02: that made the Overview's instrument filter take 9 to 11 s). It must give the same
packages, columns and order as the full path."""
import pandas as pd
import pytest

from wbg_portfolio.reader import downloads
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db

import demo_seed
from fixtures import query, published_query


def test_stage_names():
    assert lists.stage("Cancelled") == lists.DROPPED == "Package dropped"
    assert lists.stage("Overdue") == lists.stage("Tendered") == "Coming up"


def test_package_date_says_which_date():
    rows = pd.DataFrame({
        "package_id": ["a", "b", "c", "d"], "description": ["w", "x", "y", "z"], "category": [None] * 4,
        "method_code": [None] * 4, "estimated_amount_usd": [1.0, 2.0, 3.0, 4.0],
        "package_status": ["Planned", "Contract signed", "Overdue", "Cancelled"],
        "next_date": pd.to_datetime(["2030-01-01", None, None, None]),
        "due_date": pd.to_datetime(["2030-01-01", "2020-01-01", "2021-01-01", None]),
        "signed_date": pd.to_datetime([None, "2020-06-01", None, None])})
    p = lists.packages(lambda sql, params: rows.copy(), "P1").set_index("package_id")
    assert p.loc["a", "date_kind"] == "planned" and p.loc["b", "date_kind"] == "signed"
    assert p.loc["c", "date_kind"] == "was due" and pd.isna(p.loc["d", "date"]) and pd.isna(p.loc["d", "date_kind"])
    assert p.loc["d", "stage"] == lists.DROPPED


# ------------------------------------------------------------------ the redesigned dashboard
#
# The reader's commitment, sentence, package and download functions run against an invented
# dataset (tests/demo_seed.py) published into the test schema: the real tables, the real views.


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=3, n_projects=14).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return query(pg)


COMMITMENT_COLUMNS = [
    "commitment_id", "project_id", "project_name", "country_name", "country_code", "region", "is_regional", "place",
    "approval_fiscal_year", "label_set", "measure_name", "family", "commitment_label", "commitment_key", "type_ids",
    "type_names", "n_types", "has_proposed_type", "asset_id", "asset_name", "subtype_id", "subtype_name", "asset2_id",
    "asset2_name", "subtype2_id", "subtype2_name", "n_assets", "instrument", "asset_column", "component_number",
    "component_name", "n_sentences", "n_paragraphs", "n_documents", "first_document_date", "linked_packages",
    "strong_packages", "next_package_date", "best_link_level", "best_link_rank"]


def test_the_families_list_their_measures_and_a_measure_in_two_appears_under_both(demo):
    f = lists.families(demo)
    assert set(f["family"]) == {"climate", "cloud_data", "solutions"}
    assert f.groupby("family")["label_set"].nunique().to_dict() == {"climate": 13, "cloud_data": 11, "solutions": 3}
    assert set(f[f["label_set"] == "disaster_recovery"]["family"]) == {"climate", "cloud_data"}
    a = lists.commitment_detail(demo)
    fam = f[f["family"] == "climate"]
    assert fam["family_commitments"].iloc[0] == a[a["family"].str.contains("climate")]["commitment_id"].nunique()
    assert fam.set_index("label_set").loc["cra", "measure_commitments"] == (a["label_set"] == "cra").sum()


def test_one_cohort_argument_narrows_every_reader_function_the_same_way(demo):
    projects = lists.projects(demo)
    both = set(projects["cohort_set"])
    assert both == {"digital", "digital_contributor", "sectoral"}  # the demo carries every set
    for cohort in both:
        mine = set(projects.loc[projects["cohort_set"] == cohort, "project_id"])
        a = lists.commitment_detail(demo, cohort=cohort)
        assert len(a) and set(a["project_id"]) <= mine
        assert set(lists.commitment_sentences_detail(demo, None, None, cohort=cohort)["project_id"]) <= mine
        assert set(lists.packages_detail(demo, cohort=cohort)["project_id"]) <= mine
        for level in ("project_flags", "project", "commitment", "sentence"):
            assert set(downloads.download(demo, level, cohort=cohort)["project_id"]) <= mine
        assert len(downloads.download(demo, "package", cohort=cohort)) == len(lists.packages_detail(demo, cohort=cohort))
        f = lists.families(demo, cohort=cohort)
        assert f["family_commitments"].max() <= a["commitment_id"].nunique()
    whole = lists.commitment_detail(demo)
    parts = [lists.commitment_detail(demo, cohort=c) for c in both]
    assert sum(len(x) for x in parts) == len(whole) and not set(parts[0]["commitment_id"]) & set(parts[1]["commitment_id"])
    assert lists.families(demo)["family_commitments"].max() >= lists.families(demo, cohort="digital")["family_commitments"].max()
    with pytest.raises(TypeError):
        lists.commitment_detail(demo, cohrt="digital")                       # a misspelt cohort still fails


def test_a_sector_list_is_a_cohort_too_whatever_the_set(demo):
    projects = lists.projects(demo)
    listed = lists.cohorts(demo)
    assert set(listed.loc[listed["kind"] == "set", "value"]) == set(projects["cohort_set"])
    assert listed.set_index("value")["label"].to_dict()["sectoral"] == "Sectoral projects"
    sectors = listed.loc[listed["kind"] == "sector"]
    assert sectors["label"].str.endswith("sector projects").all()
    assert len(sectors) and sectors["value"].str.startswith("sector:").all()
    for value, n in zip(sectors["value"], sectors["projects"]):
        mine = set(lists.projects(demo, cohort=value)["project_id"])
        assert len(mine) == n and mine < set(projects["project_id"])
        assert set(lists.commitment_detail(demo, cohort=value)["project_id"]) <= mine
        assert set(lists.packages_detail(demo, cohort=value)["project_id"]) <= mine


def test_a_commitment_has_its_key_assets_types_instrument_and_procurement(demo):
    a = lists.commitment_detail(demo)
    assert list(a.columns) == COMMITMENT_COLUMNS and len(a) > 50 and a["commitment_id"].is_unique
    assert set(a["instrument"].dropna()) == {"investment", "policy"}
    assert set(a["commitment_key"]) == {"asset_type", "type", "paragraph"} and (a["n_sentences"] >= 1).all()
    keyed = a[a["commitment_key"] == "asset_type"]
    assert keyed["asset_id"].notna().all() and keyed["subtype_id"].notna().all()
    assert (keyed["subtype_id"] != "unspecified").all() and (a[a["commitment_key"] == "asset_type"]["instrument"]
                                                               != "policy").all()
    assert (a[a["commitment_key"] == "paragraph"]["commitment_label"] == "Sentences of one paragraph").all()
    has_asset = a["asset_id"].notna()
    assert has_asset.any() and (~has_asset).any()
    assert (a[has_asset].apply(lambda r: r["asset_column"].startswith(r["asset_name"]), axis=1)).all()
    assert (a[~has_asset]["asset_column"] == "none").all()   # policy is an instrument, never an asset
    assert (a["instrument"] == "policy")[~has_asset].any()                         # policy with no asset exists
    assert (a["n_types"] == 0).any() and a["has_proposed_type"].any() and (a["n_assets"] == 2).any()
    assert a[a["asset2_id"].notna()]["asset2_name"].notna().all()
    assert (a["linked_packages"] > 0).any()
    assert set(a["best_link_level"].dropna()) <= {"strong", "type_and_component", "type", "component", "asset"}
    assert {"strong", "asset"} <= set(a["best_link_level"].dropna())
    assert (a["strong_packages"] <= a["linked_packages"]).all()
    assert a.loc[a["linked_packages"] == 0, "best_link_level"].isna().all()
    assert a["first_document_date"].notna().all()


def test_commitment_filters_choose_rows_and_a_misspelt_one_fails(demo):
    a = lists.commitment_detail(demo)
    pol = lists.commitment_detail(demo, instrument="policy")
    assert 0 < len(pol) < len(a) and set(pol["instrument"]) == {"policy"}
    one = lists.commitment_detail(demo, project=a["project_id"].iloc[0])
    assert set(one["project_id"]) == {a["project_id"].iloc[0]}
    assert len(lists.commitment_detail(demo, project=list(a["project_id"].unique()[:2]))) == a["project_id"].isin(a["project_id"].unique()[:2]).sum()
    asset = a["asset_id"].dropna().iloc[0]
    sub = lists.commitment_detail(demo, asset=asset)
    assert len(sub) and ((sub["asset_id"] == asset) | (sub["asset2_id"] == asset)).all()
    assert (lists.commitment_detail(demo, type="(no type)")["n_types"] == 0).all()
    assert (lists.commitment_detail(demo, asset="(no asset)")["n_assets"] == 0).all()
    t = a[a["n_types"] > 0]["type_ids"].iloc[0].split("; ")[0]
    typed = lists.commitment_detail(demo, type=t)["type_ids"]
    assert len(typed) and all(t in s.split("; ") for s in typed)
    st = a["subtype_id"].dropna().iloc[0]
    assert len(lists.commitment_detail(demo, asset_type=st)) > 0
    assert set(lists.commitment_detail(demo, region=a["region"].iloc[0])["region"]) == {a["region"].iloc[0]}
    assert set(lists.commitment_detail(demo, country=a["country_code"].iloc[0])["country_code"]) == {a["country_code"].iloc[0]}
    assert set(lists.commitment_detail(demo, measure="cra")["label_set"]) <= {"cra"}
    assert set(lists.commitment_detail(demo, family="cloud_data")["family"].str.contains("cloud_data")) == {True}
    assert lists.commitment_detail(demo, family="no such family").empty and list(lists.commitment_detail(demo, family="x").columns) == COMMITMENT_COLUMNS
    assert set(lists.commitment_detail(demo, key="paragraph")["commitment_key"]) == {"paragraph"}
    with pytest.raises(TypeError):
        lists.commitment_detail(demo, instrumnt="policy")


def test_the_sentences_of_commitments_come_with_their_strength_inputs_and_page(demo):
    a = lists.commitment_detail(demo, measure="cra")
    s = lists.commitment_sentences_detail(demo, a["commitment_id"])
    # n_sentences counts a sentence printed word for word in several documents once; the rows keep each printing
    distinct = s.groupby("commitment_id")["text"].nunique()
    assert distinct.to_dict() == a.set_index("commitment_id")["n_sentences"].to_dict()
    assert len(s) >= a["n_sentences"].sum() and set(s["commitment_id"]) == set(a["commitment_id"])
    for col in ("text", "document_kind", "document_date", "page_number", "pdf_url", "section_title", "score_first",
                "paragraph_id", "unit_id", "second_grade", "score_context"):
        assert col in s
    assert s["text"].str.len().gt(20).all() and set(s["document_kind"]) <= {"pad", "additional_financing", "restructuring"}
    assert s["pdf_url"].str.contains("#page=").all() and "decided_by" not in s
    assert ((s["score_first"] + s["score_context"]) / 2 >= 0.6).all() and (s["second_grade"] >= 2).all()
    same = lists.commitment_sentences_detail(demo, None, None, measure="cra")                  # by the filters instead
    assert sorted(same["unit_id"]) == sorted(s["unit_id"])
    assert lists.commitment_sentences_detail(demo, []).empty and lists.commitment_sentences_detail(demo, ["no such one"]).empty


def test_packages_carry_every_procurement_field_and_what_they_serve(demo):
    p = lists.packages_detail(demo)
    assert len(p) > 20 and p["package_id"].is_unique
    for col in ("package_number", "description", "component_name", "category", "method_code", "method_name",
                "market_approach", "estimated_amount_usd", "actual_amount_usd", "contract_amount_usd", "planned_date",
                "revised_date", "notice_date", "notice_deadline", "signed_date", "supplier", "supplier_country",
                "plan_document_id", "plan_disclosure_date", "package_status", "stage", "link_strength", "measure_names",
                "commitment_ids", "commitment_labels", "asset_names", "country_name", "project_name", "link_level",
                "link_rank", "is_cancelled", "is_generic", "asset_type_ids"):
        assert col in p, col
    assert set(p["link_strength"]) <= {"strong", "asset"} and {"strong", "asset"} <= set(p["link_strength"])
    signed = p[p["signed_date"].notna()]
    assert len(signed) and signed["supplier"].notna().all() and signed["supplier_country"].notna().all()
    assert p["package_number"].notna().all() and p["plan_document_id"].notna().all()
    strong = p[p["link_strength"] == "strong"]
    assert (strong["measure_ids"] != "").all() and (p["n_commitments"] > 0).all()
    assert (strong["link_level"] == "strong").all() and list(p["link_rank"]) == sorted(p["link_rank"])
    ids = set(lists.commitment_detail(demo)["commitment_id"])
    assert {x for s in p["commitment_ids"] for x in s.split("; ")} <= ids
    coming = lists.packages_detail(demo, status="Coming up")
    assert len(coming) and set(coming["stage"]) == {"Coming up"}
    assert set(lists.packages_detail(demo, strength="asset")["link_strength"]) == {"asset"}
    m = strong["measure_ids"].iloc[0].split("; ")[0]
    assert len(lists.packages_detail(demo, measure=m)) > 0
    one = lists.packages_detail(demo, project=p["project_id"].iloc[0])
    assert set(one["project_id"]) == {p["project_id"].iloc[0]}
    assert lists.packages_detail(demo, family="no such family").empty


def test_downloads_have_fixed_columns_whatever_the_filters(demo):
    for level in downloads.DOWNLOAD_LEVELS:
        full = downloads.download(demo, level, "climate")
        narrow = downloads.download(demo, level, "climate", instrument="policy", region="Africa")
        assert list(full.columns) == list(narrow.columns) and len(narrow) <= len(full)
        if level != "project_flags":
            assert list(full.columns) == downloads.DOWNLOAD_COLUMNS[level]
    flags = downloads.download(demo, "project_flags", "climate")
    climate = lists.families(demo).query("family == 'climate'")["label_set"].tolist()
    assert set(climate) <= set(flags.columns) and len(flags.columns) == 6 + len(climate)
    assert set(flags[climate].stack().unique()) <= {0, 1} and flags[climate].sum().sum() > 0
    proj = downloads.download(demo, "project", "climate")
    acts = downloads.download(demo, "commitment", "climate")
    assert proj["commitments"].sum() == len(acts) and proj["investment"].sum() + proj["policy"].sum() <= len(acts)
    assert len(downloads.download(demo, "project")) == len(flags) == len(lists.projects(demo))
    # sentences counts distinct wordings (the summary's definition); the sentence download lists every copy
    sents = downloads.download(demo, "sentence", "climate")
    wordings = sents.assign(w=sents["sentence"].str.lower().str.split().str.join(" "))
    assert wordings.drop_duplicates(["commitment_id", "w"]).shape[0] == acts["sentences"].sum() <= len(sents)
    only = downloads.download(demo, "project_flags", "climate", measure="cra")
    assert len(only) and (only["cra"] == 1).all() and len(only) < len(flags)
    # a measure filter keeps that measure's commitments only, so no other measure is flagged
    assert (only[[c for c in climate if c != "cra"]] == 0).all().all()
    with pytest.raises(ValueError):
        downloads.download(demo, "nonsense")


def test_the_notes_say_what_each_column_means_and_carry_the_standing_statements(demo):
    for level in downloads.DOWNLOAD_LEVELS:
        df = downloads.download(demo, level, "climate", instrument="policy")
        notes = downloads.download_notes(demo, level, "climate", {"instrument": "policy", "region": None})
        assert list(notes.columns) == ["section", "item", "text"]
        cols = notes[notes["section"] == "Column"]
        assert list(cols["item"]) == list(df.columns) and cols["text"].str.len().gt(10).all()
        assert set(notes[notes["section"] == "Measure"]["item"]) == set(
            lists.families(demo).query("family == 'climate'")["label_set"])
        assert notes[notes["section"] == "Measure"]["text"].str.len().gt(40).all()
        assert notes[notes["section"] == "Filter"][["item", "text"]].values.tolist() == [
            ["family", "climate"], ["instrument", "policy"]]
        assert notes[notes["section"] == "Data date"]["text"].str.match(r"\d{4}-\d{2}-\d{2}").all()
        assert notes[notes["section"] == "Statement"]["text"].tolist() == list(downloads.STATEMENTS)
    assert downloads.download_notes(demo, "commitment")[lambda d: d["section"] == "Filter"]["item"].tolist() == ["none"]


def test_the_new_readers_take_a_store_the_pipeline_published(pg, corpus, fake_model, fake_chat):
    q = published_query(pg, corpus)
    a = lists.commitment_detail(q)
    assert list(a.columns) == COMMITMENT_COLUMNS and set(a["project_id"]) == {"P1"} and len(a) >= 1
    assert set(a["asset_column"]) <= {"Mobile networks", "Fibre networks", "Mobile networks + Fibre networks", "none"}
    s = lists.commitment_sentences_detail(q, a["commitment_id"])
    assert len(s) == a["n_sentences"].sum() and s["text"].notna().all() and s["pdf_url"].notna().all()
    f = lists.families(q)
    assert "cra" in f["label_set"].tolist() and f["measure_commitments"].max() == len(a)
    for level in downloads.DOWNLOAD_LEVELS:
        assert len(downloads.download(q, level)) >= 1, level
    assert downloads.download(q, "commitment").shape[0] == len(a)
    assert lists.packages_detail(q)["package_id"].tolist() == ["P1-1"]
    assert downloads.download_notes(q, "project")["section"].eq("Statement").sum() == 3
    empty = lists.commitment_detail(q, instrument="policy")
    assert empty.empty and list(empty.columns) == COMMITMENT_COLUMNS
    assert lists.commitment_sentences_detail(q, ["x"]).empty and lists.packages_detail(q, family="no such family").empty
    flags = downloads.download(q, "project_flags", project="no such project")        # no rows, the columns all the same
    assert flags.empty and list(flags.columns)[6:] == ["cra"]
    assert downloads.download(q, "project_flags")["cra"].tolist() == [1]


def test_a_package_is_read_inside_the_filters_so_it_never_names_a_measure_it_only_shares_an_asset_with(demo):
    every = lists.packages_detail(demo)
    mixed = every[(every["link_strength"] == "strong")
                  & (every["linked_measure_ids"].str.split("; ").map(set)
                     != every["measure_ids"].str.split("; ").map(set))]
    assert len(mixed)                       # a package that names one measure and shares an asset with another
    row = mixed.iloc[0]
    other = sorted(set(row["linked_measure_ids"].split("; ")) - set(row["measure_ids"].split("; ")))[0]
    one = lists.packages_detail(demo, measure=other, package_id=row["package_id"]).iloc[0]
    assert one["link_strength"] == "asset" and one["measure_ids"] == "" and one["linked_measure_ids"] == other
    for inst in ("investment", "policy"):
        p = lists.packages_detail(demo, instrument=inst)
        c = lists.commitment_detail(demo, instrument=inst)
        ids = set(c["commitment_id"])
        assert len(p) and all(set(x.split("; ")) <= ids for x in p["commitment_ids"])


def test_the_stage_order_and_the_words_the_app_shows_are_the_readers(demo):
    assert lists.STAGE_URGENCY[0] == "Coming up" and set(lists.STAGE_URGENCY) == set(lists.STAGES)
    assert set(lists.LINK_WORDS) == set(lists.packages_detail(demo)["link_strength"].dropna())


@pytest.fixture
def demo_pg(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


@pytest.mark.parametrize("instrument", ["investment", "policy"])
@pytest.mark.parametrize("linked_only", [True, False])
def test_instrument_alone_matches_the_full_path(demo_pg, instrument, linked_only):
    q = query(demo_pg)
    every = [r[0] for r in db.rows(demo_pg, f"SELECT DISTINCT type_id FROM {db.SCHEMA}.measure_types")]
    every.append(lists.NO_TYPE)
    compared = 0
    for family in [None] + sorted({f for (f,) in db.rows(demo_pg, f"SELECT DISTINCT family FROM {db.SCHEMA}.labels "
                                                               "WHERE family IS NOT NULL")}):
        for status in (None, "Coming up"):
            extra = {"status": status} if status else {}
            fast = lists._packages(q, family, linked_only, {"instrument": instrument, **extra})
            # a type filter that every commitment meets forces the full path: the commitments' reading
            full = lists._packages(q, family, linked_only, {"instrument": instrument, "type": every, **extra})
            pd.testing.assert_frame_equal(fast.reset_index(drop=True), full.reset_index(drop=True))
            compared += len(fast)
    assert compared, "every path compared was empty"
    both = lists._packages(q, None, linked_only, {})
    some = lists._packages(q, None, linked_only, {"instrument": instrument})
    assert 0 < len(some) <= len(both)


def test_a_project_counts_only_with_a_document_read_wherever_it_is_read(demo_pg):
    """The package list left out the document test that every other list applied."""
    s = db.SCHEMA
    q = query(demo_pg)
    pid = lists.packages_detail(q)["project_id"].iloc[0]
    demo_pg.execute(f"UPDATE {s}.projects SET lending_instrument = 'Investment Project Financing' "
                    "WHERE project_id = %s", (pid,))
    demo_pg.execute(f"UPDATE {s}.documents SET project_ids = array_remove(project_ids, %s)", (pid,))
    assert pid not in set(lists.projects(q)["project_id"])
    assert pid not in set(lists.packages_detail(q)["project_id"])
    assert pid not in set(downloads.download(q, "project")["project_id"])


def test_the_stage_map_is_the_views_and_still_ahead_is_read_from_them(demo_pg):
    from wbg_portfolio.publish import views
    assert lists.STAGE_OF_STATUS is views.STAGE_OF_STATUS and lists.STAGES is views.STAGES
    p = lists.packages_detail(query(demo_pg))
    want = p["package_status"].isin(views.STILL_AHEAD) & p["next_date"].notna()
    assert want.any() and (p["is_still_ahead"] == want).all()
    assert set(p.loc[p["is_still_ahead"], "stage"]) == {"Coming up"}
