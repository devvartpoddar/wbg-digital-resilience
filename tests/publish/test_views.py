"""Views 07 (similar_units) and 18 (similar_projects) really run on the invented dataset of
tests/demo_seed.py. Where pgvector is absent, a stand-in gives float8[] embeddings a cosine distance
operator <=> in the test's own schema (put first on the search path), so the SQL is executed, not
skipped."""
import pytest

from wbg_portfolio.shared import db
from wbg_portfolio.publish import views

from fixtures import publish_demo


STAND_IN = """
CREATE FUNCTION {s}.cosdist(a float8[], b float8[]) RETURNS float8 LANGUAGE sql IMMUTABLE AS
$$ SELECT 1 - (SELECT sum(x * y) FROM unnest(a, b) t(x, y))
               / (sqrt((SELECT sum(x * x) FROM unnest(a) x)) * sqrt((SELECT sum(y * y) FROM unnest(b) y))) $$;
CREATE OPERATOR {s}.<=> (LEFTARG = float8[], RIGHTARG = float8[], FUNCTION = {s}.cosdist);
"""


@pytest.fixture
def demo(pg, monkeypatch):
    s = db.SCHEMA
    has_vector = db.one(pg, "SELECT count(*) FROM pg_extension WHERE extname = 'vector'")[0] > 0
    finish = views.finish

    def with_vectors(conn, log=print):
        typ = "vector(3)" if has_vector else "float8[]"
        if not has_vector:
            conn.execute(STAND_IN.format(s=s))
            conn.execute(f"SET search_path = {s}, public")
        # three-number embeddings, the same for sentences of the same measure, so near units share a measure
        conn.execute(f"""CREATE TABLE {s}.sentence_vectors AS
            SELECT unit_id, paragraph_id, ARRAY[project_id] AS project_ids,
                   (ARRAY[1 + (hashtext(label_set) % 7 + 7) % 7, 1 + length(unit_id) % 3, 1])::{typ}
                     AS embedding
            FROM (SELECT DISTINCT ON (f.unit_id) f.unit_id, f.paragraph_id, f.label_set, pp.project_id
                  FROM {s}.measure_findings f JOIN {s}.paragraph_projects pp USING (paragraph_id)
                  ORDER BY f.unit_id, f.label_set, pp.project_id) x""")
        return finish(conn, log=log)
    monkeypatch.setattr(views, "finish", with_vectors)
    logged = []
    publish_demo(pg, 3, 14, log=logged.append)           # not the shared `demo`: views.finish is patched above to add vectors
    assert not any("skipped (no sentence_vectors" in line for line in logged)
    return pg


def test_similar_units_and_similar_projects_run(demo):
    s = db.SCHEMA
    u = db.one(demo, f"SELECT unit_id FROM {s}.sentence_vectors ORDER BY unit_id LIMIT 1")[0]
    near = db.rows(demo, f"SELECT unit_id, distance FROM {s}.similar_units(%s, 5)", (u,))
    assert len(near) == 5 and all(d is not None for _, d in near)
    assert [d for _, d in near] == sorted(d for _, d in near)


def test_has_same_commitment_is_true_for_a_project_with_the_same_key(demo):
    s = db.SCHEMA
    rows, same, expected = 0, 0, 0
    for (cid,) in db.rows(demo, f"SELECT commitment_id FROM {s}.commitments WHERE commitment_key <> 'paragraph'"):
        for r in db.rows(demo, f"SELECT project_id, has_same_commitment FROM {s}.similar_projects(%s, 50)", (cid,)):
            rows += 1
            same += bool(r[1])
            expected += db.one(demo, f"""
                SELECT EXISTS (SELECT 1 FROM {s}.commitments o, {s}.commitments c
                  WHERE c.commitment_id = %s AND o.project_id = %s AND o.label_set = c.label_set
                    AND o.commitment_key = c.commitment_key
                    AND coalesce(o.asset_id, '') = coalesce(c.asset_id, '')
                    AND coalesce(o.subtype_id, '') = coalesce(c.subtype_id, '')
                    AND coalesce(o.type_id, '') = coalesce(c.type_id, ''))""", (cid, r[0]))[0]
    assert rows and expected, "the demo has projects near a commitment that hold the same key"
    assert same == expected


@pytest.fixture
def plain(pg):
    return publish_demo(pg)


def test_the_lists_written_once_in_python_are_the_views_functions(plain):
    from wbg_portfolio.decide import links
    s = db.SCHEMA
    for status, stage in views.STAGE_OF_STATUS.items():
        assert db.one(plain, f"SELECT {s}.package_stage(%s)", (status,))[0] == stage
    assert db.one(plain, f"SELECT {s}.package_stage('anything else')")[0] == "No package linked"
    for rank, level in enumerate(links.LINK_LEVELS, 1):
        assert db.one(plain, f"SELECT {s}.link_level(%s)", (rank,))[0] == level
    ahead = lambda st, d: db.one(plain, f"SELECT {s}.is_still_ahead(%s, %s::date)", (st, d))[0]   # noqa: E731
    assert ahead("Planned", "2030-01-01") and ahead("Tendered", "2030-01-01")
    assert not ahead("Overdue", None) and not ahead("Planned", None)
    assert db.one(plain, f"SELECT count(*) FROM {s}.upcoming_packages "
                         f"WHERE NOT {s}.is_still_ahead(package_status, next_date)")[0] == 0


def _copy_to(conn, s, table, where, label_set):
    """A copy of a table's rows under another measure (and a commitment of its own): a sentence kept
    for two measures."""
    conn.execute(f"CREATE TEMP TABLE t AS SELECT * FROM {s}.{table} WHERE {where}")
    conn.execute("UPDATE t SET label_set = %s" + (", commitment_id = commitment_id || '-copy'"
                                                   if table != "measure_findings" else ""), (label_set,))
    conn.execute(f"INSERT INTO {s}.{table} SELECT * FROM t")
    conn.execute("DROP TABLE t")


def test_the_overlap_views_count_on_the_commitments_base(plain):
    """A sentence of a project that does not count (not Investment Project Financing) is in no
    commitment, so it is in no overlap or near-copy count either."""
    s = db.SCHEMA
    (a, b), = db.rows(plain, f"SELECT min(label_set), max(label_set) FROM {s}.commitment_units")
    off, on = [r[0] for r in db.rows(plain, f"SELECT DISTINCT project_id FROM {s}.commitment_units "
                                            f"WHERE label_set = %s ORDER BY 1 LIMIT 2", (a,))]
    plain.execute(f"UPDATE {s}.projects SET lending_instrument = 'Development Policy Lending' "
                  "WHERE project_id = %s", (off,))
    for pid in (off, on):
        unit = db.one(plain, f"SELECT unit_id FROM {s}.commitment_units WHERE label_set = %s AND project_id = %s "
                             "ORDER BY unit_id LIMIT 1", (a, pid))[0]
        _copy_to(plain, s, "measure_findings", f"label_set = '{a}' AND unit_id = '{unit}'", b)
        _copy_to(plain, s, "commitment_members", f"label_set = '{a}' AND unit_id = '{unit}'", b)
        _copy_to(plain, s, "commitments", f"commitment_id IN (SELECT commitment_id FROM {s}.commitment_members "
                                          f"WHERE label_set = '{a}' AND unit_id = '{unit}')", b)
    views.finish(plain, log=lambda *_: None)
    assert db.one(plain, f"SELECT shared_units FROM {s}.measure_overlap WHERE label_set_a = %s AND label_set_b = %s",
                  (a, b))[0] == 1
    counted = {r[0] for r in db.rows(plain, f"SELECT project_id FROM {s}.counted_projects")}
    near = {r[0] for r in db.rows(plain, f"SELECT DISTINCT project_id FROM {s}.unit_wording_overlap")}
    assert off not in counted and on in counted and near and near <= counted


RETIRED = ("notices_with_package", "awards_with_package", "latest_plan_packages", "paragraph_project_links",
           "paragraph_grades_with_text", "search_paragraphs_with_text", "package_assets_in_context",
           "commitment_evidence", "commitment_package_links_in_context", "documents_distinct")


def test_a_store_holding_a_retired_view_loses_it_at_publish(plain):
    s = db.SCHEMA
    for name in RETIRED:
        plain.execute(f"CREATE VIEW {s}.{name} AS SELECT 1 AS one")
    views.finish(plain, log=lambda *_: None)
    left = [n for n in RETIRED if db.one(plain, "SELECT to_regclass(%s)", (f"{s}.{n}",))[0]]
    assert left == []


@pytest.mark.parametrize("name", ["commitment_package_status", "commitment_summary"])
def test_a_store_that_holds_a_view_materialized_is_published_over(plain, name):
    """The store on the box was published when these two were materialized views; DROP VIEW refuses one."""
    s = db.SCHEMA
    plain.execute(f"DROP VIEW {s}.{name} CASCADE")
    plain.execute(f"CREATE MATERIALIZED VIEW {s}.{name} AS SELECT 1 AS one")
    views.finish(plain, log=lambda *_: None)
    kind = db.one(plain, "SELECT relkind FROM pg_class WHERE oid = %s::regclass", (f"{s}.{name}",))[0]
    assert kind == "v"


def test_the_dashboard_settings_hold_only_what_something_reads(plain):
    cols = {r[0] for r in db.rows(plain, "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass "
                                         "AND attnum > 0 AND NOT attisdropped", (f"{db.SCHEMA}.dashboard_settings",))}
    assert cols == {"ipf_only", "package_link_min_probability", "near_copy_share", "band_low", "band_context",
                    "band_second_grade", "digital_floor", "link_asset_yes", "floor_default", "floor_types",
                    "asset_floor", "embedding_model", "embedding_dimensions", "chat_model"}


def test_a_key_that_cannot_be_added_stops_the_publish_naming_the_table_and_the_duplicate(pg):
    s = db.SCHEMA
    pg.execute(f"CREATE TABLE {s}.flags (flag_id text)")
    pg.execute(f"INSERT INTO {s}.flags VALUES ('a'), ('a'), ('b')")
    with pytest.raises(SystemExit, match=r"primary key \(flag_id\) of flags.*2 rows share the key.*'a'"):
        views._add_key(pg, "flags", ("flag_id",))
    pg.execute(f"DELETE FROM {s}.flags WHERE flag_id = 'a'")
    views._add_key(pg, "flags", ("flag_id",))


# ---------------------------------------------------------------- one definition of each word

def _view_sql_lines():
    """(file, line) of every line of sql/views that is not a comment."""
    import glob, os
    for path in sorted(glob.glob(os.path.join(views.ROOT, "sql", "views", "*.sql"))):
        for line in open(path, encoding="utf-8"):
            if not line.lstrip().startswith(("--", "'")):          # a COMMENT ON text starts with a quote
                yield os.path.basename(path), line


def test_no_view_file_spells_a_status_a_stage_or_a_no_asset_word_the_lists_hold():
    words = [w for w, _ in views.STATUSES.values()] + [views.NO_PACKAGE, views.NO_ASSET, views.NO_TYPE,
                                                       *views.PLAN_STATUS.values(), *views.STAGES]
    spelt = [(f, w) for f, line in _view_sql_lines() for w in words if f"'{w}'" in line]
    assert spelt == []


def test_every_package_status_the_rule_returns_is_in_the_one_list_and_the_order_view_follows_it(plain):
    import itertools
    s = db.SCHEMA
    day = "2026-06-01"
    got = set()
    for ps, lp, due, hn, sg in itertools.product(
            ["Completed", "Signed", "Under Implementation", "Canceled", "Terminated", "Pending", "", None],
            [True, False, None], [None, "2026-01-01", "2027-01-01"], [True, False], [None, "2026-02-02"]):
        got.add(db.one(plain, f"SELECT {s}.package_status_on(%s, %s, %s::date, %s, %s::date, %s::date)",
                       (ps, lp, due, hn, sg, day))[0])
    assert got == {word for word, _ in views.STATUSES.values()}
    order = db.rows(plain, f"SELECT status_rank, package_status FROM {s}.package_status_order ORDER BY 1")
    assert order == [(rank, word) for rank, (word, _) in enumerate(views.STATUSES.values(), 1)]
    stages = {r[0] for r in db.rows(plain, f"SELECT DISTINCT status FROM {s}.commitment_summary")}
    assert stages <= {word for word, _ in views.STATUSES.values()} | {views.NO_PACKAGE}


def test_the_no_asset_and_no_type_words_of_the_views_are_the_lists(plain):
    s = db.SCHEMA
    assert db.one(plain, f"SELECT count(*) FROM {s}.commitment_summary WHERE asset_id = %s", (views.NO_ASSET,))[0] > 0
    assert db.one(plain, f"SELECT count(*) FROM {s}.commitment_summary WHERE type_id = %s", (views.NO_TYPE,))[0] > 0
    assert db.one(plain, f"SELECT count(*) FROM {s}.commitment_summary WHERE asset_id IN ('(no asset)') "
                         "AND %s <> '(no asset)'", (views.NO_ASSET,))[0] == 0


def test_the_stage_orders_hold_the_same_five_words_and_the_status_map_names_only_those():
    assert set(views.STAGE_URGENCY) == set(views.STAGES) and len(views.STAGES) == 5
    assert set(views.STAGE_OF_STATUS.values()) <= set(views.STAGES)


def test_the_cohort_sets_are_written_once_and_the_about_counts_and_the_column_comment_read_them(plain):
    from wbg_portfolio.shared.selection import COHORT_SETS
    s = db.SCHEMA
    counts = db.one(plain, f"SELECT counts FROM {s}.about_counts WHERE grp = 'projects'")[0]
    assert {f"set_{key}" for key in COHORT_SETS} <= set(counts)
    comment = db.one(plain, "SELECT col_description(%s::regclass, (SELECT attnum FROM pg_attribute "
                            "WHERE attrelid = %s::regclass AND attname = 'cohort_set'))",
                     (f"{s}.projects", f"{s}.projects"))[0]
    assert all(f"{key} ({what})" in comment for key, (_, what) in COHORT_SETS.items())


def test_the_summary_re_picks_a_package_s_notice_and_award_as_the_published_view_does(plain):
    """project_summary reads the cleaned tables (any selection, any day, before a publish), so it picks a
    package's latest notice and award itself; on the same rows and the same day it gives the view's status."""
    from wbg_portfolio.publish import project_summary
    s = db.SCHEMA
    text = lambda v: "" if v is None else str(v)                                    # noqa: E731
    packages = [{"package_id": r[0], "status": r[1], "in_latest_plan": {True: "true", False: "false", None: ""}[r[2]],
                 "planned_date": text(r[3]), "revised_date": text(r[4])}
                for r in db.rows(plain, f"SELECT package_id, status, in_latest_plan, planned_date, revised_date "
                                        f"FROM {s}.packages")]
    notices = [{"package_id": r[0], "notice_id": r[1], "publication_date": text(r[2]), "deadline_date": text(r[3])}
               for r in db.rows(plain, f"SELECT package_id, notice_id, publication_date, deadline_date FROM {s}.notices")]
    awards = [{"package_id": r[0], "contract_id": r[1], "signed_date": text(r[2])}
              for r in db.rows(plain, f"SELECT package_id, award_id, signed_date FROM {s}.awards")]
    today = db.one(plain, "SELECT current_date")[0].isoformat()        # the day the view itself reads
    mine = project_summary.package_stages(packages, notices, awards, today, conn=plain)
    view = {r[0]: (r[1], text(r[2])) for r in db.rows(plain, f"SELECT package_id, package_status, next_date "
                                                              f"FROM {s}.package_status")}
    assert len(mine) == len(view) > 100
    assert {k: (v[0], text(v[3])) for k, v in mine.items()} == view
