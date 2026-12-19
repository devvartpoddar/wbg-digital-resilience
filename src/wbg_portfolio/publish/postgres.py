"""How rows get into Postgres: one transaction that never waits long behind a reader, a table
created from the names and types in src/wbg_portfolio/publish/schema.py, its rows replaced whole, and the
checksum that lets an unchanged table be skipped (docs/method/postgres.md)."""
import contextlib, re

from wbg_portfolio.publish import schema as S
from wbg_portfolio.shared import control_panel, db
from wbg_portfolio.shared.dates import utc_stamp


# Tables the pipeline itself makes in its own schema: a schema holding tables but none of these is
# somebody else's, and a publish drops tables.
MARKER_TABLES = ("loads", "scores")
SYSTEM_SCHEMAS = ("public", "information_schema")


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")


def loads():
    return f"{db.SCHEMA}.loads"


def ident(table):
    return f"{db.SCHEMA}.{table}"


def now():
    return utc_stamp()


# ---------------------------------------------------------------- the schema it may drop in

def refuse_foreign_schema(conn):
    """Stop (SystemExit) unless the schema a publish drops tables in is one this pipeline made: never
    public or a system schema, and an existing schema must hold the pipeline's own marker table
    (MARKER_TABLES). A new or empty schema is ours to fill. (The store is refused in shared/db.py.)"""
    schema = db.SCHEMA
    if schema in SYSTEM_SCHEMAS or schema.startswith("pg_"):
        raise SystemExit(f"WBG_SCHEMA={schema} is a system schema; a publish drops tables in its schema, "
                         "so it is refused. Choose another name, for example WBG_SCHEMA=wbg_v2.")
    held = {name for (name,) in conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm')", (schema,))}
    if held and not held & set(MARKER_TABLES):
        raise SystemExit(f"WBG_SCHEMA={schema} holds {len(held)} table(s) or view(s) but none of this "
                         f"pipeline's own ({', '.join(MARKER_TABLES)}); a publish drops tables in its schema, "
                         "so it is refused. Choose a schema this pipeline made, or a new name.")


# ---------------------------------------------------------------- locks

def report_lock_wait(conn, log=print):
    """Who held the database when a lock timed out: the sessions blocking
    this backend, else every other session with an open transaction."""
    rows = conn.execute(
        "SELECT a.pid, a.usename, coalesce(a.state, 'n/a'), "
        "       coalesce(now() - a.xact_start, now() - a.query_start), left(a.query, 200) "
        "FROM pg_stat_activity a WHERE a.datname = current_database() AND a.pid <> pg_backend_pid() "
        "  AND (a.pid = ANY (pg_blocking_pids(pg_backend_pid())) OR a.xact_start IS NOT NULL) "
        "ORDER BY a.xact_start NULLS LAST, a.pid").fetchall()
    if not rows:
        log("  no other session holds an open transaction")
    for pid, who, state, age, query in rows:
        log(f"  pid {pid} ({who}, {state}, open {age}): " + " ".join((query or "").split()))


@contextlib.contextmanager
def transaction(conn):
    """One transaction with the panel's publish.lock_timeout: a load behind a reader never hangs
    silently; it rolls back, says who holds the lock and exits non-zero."""
    import psycopg.errors as pg_errors
    timeout = str(control_panel.require("publish.lock_timeout"))
    try:
        with conn.transaction():
            conn.execute("SELECT set_config('lock_timeout', %s, true)", (timeout,))
            yield conn
    except pg_errors.LockNotAvailable:
        print(f"load: no lock within {timeout}; nothing was written. Who holds one:")
        report_lock_wait(conn)
        raise SystemExit(1)


# ---------------------------------------------------------------- rows in

def convert(name, value, bad, kind):
    """'' -> NULL; typed values parsed, unparseable ones NULL and counted; a
    pipe-joined list becomes an array. name is the CSV name."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        value = str(value).lower() if isinstance(value, bool) else str(value)
    try:
        if kind == "integer":
            return int(float(value))
        if kind == "numeric":
            return float(value.replace(",", ""))
        if kind == "boolean":
            v = value.strip().lower()
            if v not in ("true", "false"):
                raise ValueError(value)
            return v == "true"
        if kind == "date" and not _ISO_DATE.match(value) or \
                kind == "timestamptz" and not _ISO_STAMP.match(value):
            raise ValueError(value)
        if kind == "text[]":
            return [x for x in value.split("|") if x]
    except ValueError:
        bad[name] = bad.get(name, 0) + 1
        return None
    return value


def refuse_unparseable(table, bad):
    """Stop the load when a column held values its type cannot read: loaded, they would be NULL, and a
    NULL date or amount reads as "not given" on every page. bad is load_rows' {column: count}."""
    if bad:
        raise SystemExit(f"load: {table} has values that do not parse as their column's type ("
                         + ", ".join(f"{k}: {v:,}" for k, v in sorted(bad.items()))
                         + "); fix the stage that writes them, then load again")


def create_table(conn, table, cols, types=None):
    """CREATE (dropping what was there) with the schema's names and types.
    Returns the column names and types."""
    if db.exists(conn, ident(table)):
        refuse_foreign_schema(conn)           # only a table that is there is dropped
    types = types or {}
    names = [S.rename(table, c) for c in cols]
    kinds = [types.get(c) or S.col_type(n) for c, n in zip(cols, names)]
    conn.execute(f"DROP TABLE IF EXISTS {ident(table)} CASCADE")
    conn.execute(f"CREATE TABLE {ident(table)} (" + ", ".join(f'"{n}" {k}' for n, k in zip(names, kinds)) + ")")
    for nm in names:
        if nm in S.INDEXED:
            conn.execute(f'CREATE INDEX ON {ident(table)} ("{nm}")')
    return names, kinds


def load_rows(conn, table, cols, rows, source_sha, types=None, after=(), recreate=True):
    """Replace the table with rows (CSV-named dicts), in the caller's
    transaction. Returns (rows written, {column: unparseable count}). With
    recreate False the table is kept (the caller has emptied what it replaces)
    and the rows are added: no DROP, so the views over it stay."""
    types = types or {}
    if recreate:
        names, kinds = create_table(conn, table, cols, types)
    else:
        names = [S.rename(table, c) for c in cols]
        kinds = [types.get(c) or S.col_type(n) for c, n in zip(cols, names)]
    bad, n = {}, 0
    with conn.cursor() as cur, cur.copy(
            f"COPY {ident(table)} ({', '.join(chr(34) + c + chr(34) for c in names)}) FROM STDIN") as cp:
        for r in rows:
            cp.write_row([r.get(c) if c in types else convert(c, r.get(c), bad, k)
                          for c, k in zip(cols, kinds)])
            n += 1
    for sql in after:
        conn.execute(sql)
    conn.execute(f"INSERT INTO {loads()} (table_name, source_sha256, row_count, loaded_at) "
                 f"VALUES (%s, %s, %s, %s)", (table, source_sha, n, now()))
    return n, bad


def last_sha(conn, table):
    row = conn.execute(f"SELECT source_sha256 FROM {loads()} WHERE table_name = %s "
                       "ORDER BY loaded_at DESC LIMIT 1", (table,)).fetchone()
    return row[0] if row and (not row[0] or db.exists(conn, ident(table))) else None
