""""""
import glob, hashlib, os, re

from wbg_portfolio.publish import postgres, schema as S
from wbg_portfolio.shared import db
from wbg_portfolio.shared import join_keys
from wbg_portfolio.shared.paths import file_sha256
from wbg_portfolio.shared.paths import REPO as ROOT


# Where a package's procurement stands, in the words the app shows (the stage), from its package status
# (wbg.package_status). Written once here: the views' wbg.package_stage is made from it at publish and
# the reader (reader/lists.py) reads it, so a page, a download and the views agree on what is Coming up.
DROPPED = "Package dropped"
STAGES = ("Completed", "Under way", "Coming up", DROPPED, "No package linked")
STAGE_OF_STATUS = {
    "Contract completed": "Completed",
    "Under implementation": "Under way", "Contract signed": "Under way",
    "Overdue": "Coming up", "Planned": "Coming up", "Tendered": "Coming up",
    "Not in latest plan": DROPPED, "Cancelled": DROPPED,
    "No package found": "No package linked",
}
# Still ahead, the list to act on: these statuses with a next date (wbg.is_still_ahead). Coming up adds
# Overdue, whose date has passed.
STILL_AHEAD = ("Planned", "Tendered")


def _cancelled_sql():
    """The plan statuses that mean a package is cancelled (links.CANCELLED), as a SQL list: the views'
    wbg.is_cancelled and the published package_cancelled flag read the one list."""
    from wbg_portfolio.decide import links
    return ", ".join(_lit(x) for x in links.CANCELLED)


def _stage_sql():
    """STAGE_OF_STATUS as the SQL expression wbg.package_stage returns."""
    whens = " ".join(f"WHEN {_lit(k)} THEN {_lit(v)}" for k, v in STAGE_OF_STATUS.items())
    return f"CASE package_status {whens} ELSE 'No package linked' END"


def _placeholders():
    """{placeholder: SQL} the view files are filled with at publish: the lists written once in Python."""
    from wbg_portfolio.decide import links
    return {"{{cancelled_statuses}}": _cancelled_sql(),
            "{{stage_of_status}}": _stage_sql(),
            "{{still_ahead_statuses}}": ", ".join(_lit(x) for x in STILL_AHEAD),
            "{{link_levels}}": ", ".join(_lit(x) for x in links.LINK_LEVELS),
            "{{same_component_min_chars}}": str(int(join_keys.SAME_COMPONENT_MIN_CHARS))}


# ---------------------------------------------------------------- the views

def views_key(conn=None):
    """A hash of what finish() builds the views from: the view files, the
    panel values they read, and the schema's comments."""
    from wbg_portfolio.shared import control_panel
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(ROOT, "sql", "views", "*.sql"))):
        with open(f, "rb") as fh:
            h.update(os.path.basename(f).encode() + b"\0" + fh.read())
    h.update(repr(sorted(control_panel.settings().items())).encode())
    h.update(file_sha256(S.__file__).encode())
    h.update(repr(sorted(_placeholders().items())).encode())
    return h.hexdigest()[:24]


def _lit(text):
    return "'" + text.replace("'", "''") + "'"


def finish(conn, log=print):
    """Keys, comments, then every view file in order (each fatal when it
    fails: a view missing silently is worse than a load that stops)."""
    from wbg_portfolio.shared import control_panel
    for table, spec in S.TABLES.items():
        if not db.exists(conn, postgres.ident(table)):
            continue
        present = {r[0] for r in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped",
            (postgres.ident(table),))}
        if spec["key"] and all(c in present for c in spec["key"]) and not conn.execute(
                "SELECT 1 FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'p'",
                (postgres.ident(table),)).fetchone():
            try:
                with conn.transaction():
                    conn.execute(f'ALTER TABLE {postgres.ident(table)} ADD PRIMARY KEY ('
                                 + ", ".join(f'"{c}"' for c in spec["key"]) + ")")
            except Exception as exc:                                  # noqa: BLE001
                log(f"  key {table}: not added ({str(exc).splitlines()[0]})")
        conn.execute(f"COMMENT ON TABLE {postgres.ident(table)} IS {_lit(spec['comment'])}")
        for col, text in spec["columns"].items():
            if col in present:
                conn.execute(f'COMMENT ON COLUMN {postgres.ident(table)}."{col}" IS {_lit(text)}')
    vec = None
    if db.exists(conn, postgres.ident("sentence_vectors")):
        vec = conn.execute("SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE "
                           "attrelid = %s::regclass AND attname = 'embedding'",
                           (postgres.ident("sentence_vectors"),)).fetchone()[0]
    for path in sorted(glob.glob(os.path.join(ROOT, "sql", "views", "*.sql"))):
        with open(path, encoding="utf-8") as fh:
            sql = fh.read()
        if "sentence_vectors" in sql or "similar_units(" in sql:
            if not vec:
                log(f"  {os.path.basename(path)}: skipped (no sentence_vectors yet)")
                continue
            sql = sql.replace("{VECTOR}", vec)
        sql = re.sub(r"\{\{panel:([a-z0-9_.]+)\}\}", lambda m: control_panel.sql_value(m.group(1)), sql)
        for key, value in _placeholders().items():
            sql = sql.replace(key, value)
        if db.SCHEMA != "wbg":
            sql = re.sub(r"\bwbg\.", db.SCHEMA + ".", sql).replace("'wbg'", f"'{db.SCHEMA}'")
        try:
            conn.execute(sql)
        except Exception as exc:                                      # noqa: BLE001
            raise SystemExit(f"{os.path.basename(path)}: {str(exc).splitlines()[0]}")
    store_about(conn, log=log)
    conn.execute(f"INSERT INTO {postgres.loads()} (table_name, source_sha256, row_count, loaded_at) VALUES "
                 f"('views', %s, 0, %s)", (views_key(), postgres.now()))


# ---------------------------------------------------------------- the About page

# The documents the dashboards count: those of a project that counts (wbg.counted_projects).
_SCOPE = """
    scope AS (SELECT project_id FROM wbg.counted_projects),
    docs AS (SELECT DISTINCT d.document_id FROM wbg.documents d
             JOIN scope ON scope.project_id = ANY (d.project_ids)),
    units AS (SELECT u.unit_id FROM wbg.search_units u JOIN docs USING (document_id))"""


# The About page's groups that count every sentence, score or package of the store: they change only at
# a publish, so the publish counts them once into wbg.about_counts (store_about) and the reader's about()
# reads that row (counting them live took about 12 s on 2026-12-02). The cheap groups are the reader's
# own and stay live (src/wbg_portfolio/reader/about.py).
ABOUT_COUNTS = {
    "projects": """
        SELECT count(*) AS cohort,
               count(*) FILTER (WHERE i.cohort_set = 'digital') AS set_digital,
               count(*) FILTER (WHERE i.cohort_set = 'digital_contributor') AS set_digital_contributor,
               count(*) FILTER (WHERE i.cohort_set = 'sectoral') AS set_sectoral,
               count(*) FILTER (WHERE h.documents_read > 0) AS with_document,
               count(*) FILTER (WHERE c.project_id IS NOT NULL) AS in_scope,
               count(*) FILTER (WHERE h.documents_read = 0 AND i.status = 'Pipeline') AS not_approved,
               count(*) FILTER (WHERE h.documents_read = 0 AND i.status IS DISTINCT FROM 'Pipeline'
                                AND i.lending_instrument IN ('Development Policy Lending',
                                                             'Program-for-Results Financing')) AS other_instrument,
               count(*) FILTER (WHERE h.documents_read > 0 AND c.project_id IS NULL) AS other_with_document
        FROM wbg.project_info i JOIN wbg.project_header h USING (project_id)
        LEFT JOIN wbg.counted_projects c USING (project_id)""",
    "text": "WITH" + _SCOPE + """
        SELECT (SELECT count(*) FROM docs) AS documents, (SELECT count(*) FROM units) AS sentences""",
    "measure_routes": "WITH" + _SCOPE + """,
        sc AS (SELECT s.item_id, min(s.round) AS first_round,
                      bool_or(s.route IN ('pattern', 'both')) AS pattern,
                      bool_or(s.route IN ('embedding', 'both')) AS similarity
               FROM wbg.scores s JOIN units ON units.unit_id = s.item_id
               WHERE s.kind = 'measure' GROUP BY s.item_id)
        SELECT count(*) AS graded, count(*) FILTER (WHERE first_round = 0) AS shortlisted,
               count(*) FILTER (WHERE first_round > 0) AS feedback_added,
               count(*) FILTER (WHERE similarity) AS by_similarity,
               count(*) FILTER (WHERE pattern) AS by_pattern FROM sc""",
    "asset_routes": "WITH" + _SCOPE + """,
        sc AS (SELECT s.item_id, min(s.round) AS first_round,
                      bool_or(s.route IN ('pattern', 'both')) AS pattern,
                      bool_or(s.route IN ('embedding', 'both')) AS similarity
               FROM wbg.scores s JOIN units ON units.unit_id = s.item_id
               WHERE s.kind = 'asset' GROUP BY s.item_id)
        SELECT count(*) AS graded, count(*) FILTER (WHERE first_round = 0) AS shortlisted,
               count(*) FILTER (WHERE first_round > 0) AS feedback_added,
               count(*) FILTER (WHERE similarity) AS by_similarity,
               count(*) FILTER (WHERE pattern) AS by_pattern FROM sc""",
    "measures": "WITH" + _SCOPE + """
        -- at_threshold: the sentences that pass the measure rule (the band rule), before the digital rule;
        -- kept: those that are also digital and count on the dashboards
        SELECT (SELECT count(DISTINCT f.unit_id) FROM wbg.measure_findings f JOIN docs USING (document_id)
                 WHERE f.was_sent_to_model AND f.passes_measure_rule) AS at_threshold,
               (SELECT count(DISTINCT unit_id) FROM wbg.commitment_units) AS kept,
               (SELECT count(DISTINCT u.unit_id) FROM wbg.commitment_units u
                 JOIN wbg.measure_findings f ON f.label_set = u.label_set AND f.unit_id = u.unit_id
                 WHERE cardinality(f.type_ids_above_threshold) > 0) AS with_type,
               (SELECT count(*) FROM wbg.commitment_summary) AS commitments,
               (SELECT count(DISTINCT project_id) FROM wbg.commitment_summary) AS commitment_projects""",
    "assets": "WITH" + _SCOPE + """
        SELECT count(DISTINCT a.unit_id) AS at_threshold
        FROM wbg.unit_assets a JOIN units USING (unit_id) WHERE a.asset_level = 'unit'""",
    "procurement": """
        WITH scope AS (SELECT project_id FROM wbg.counted_projects)
        SELECT (SELECT count(*) FROM wbg.packages p JOIN scope USING (project_id)) AS packages,
               (SELECT count(DISTINCT p.project_id) FROM wbg.packages p JOIN scope USING (project_id)) AS package_projects,
               (SELECT count(DISTINCT p.plan_document_id) FROM wbg.packages p JOIN scope USING (project_id)) AS plans,
               (SELECT count(*) FROM wbg.notices n JOIN scope USING (project_id)) AS notices,
               (SELECT count(*) FROM wbg.awards a JOIN scope USING (project_id)) AS contracts,
               (SELECT count(DISTINCT a.package_id) FROM wbg.package_assets a JOIN scope USING (project_id)) AS tested,
               (SELECT count(DISTINCT a.package_id) FROM wbg.package_assets a JOIN scope USING (project_id)
                 WHERE a.has_asset) AS with_asset,
               (SELECT count(DISTINCT package_id) FROM wbg.commitment_package_status) AS linked_packages,
               (SELECT count(*) FROM wbg.commitment_summary WHERE linked_packages > 0) AS linked_commitments""",
}


def _plain(v):
    """A count as JSON can hold it."""
    if v is None or (isinstance(v, float) and v != v):
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return int(f) if f.is_integer() else f


def store_about(conn, log=print):
    """Count the stored About groups and write them to wbg.about_counts, one row a group, replacing what
    was there. In the caller's transaction (the publish's, after the views)."""
    import json
    rows = []
    for name, statement in ABOUT_COUNTS.items():
        cur = conn.execute(db.in_schema(statement))
        row = cur.fetchone()
        cols = [d.name for d in cur.description]
        rows.append((name, json.dumps({} if row is None else {c: _plain(v) for c, v in zip(cols, row)})))
    t = db.in_schema("wbg.about_counts")
    conn.execute(f"CREATE TABLE IF NOT EXISTS {t} (grp text PRIMARY KEY, counts jsonb NOT NULL, "
                 "counted_at timestamptz NOT NULL DEFAULT now())")
    conn.execute(f"DELETE FROM {t}")
    with conn.cursor() as cur:
        cur.executemany(f"INSERT INTO {t} (grp, counts) VALUES (%s, %s::jsonb)", rows)
    conn.execute(f"COMMENT ON TABLE {t} IS 'The About page''s counts that read the whole store (views.ABOUT_COUNTS), "
                 "counted once at each publish by views.store_about so the page reads one row a group.'")
    log(f"  about counts: {len(rows)} groups stored")
