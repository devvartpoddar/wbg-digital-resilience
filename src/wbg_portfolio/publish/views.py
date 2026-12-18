"""The views over everything: keys, comments, then every file of sql/views/ in order, each fatal
when it fails (docs/method/postgres.md). A view reads its thresholds from the control panel at the
moment it is built."""
import glob, hashlib, os, re

from wbg_portfolio.publish import postgres, schema as S
from wbg_portfolio.shared import db, join_keys
from wbg_portfolio.shared.files import file_sha256
from wbg_portfolio.shared.paths import REPO as ROOT


def _cancelled_sql():
    """The plan statuses that mean a package is cancelled (links.CANCELLED), as a SQL list: the views'
    wbg.is_cancelled and the published package_cancelled flag read the one list."""
    from wbg_portfolio.decide import links
    return ", ".join(_lit(x) for x in links.CANCELLED)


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
        sql = sql.replace("{{cancelled_statuses}}", _cancelled_sql())
        sql = sql.replace("{{same_component_min_chars}}", str(int(join_keys.SAME_COMPONENT_MIN_CHARS)))
        if db.SCHEMA != "wbg":
            sql = re.sub(r"\bwbg\.", db.SCHEMA + ".", sql).replace("'wbg'", f"'{db.SCHEMA}'")
        try:
            conn.execute(sql)
        except Exception as exc:                                      # noqa: BLE001
            raise SystemExit(f"{os.path.basename(path)}: {str(exc).splitlines()[0]}")
    from wbg_portfolio.reader import app
    app.store_about(conn, log=log)
    conn.execute(f"INSERT INTO {postgres.loads()} (table_name, source_sha256, row_count, loaded_at) VALUES "
                 f"('views', %s, 0, %s)", (views_key(), postgres.now()))
