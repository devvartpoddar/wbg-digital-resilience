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

from fixtures import publish_demo, published_query, query


def test_stage_names():
    assert lists.stage("Cancelled") == lists.DROPPED == "Package dropped"
    assert lists.stage("Overdue") == lists.stage("Tendered") == "Coming up"


def test_package_date_says_which_date():
    rows = pd.DataFrame({
        "package_id": ["a", "b", "c", "d"], "package_status": ["Planned", "Contract signed", "Overdue", "Cancelled"],
        "next_date": pd.to_datetime(["2030-01-01", None, None, None]),
        "due_date": pd.to_datetime(["2030-01-01", "2020-01-01", "2021-01-01", None]),
        "signed_date": pd.to_datetime([None, "2020-06-01", None, None])})
    p = lists.package_dates(rows).set_index("package_id")
    assert p.loc["a", "date_kind"] == "planned" and p.loc["b", "date_kind"] == "signed"
    assert p.loc["b", "date"] == pd.Timestamp("2020-06-01")
    assert p.loc["c", "date_kind"] == "was due" and pd.isna(p.loc["d", "date"]) and pd.isna(p.loc["d", "date_kind"])
    assert lists.package_dates(rows.iloc[0:0])["date"].empty


# ------------------------------------------------------------------ the redesigned dashboard
#
# The reader's commitment, sentence, package and download functions run against an invented
# dataset (tests/demo_seed.py) published into the test schema: the real tables, the real views.


@pytest.fixture
def demo(pg):
    return query(publish_demo(pg, 3, 14))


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
def demo_pg(pg):          # `demo` above is the seed-3 reader query; this is the shared seed-5 dataset
    return publish_demo(pg)


@pytest.mark.parametrize("instrument", ["investment", "policy"])
def test_instrument_alone_matches_the_full_path(demo_pg, instrument):
    q = query(demo_pg)
    every = [r[0] for r in db.rows(demo_pg, f"SELECT DISTINCT type_id FROM {db.SCHEMA}.measure_types")]
    every.append(lists.NO_TYPE)
    compared = 0
    for family in [None] + sorted({f for (f,) in db.rows(demo_pg, f"SELECT DISTINCT family FROM {db.SCHEMA}.labels "
                                                               "WHERE family IS NOT NULL")}):
        for status in (None, "Coming up"):
            extra = {"status": status} if status else {}
            fast = lists._packages(q, family, {"instrument": instrument, **extra})
            # a type filter that every commitment meets forces the full path: the commitments' reading
            full = lists._packages(q, family, {"instrument": instrument, "type": every, **extra})
            pd.testing.assert_frame_equal(fast.reset_index(drop=True), full.reset_index(drop=True))
            compared += len(fast)
    assert compared, "every path compared was empty"
    both = lists._packages(q, None, {})
    some = lists._packages(q, None, {"instrument": instrument})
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
    s = db.SCHEMA                       # the views read the day it is: one linked package is planned 90 days on from it
    ahead = lists.packages_detail(query(demo_pg))["package_id"].iloc[0]
    demo_pg.execute(f"DELETE FROM {s}.notices WHERE package_id = %s", (ahead,))
    demo_pg.execute(f"DELETE FROM {s}.awards WHERE package_id = %s", (ahead,))
    demo_pg.execute(f"UPDATE {s}.packages SET status = 'Pending', in_latest_plan = true, revised_date = NULL, "
                    "planned_date = current_date + 90 WHERE package_id = %s", (ahead,))
    p = lists.packages_detail(query(demo_pg))
    assert p.loc[p["package_id"] == ahead, "is_still_ahead"].all()
    want = p["package_status"].isin(views.STILL_AHEAD) & p["next_date"].notna()
    assert want.any() and (p["is_still_ahead"] == want).all()
    assert set(p.loc[p["is_still_ahead"], "stage"]) == {"Coming up"}


def test_a_measure_with_no_family_reads_the_one_word_the_pages_use(pg, demo):
    db.execute(pg, f"UPDATE {db.SCHEMA}.labels SET family = NULL WHERE label_set = 'cra'")
    pg.commit()
    f = lists.families(demo)
    assert lists.NO_FAMILY in set(f["family"]) and "cra" in set(f.loc[f["family"] == lists.NO_FAMILY, "label_set"])


def test_a_project_s_components_and_documents_come_in_one_order_every_time(demo):
    for pid in lists.projects(demo)["project_id"].head(5):
        a, b = lists.project(demo, pid), lists.project(demo, pid)
        for part in ("components", "documents"):
            pd.testing.assert_frame_equal(a[part], b[part])


def test_the_cohort_names_the_no_asset_words_and_the_instrument_words_are_the_one_list(demo_pg):
    from wbg_portfolio.publish import views
    from wbg_portfolio.shared.selection import COHORT_SETS
    assert lists.COHORT_NAMES == {k: name for k, (name, _) in COHORT_SETS.items()}
    assert lists.NO_ASSET is views.NO_ASSET and lists.NO_TYPE is views.NO_TYPE
    assert lists.STAGE_URGENCY is views.STAGE_URGENCY and lists.NO_LINK == "No package linked"
    q = query(demo_pg)
    df = lists.commitments(q)
    assert (df["asset_name"] == lists.NO_ASSET).any() and (df["type_name"] == lists.NO_TYPE).any()
    # the filters take the same words the frames show
    none_asset = lists.commitment_detail(q, asset=lists.NO_ASSET)
    assert len(none_asset) and (none_asset["n_assets"] == 0).all()
    none_type = lists.commitment_detail(q, type=lists.NO_TYPE)
    assert len(none_type) and (none_type["n_types"] == 0).all()


def test_a_place_is_the_country_or_the_region_of_a_regional_project_in_the_frames_and_in_sql(demo_pg):
    q = query(demo_pg)
    frame = pd.DataFrame({"country_name": ["Kenya", None], "region": ["Africa", "Africa"], "is_regional": [False, True]})
    assert lists.place(frame)["place"].tolist() == ["Kenya", "Africa"]
    detail = lists.commitment_detail(q)
    assert (detail["place"] == detail["country_name"].where(~detail["is_regional"], detail["region"])).all()
    assert lists.packages_detail(q)["place"].notna().all()


def test_the_instrument_filter_keeps_that_instrument_only_and_the_sql_filter_agrees(demo_pg):
    df = pd.DataFrame({"instrument": [lists.INVESTMENT, lists.POLICY, None]})
    assert len(lists.of_instrument(df, None)) == 3
    assert lists.of_instrument(df, lists.POLICY)["instrument"].tolist() == [lists.POLICY]
    q = query(demo_pg)
    for i in (lists.INVESTMENT, lists.POLICY):
        assert set(lists.commitment_detail(q, instrument=i)["instrument"]) == {i}
        assert len(lists.commitment_detail(q, instrument=i)) == len(lists.of_instrument(lists.commitments(q), i))


def test_a_link_is_strong_or_the_same_asset_in_the_frame_and_in_the_words(demo_pg):
    q = query(demo_pg)
    assert set(lists.LINK_WORDS) == {lists.STRONG, lists.SAME_ASSET}
    p = lists.packages_detail(q)
    assert set(p["link_strength"].dropna()) == {lists.STRONG, lists.SAME_ASSET}
    assert set(lists.packages_detail(q, strength=lists.STRONG)["link_strength"]) == {lists.STRONG}


def test_components_are_ordered_by_number_not_by_text():
    numbers = ["10", "2", "1.10", "1.2", "1", "A", None]
    assert sorted(numbers, key=lists._number_order) == ["1", "1.2", "1.10", "2", "10", "A", None]
