"""The views the app reads: keys and comments on the published tables, every file of sql/views in order,
and the About page's counts stored once per publish (docs/method/postgres.md). The lists the view files
share (package stages, cancelled statuses, link levels) are written once here and put into them."""
import glob, os, re

from wbg_portfolio.publish import postgres, schema as S
from wbg_portfolio.shared import db
from wbg_portfolio.shared.paths import REPO as ROOT
from wbg_portfolio.shared.selection import COHORT_SETS


# The package status words (wbg.package_status), written once with the stage each falls in (the words the
# app shows), in the order a commitment with several linked packages takes its status (rank = position;
# wbg.package_status_order). The views' package_status_on(), package_stage() and package_status_order are
# made from it at publish ({{status:<key>}}, {{stage_of_status}}, {{status_order}}), and the reader
# (reader/lists.py) reads the stage, so a page, a download and the views agree on what is Coming up.
COMPLETED, UNDER_WAY, COMING_UP, DROPPED, NO_LINK = ("Completed", "Under way", "Coming up", "Package dropped",
                                                      "No package linked")
# The stages in the order a page lists them, and in the order a commitment or sentence at several takes one
# (reader/lists.py STAGE_URGENCY: the first of these that it has): two jobs, so two orders of the same words.
STAGES = (COMPLETED, UNDER_WAY, COMING_UP, DROPPED, NO_LINK)
STAGE_URGENCY = (COMING_UP, UNDER_WAY, COMPLETED, DROPPED, NO_LINK)
STATUSES = {
    "overdue": ("Overdue", COMING_UP), "planned": ("Planned", COMING_UP), "tendered": ("Tendered", COMING_UP),
    "implementing": ("Under implementation", UNDER_WAY), "signed": ("Contract signed", UNDER_WAY),
    "completed": ("Contract completed", COMPLETED),
    "not_in_plan": ("Not in latest plan", DROPPED), "cancelled": ("Cancelled", DROPPED),
}
# What a commitment with no linked package reads (wbg.commitment_summary.status): the one status outside the order.
NO_PACKAGE = "No package found"
STAGE_OF_STATUS = {**{word: stage for word, stage in STATUSES.values()}, NO_PACKAGE: NO_LINK}
# What the dashboards call a commitment's asset or type when it names none (the views' asset_id, type_id,
# asset_name and type_name; the reader's frames and filters read the same words).
NO_ASSET = "(no asset)"
NO_TYPE = "(no type)"
# Still ahead, the list to act on: these statuses with a next date (wbg.is_still_ahead). Coming up adds
# Overdue, whose date has passed.
STILL_AHEAD = (STATUSES["planned"][0], STATUSES["tendered"][0])
# The plan's own words for a package (STEP's status) that settle it before any notice or award is read.
PLAN_STATUS = {"completed": "Completed", "signed": "Signed", "implementing": "Under Implementation"}


def _cancelled_sql():
    """The plan statuses that mean a package is cancelled (links.CANCELLED), as a SQL list: the views'
    wbg.is_cancelled and the published package_cancelled flag read the one list."""
    from wbg_portfolio.decide import links
    return ", ".join(_lit(x) for x in links.CANCELLED)


def _stage_sql():
    """STAGE_OF_STATUS as the SQL expression wbg.package_stage returns."""
    whens = " ".join(f"WHEN {_lit(k)} THEN {_lit(v)}" for k, v in STAGE_OF_STATUS.items())
    return f"CASE package_status {whens} ELSE {_lit(NO_LINK)} END"


def _status_order_sql():
    """The rows of wbg.package_status_order: the rank and the word of each status, in the order of STATUSES."""
    return ", ".join(f"({rank}, {_lit(word)})" for rank, (word, _) in enumerate(STATUSES.values(), 1))


def _placeholders():
    """{placeholder: SQL} the view files are filled with at publish: the lists written once in Python."""
    from wbg_portfolio.decide import links
    return {"{{cancelled_statuses}}": _cancelled_sql(),
            "{{stage_of_status}}": _stage_sql(),
            "{{status_order}}": _status_order_sql(),
            "{{no_package_status}}": _lit(NO_PACKAGE),
            "{{no_asset}}": _lit(NO_ASSET),
            "{{no_type}}": _lit(NO_TYPE),
            "{{plan_finished_statuses}}": ", ".join(_lit(x) for x in PLAN_STATUS.values()),
            "{{still_ahead_statuses}}": ", ".join(_lit(x) for x in STILL_AHEAD),
            "{{link_levels}}": ", ".join(_lit(x) for x in links.LINK_LEVELS),
            **{f"{{{{status:{key}}}}}": _lit(word) for key, (word, _) in STATUSES.items()},
            **{f"{{{{plan_status:{key}}}}}": _lit(word) for key, word in PLAN_STATUS.items()}}


# ---------------------------------------------------------------- the views

def _lit(text):
    return "'" + text.replace("'", "''") + "'"


def _add_key(conn, table, key):
    """The primary key the schema promises, or a stop that names the table and a duplicate: a table
    published without its key would break the promise on every join."""
    import psycopg
    cols = ", ".join(f'"{c}"' for c in key)
    try:
        with conn.transaction():
            conn.execute(f"ALTER TABLE {postgres.ident(table)} ADD PRIMARY KEY ({cols})")
    except psycopg.Error as exc:
        dup = conn.execute(f"SELECT {cols}, count(*) FROM {postgres.ident(table)} GROUP BY {cols} "
                           "HAVING count(*) > 1 LIMIT 1").fetchone()
        why = (f"{dup[-1]} rows share the key {dict(zip(key, dup))}" if dup
               else str(exc).splitlines()[0])
        raise SystemExit(f"views: the primary key ({', '.join(key)}) of {table} could not be added: {why}; "
                         "fix the stage that writes the table, then publish again") from exc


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
            _add_key(conn, table, spec["key"])
        conn.execute(f"COMMENT ON TABLE {postgres.ident(table)} IS {_lit(spec['comment'])}")
        for col, text in spec["columns"].items():
            if col in present:
                conn.execute(f'COMMENT ON COLUMN {postgres.ident(table)}."{col}" IS {_lit(text)}')
    has_vectors = db.exists(conn, postgres.ident("sentence_vectors"))
    for path in sorted(glob.glob(os.path.join(ROOT, "sql", "views", "*.sql"))):
        with open(path, encoding="utf-8") as fh:
            sql = fh.read()
        if "sentence_vectors" in sql or "similar_units(" in sql:
            if not has_vectors:
                log(f"  {os.path.basename(path)}: skipped (no sentence_vectors yet)")
                continue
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


# ---------------------------------------------------------------- the About page

# The documents the dashboards count: those of a project that counts (wbg.counted_projects).
_SCOPE = """
    scope AS (SELECT project_id FROM wbg.counted_projects),
    docs AS (SELECT DISTINCT d.document_id FROM wbg.documents d
             JOIN scope ON scope.project_id = ANY (d.project_ids)),
    units AS (SELECT u.unit_id FROM wbg.search_units u JOIN docs USING (document_id))"""


# The About page's groups that count every sentence, score or package of the store: they change only at
# a publish, so the publish counts them once into wbg.about_counts (store_about) and the reader's about()
# reads that row (counted live they took seconds on every page view). The cheap groups are the reader's
# own and stay live (src/wbg_portfolio/reader/about.py).
_SET_COUNTS = ",\n               ".join(f"count(*) FILTER (WHERE i.cohort_set = {_lit(key)}) AS set_{key}" for key in COHORT_SETS)
ABOUT_COUNTS = {
    "projects": f"""
        SELECT count(*) AS cohort,
               {_SET_COUNTS},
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
        -- at_threshold: the sentences that pass the measure rule (the band rule), before the digital rule,
        -- over the documents of a project that counts (a regional document shared with a project that does
        -- not count is taken whole); kept: those that are also digital, by project that counts
        -- (wbg.commitment_units). The two bases differ on a shared document, so read them as two counts.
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
