#!/usr/bin/env python3
"""The corpus tables into Postgres, and the views over everything.

The CSV tables under data/ (projects, documents, paragraphs with their text,
components, packages, notices, awards), the derived search_units,
paragraph_projects and search_paragraphs, the sentence vectors and the
release row are loaded here, each replaced whole inside one transaction and
skipped when its source checksum is unchanged. Columns are renamed and typed
from src/wbg_portfolio/publish/schema.py, which also holds the tables' comments. The
decision tables are written by src/wbg_portfolio/decide/decide.py; this module creates them empty
when missing so every view builds, and runs sql/views/*.sql in order, each
file fatal when it fails.

  PYTHONPATH=src python3 -m wbg_portfolio.publish.load_pg [--force]
"""
import argparse
import contextlib
import csv
import glob
import hashlib
import os
import re
import sys
import time
from datetime import datetime, timezone

from wbg_portfolio.shared.paths import PACKAGE, REPO as ROOT
from wbg_portfolio.shared.paths import data_root, where  # noqa: E402
from wbg_portfolio.shared.files import file_sha256  # noqa: E402
from wbg_portfolio.shared import db  # noqa: E402
from wbg_portfolio.shared import join_keys  # noqa: E402
from wbg_portfolio.shared import labels  # noqa: E402
from wbg_portfolio.publish import schema as S  # noqa: E402

LOCK_TIMEOUT = "2min"
# (table, path under data/)
CORPUS = [("projects", "projects/projects.csv"), ("documents", "raw/documents.csv"),
          ("paragraphs", "appraisal/paragraphs.csv"), ("components", "appraisal/components.csv"),
          ("packages", "procurement/packages.csv"), ("notices", "procurement/notices.csv"),
          ("awards", "procurement/awards.csv")]
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")

# The decision tables (src/wbg_portfolio/decide/decide.py), by their CSV column names.
FINDING_COLS = ["label_set", "label_id", "unit_id", "kind", "paragraph_id", "doc_id", "project_ids",
                "component_number", "subcomponent_number", "component_key", "copies", "route", "round",
                "score", "patterns", "firmness", "asset_unit", "asset_p_unit", "assets_yes", "asset_link",
                "asset_link_level", "asset_link_p", "asset_links", "template_projects", "template_share",
                "sent", "committed", "measure_rule", "confidence", "p0", "p1", "p2", "p3", "p_committed_calibrated",
                "types_yes", "best_type", "best_p", "type_placed", "score_first", "score_context", "second_grade",
                "is_digital", "digital_p", "instrument", "model_served", "text"]
GRADE_COLS = ["label_set", "unit_id", "paragraph_id", "doc_id", "project_ids", "component_number",
              "label_id", "asked", "route", "round", "best_cosine", "confidence", "p0", "p1", "p2", "p3",
              "p_committed_calibrated", "model_served"]
UNIT_ASSET_COLS = ["unit_id", "asset_rank", "paragraph_id", "project_ids", "asset_id", "subtype_id", "probability",
                   "asset_level", "own_best_asset_id", "own_best_probability", "second_look_asset_id"]
PACKAGE_ASSET_COLS = ["package_id", "project_id", "label_id", "cosine", "cosine_rank", "probability",
                      "p_calibrated", "has_asset", "subtype_id", "model_served"]
STRENGTH_COLS = ["project_id", "label_set", "unit_id", "package_id", "strength", "shared_asset_ids",
                 "strong_p", "package_category", "level", "level_rank", "same_type", "component_relation",
                 "sentence_component", "package_component", "package_cancelled", "package_generic"]
COMMITMENT_COLS = ["commitment_id", "project_id", "label_set", "instrument", "commitment_key", "asset_id",
                   "subtype_id", "type_id", "paragraph_id", "commitment_label", "type_ids", "sentences", "paragraphs",
                   "documents", "components", "linked_packages", "strong_packages", "best_link_level",
                   "best_link_rank"]
MEMBER_COLS = ["commitment_id", "project_id", "label_set", "unit_id", "paragraph_id", "doc_id"]
LABEL_COLS = ["label_set", "label_id", "name", "definition", "active", "version", "family", "folder"]
TYPE_COLS = ["label_set", "label_id", "type_id", "type_name", "definition", "merged_from"]
SUBTYPE_COLS = ["asset_id", "subtype_id", "subtype_name", "definition", "active", "version"]
FLAG_COLS = ["flag_id", "flag_name", "definition", "version"]
QUERY_COLS = ["label_set", "label_id", "query_id", "query", "active", "version", "file_sha256"]
PATTERN_COLS = ["label_set", "label_id", "pattern_id", "pattern", "active", "version", "file_sha256"]
SCALE_COLS = ["label_set", "label_id", "grade", "description", "version", "file_sha256"]
QUALITY_COLS = ["label_set", "version", "question_sha256", "sheet", "graded_units", "precision",
                "recall", "evaluated_at", "report_path", "scope"]
DECISION_TABLES = {"measure_findings": FINDING_COLS, "paragraph_grades": GRADE_COLS,
                   "unit_assets": UNIT_ASSET_COLS,
                   "package_assets": PACKAGE_ASSET_COLS,
                   "commitment_package_links": STRENGTH_COLS, "commitments": COMMITMENT_COLS,
                   "commitment_members": MEMBER_COLS,
                   "labels": LABEL_COLS, "measure_types": TYPE_COLS,
                   "asset_subtypes": SUBTYPE_COLS, "flags": FLAG_COLS, "label_queries": QUERY_COLS,
                   "label_patterns": PATTERN_COLS, "label_scale": SCALE_COLS,
                   "measure_quality": QUALITY_COLS}
ROLLUP_COLS = ["label_set", "run", "label_id", "paragraph_id", "doc_id", "project_ids",
               "component_number", "component_key", "best_score", "best_percentile",
               "best_unit_id", "best_query_id", "units_hit"]
SEARCH_UNIT_COLS = ["unit_id", "kind", "paragraph_id", "doc_id", "project_ids", "block",
                    "section_path", "component_number", "subcomponent_number", "component_key",
                    "char_start", "char_end", "n_tokens", "text_sha256", "lead_in",
                    "left_out_reason", "copy_of_unit_id", "template_projects", "template_share",
                    "text"]


def loads():
    return f"{db.SCHEMA}.loads"


def ident(table):
    return f"{db.SCHEMA}.{table}"


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    """One transaction with LOCK_TIMEOUT: a load behind a reader never hangs
    silently; it rolls back, says who holds the lock and exits non-zero."""
    import psycopg.errors as pg_errors
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            yield conn
    except pg_errors.LockNotAvailable:
        print(f"load: no lock within {LOCK_TIMEOUT}; nothing was written. Who holds one:")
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


def create_table(conn, table, cols, types=None):
    """CREATE (dropping what was there) with the schema's names and types.
    Returns the column names."""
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
                 f"VALUES (%s, %s, %s, %s)", (table, source_sha, n, _now()))
    return n, bad


def replace_quality(conn, rows, sheets, source):
    """Replace the measure_quality rows of the named sheets with rows, keeping every other sheet's (the
    evaluation of person-graded sheets writes evaluation and training; the sample's tuning writes holdout).
    In the caller's transaction. The table is changed in place, never dropped: a DROP ... CASCADE here took
    wbg.measure_summary (17_measure_pages.sql) with it on 2026-12-02 and the app's measure page failed."""
    prepare(conn)
    t = ident("measure_quality")
    sheet, scope = S.rename("measure_quality", "sheet"), S.rename("measure_quality", "scope")
    conn.execute(f'DELETE FROM {t} WHERE "{sheet}" = ANY(%s)', (sorted(sheets),))
    conn.execute(f'UPDATE {t} SET "{scope}" = \'measure\' WHERE coalesce("{scope}", \'\') = \'\'')
    return load_rows(conn, "measure_quality", QUALITY_COLS, list(rows), source, recreate=False)


def last_sha(conn, table):
    row = conn.execute(f"SELECT source_sha256 FROM {loads()} WHERE table_name = %s "
                       "ORDER BY loaded_at DESC LIMIT 1", (table,)).fetchone()
    return row[0] if row and (not row[0] or db.exists(conn, ident(table)) or table == "views") else None


def prepare(conn):
    """The schema, the loads table, and every decision table created empty
    where missing, so the views always build."""
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {db.SCHEMA}")
    conn.execute(f"CREATE TABLE IF NOT EXISTS {loads()} (table_name text, source_sha256 text, "
                 f"row_count integer, loaded_at timestamptz)")
    for table, cols in DECISION_TABLES.items():
        kind = conn.execute("SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = %s AND c.relname = %s", (db.SCHEMA, table)).fetchone()
        if kind and kind[0] in ("v", "m"):
            # a view of the same name from an earlier publish (commitments was a view until 2026-11-21):
            # the views are rebuilt after the tables
            conn.execute(f"DROP {'MATERIALIZED VIEW' if kind[0] == 'm' else 'VIEW'} {ident(table)} CASCADE")
        if not db.exists(conn, ident(table)):
            create_table(conn, table, cols)
        else:
            # a table left by an earlier publish can lack columns added since (measure_quality.scope made
            # the views fail on 2026-11-21): add them, so the views build; the owning load replaces the rows
            have = {c for (c,) in conn.execute("SELECT column_name FROM information_schema.columns "
                                               "WHERE table_schema = %s AND table_name = %s", (db.SCHEMA, table))}
            for c in cols:
                n = S.rename(table, c)
                if n not in have:
                    conn.execute(f'ALTER TABLE {ident(table)} ADD COLUMN "{n}" {S.col_type(n)}')
    db.scores_table(conn)


# ---------------------------------------------------------------- the corpus

def _text_rows(data, rows):
    cache = {}
    for r in rows:
        did = r["doc_id"]
        if did not in cache:
            with open(where(data, "text", f"{did}.txt"), encoding="utf-8") as fh:
                cache = {did: fh.read()}
        yield dict(r, text=cache[did][int(r["char_start"]):int(r["char_end"])])


def _component_rows(rows):
    from wbg_portfolio.shared.join_keys import name_key
    for r in rows:
        yield dict(r, component_id=":".join([r["doc_id"], r.get("project_ids", ""), r["source"], r["level"],
                                             r["number"], r.get("name_key") or name_key(r["name"])]))


def load_corpus_table(conn, data, table, rel):
    path = os.path.join(data, rel)
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        rows = reader
        if table == "paragraphs":
            rows, cols = _text_rows(data, reader), cols + ["text"]
        elif table == "components":
            rows, cols = _component_rows(reader), ["component_id"] + cols
        elif table == "documents":
            # A document belongs to the operations its parts belong to (the same
            # reading as brief.tables): its listing, unless its data sheet names another.
            parts = where(data, "appraisal", "document_parts.csv")
            if os.path.exists(parts):
                rows = _document_rows(parts, reader)
        return load_rows(conn, table, cols, rows, corpus_sha(data, table, path))


def corpus_sha(data, table, path):
    """What a corpus table was loaded from: its file, and for documents the
    parts that say which operations each belongs to."""
    sha = file_sha256(path)
    parts = where(data, "appraisal", "document_parts.csv")
    if table == "documents" and os.path.exists(parts):
        sha += ":" + file_sha256(parts)
    return sha


def _document_rows(parts_path, reader):
    owners = {}
    with open(parts_path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            for p in (r.get("project_ids") or "").split("|"):
                if p and p not in owners.setdefault(r["doc_id"], []):
                    owners[r["doc_id"]].append(p)
    for r in reader:
        if owners.get(r["doc_id"]):
            r = dict(r, project_ids="|".join(sorted(owners[r["doc_id"]])))
        yield r


def paragraph_projects(data):
    path = where(data, "appraisal", "paragraphs.csv")
    if not os.path.exists(path):
        return None, []

    def rows():
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                for p in (r.get("project_ids") or "").split("|"):
                    if p:
                        yield {"paragraph_id": r["paragraph_id"], "project_id": p, "doc_id": r["doc_id"]}
    return file_sha256(path) + ":projects", rows()


def search_unit_rows(data):
    paras, sents = where(data, "appraisal", "paragraphs.csv"), where(data, "appraisal", "sentences.csv")
    if not (os.path.exists(paras) and os.path.exists(sents)):
        return None, []
    from wbg_portfolio.search import units

    def rows():
        texts = {}
        for u in units.search_units(data):
            d = u["doc_id"]
            if d not in texts:
                with open(where(data, "text", f"{d}.txt"), encoding="utf-8") as fh:
                    texts = {d: fh.read()}
            t = texts[d]
            yield {**{c: u.get(c, "") for c in SEARCH_UNIT_COLS},
                   "lead_in": t[int(u["lead_in_start"]):int(u["lead_in_end"])] if u["lead_in_start"] else "",
                   "left_out_reason": u["left_out"], "copy_of_unit_id": u["copy_of"],
                   "text": t[int(u["char_start"]):int(u["char_end"])]}
    code = file_sha256(os.path.join(PACKAGE, "search", "units.py"))
    return file_sha256(paras) + file_sha256(sents) + code[:12] + ",".join(SEARCH_UNIT_COLS), rows()


def search_rollup(data):
    """(key, rows) of search_paragraphs: per label and paragraph, the best
    unit of every set's current search run."""
    from wbg_portfolio.search import score
    folders = []
    for name in labels.label_sets():
        try:
            folder, _ = score.run_folder(name, data)
        except SystemExit:
            continue
        if os.path.exists(os.path.join(folder, "manifest.json")):
            folders.append((name, folder))
    if not folders:
        return None, []

    def rows():
        for name, folder in folders:
            for lid in score.run_labels(folder):
                for r in score.paragraph_rollup(score.hits(folder, data, labels=[lid])):
                    yield dict(r, label_set=name, run=os.path.basename(folder))
    return "|".join(os.path.basename(f) for _, f in folders), rows()


def label_rows():
    return [{"label_set": name, "label_id": r["id"], "name": r["name"], "definition": r["definition"],
             "active": r["active"], "version": r["version"], "family": r["family"], "folder": r["folder"]}
            for name in labels.label_sets() for r in labels.load_set(name)]


def subtype_rows():
    """Every type of every asset (assets_subtypes.csv), inactive ones
    too, marked."""
    path = os.path.join(labels.folder("assets"), "assets_subtypes.csv")
    if not os.path.exists(path):
        return []
    return [{"asset_id": r["asset_id"].strip(), "subtype_id": r["subtype_id"].strip(),
             "subtype_name": " ".join(r["subtype_name"].split()),
             "definition": " ".join(r["definition"].split()), "active": labels.is_active(r),
             "version": (r.get("version") or "").strip()} for r in labels.rows(path)]


def flag_rows():
    """The yes/no flags of flags.csv (digital, policy) with their definitions."""
    return [{"flag_id": f["id"], "flag_name": f["name"], "definition": f["definition"],
             "version": f["version"]} for f in labels.load_flags().values()]


def type_rows(data):
    """Every type shown for every set: a merged type folded into its target,
    display_name as the name; the OTH types proposed by the gap step after."""
    out = []
    for name in labels.label_sets():
        seen = set()
        for key, t in labels.type_resolution(name)[1].items():
            seen.add((key[0], t["type_id"]))
            out.append({"label_set": name, "label_id": key[0], "type_id": t["type_id"],
                        "type_name": t["type_name"], "definition": t["definition"],
                        "merged_from": "|".join(t["merged_from"])})
        path = where(data, "types", f"{name}_oth_types.csv")
        if os.path.exists(path):
            for t in labels.rows(path):
                if (t["label_id"], t["type_id"]) not in seen:
                    out.append({"label_set": name, "label_id": t["label_id"], "type_id": t["type_id"],
                                "type_name": t["type_name"], "definition": t["definition"], "merged_from": ""})
    return out


def _cancelled_sql():
    """The plan statuses that mean a package is cancelled (decide.CANCELLED), as a SQL list: the views'
    wbg.is_cancelled and the published package_cancelled flag read the one list."""
    from wbg_portfolio.decide import decide
    return ", ".join(_lit(x) for x in decide.CANCELLED)


def definition_rows():
    """(queries, patterns, scale): every set's phrases, patterns and grade
    scale, with the file's checksum, so a page shows the wording a run used."""
    from wbg_portfolio.decide import questions
    queries, patterns, scale = [], [], []
    for name in labels.label_sets():
        d = labels.folder(name)
        lab = {r["id"]: r for r in labels.load_set(name)}
        for suffix, out, cols in (("_queries", queries, ("query_id", "query")),
                                  ("_patterns", patterns, ("pattern_id", "pattern"))):
            path = os.path.join(d, f"{name}{suffix}.csv")
            if not os.path.exists(path):
                continue
            sha = file_sha256(path)
            for r in labels.rows(path):
                lid = r[next(c for c in r if c.endswith("_id") and c not in cols)].strip()
                out.append({"label_set": name, "label_id": lid, cols[0]: r[cols[0]].strip(),
                            cols[1]: r[cols[1]], "active": str(labels.is_active(r)).lower(),
                            "version": (lab.get(lid) or {}).get("version", ""), "file_sha256": sha})
        path = os.path.join(d, f"{name}_scale.csv")
        if not os.path.exists(path):
            path = os.path.join(questions.ROOT, "analysis", "labels", "scale.csv")
        if os.path.exists(path):
            sha = file_sha256(path)
            grades = sorted(labels.rows(path), key=lambda r: int(r["grade"]))
            for lid, r in lab.items():
                for g in grades:
                    scale.append({"label_set": name, "label_id": lid, "grade": g["grade"],
                                  "description": " ".join(g["description"].split()).replace("{name}", r["name"]),
                                  "version": r["version"], "file_sha256": sha})
    return queries, patterns, scale


def load_vectors(conn, data, force):
    """sentence_vectors with pgvector, or a note why not."""
    npy, idx = where(data, "embeddings", "sentence_emb.npy"), where(data, "embeddings", "sentence_index.csv")
    if not (os.path.exists(npy) and os.path.exists(idx)):
        return "skipped: no embeddings yet"
    sha = file_sha256(npy) + file_sha256(idx)
    if not force and last_sha(conn, "sentence_vectors") == sha:
        return "unchanged"
    ver = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    if not ver:
        return "skipped: the vector extension is not installed in this database"
    import numpy
    matrix = numpy.load(npy, mmap_mode="r")
    with open(idx, newline="", encoding="utf-8") as fh:
        index = list(csv.DictReader(fh))
    if len(index) != matrix.shape[0]:
        raise SystemExit("load_pg: sentence_emb.npy and sentence_index.csv disagree on rows")
    half = tuple(int(x) for x in ver[0].split(".")[:2]) >= (0, 7)
    kind = f"{'halfvec' if half else 'vector'}({matrix.shape[1]})"
    rows = ({"unit_id": r["unit_id"], "paragraph_id": r["paragraph_id"], "doc_id": r["doc_id"],
             "project_ids": r["project_ids"], "text_sha256": r["text_sha256"],
             "embedding": "[" + ",".join(f"{x:.6g}" for x in matrix[i]) + "]"} for i, r in enumerate(index))
    after = [f"CREATE INDEX ON {ident('sentence_vectors')} USING hnsw (embedding halfvec_cosine_ops)"] if half else []
    n, _ = load_rows(conn, "sentence_vectors", ["unit_id", "paragraph_id", "doc_id", "project_ids",
                                                 "text_sha256", "embedding"], rows, sha,
                     types={"embedding": kind}, after=after)
    return f"{n:>8} rows ({kind})"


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
        if not db.exists(conn, ident(table)):
            continue
        present = {r[0] for r in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped",
            (ident(table),))}
        if spec["key"] and all(c in present for c in spec["key"]) and not conn.execute(
                "SELECT 1 FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'p'",
                (ident(table),)).fetchone():
            try:
                with conn.transaction():
                    conn.execute(f'ALTER TABLE {ident(table)} ADD PRIMARY KEY ('
                                 + ", ".join(f'"{c}"' for c in spec["key"]) + ")")
            except Exception as exc:                                  # noqa: BLE001
                log(f"  key {table}: not added ({str(exc).splitlines()[0]})")
        conn.execute(f"COMMENT ON TABLE {ident(table)} IS {_lit(spec['comment'])}")
        for col, text in spec["columns"].items():
            if col in present:
                conn.execute(f'COMMENT ON COLUMN {ident(table)}."{col}" IS {_lit(text)}')
    vec = None
    if db.exists(conn, ident("sentence_vectors")):
        vec = conn.execute("SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE "
                           "attrelid = %s::regclass AND attname = 'embedding'",
                           (ident("sentence_vectors"),)).fetchone()[0]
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
    conn.execute(f"INSERT INTO {loads()} (table_name, source_sha256, row_count, loaded_at) VALUES "
                 f"('views', %s, 0, %s)", (views_key(), _now()))


# ---------------------------------------------------------------- main

def load(conn, data, *, force=False, log=print):
    """The corpus tables, the derived tables, the vectors, the release row and
    the views, in one transaction."""
    from wbg_portfolio.publish import release
    t_all = time.time()

    def write(table, sha, cols, rows, **kw):
        t0 = time.time()
        if sha is None:
            # a store that has never held this table gets it empty, so the views over it build on
            # the first load (before the search has run there is no rollup to load)
            if not db.exists(conn, f"{db.SCHEMA}.{table}"):
                load_rows(conn, table, cols, [], "empty", **kw)
                log(f"  {table:<20} no source yet: created empty")
            else:
                log(f"  {table:<20} skipped: no source")
        elif not force and last_sha(conn, table) == sha:
            log(f"  {table:<20} unchanged")
        else:
            n, bad = load_rows(conn, table, cols, rows, sha, **kw)
            note = ("  unparseable -> NULL: " + ", ".join(f"{k}={v}" for k, v in sorted(bad.items()))) if bad else ""
            log(f"  {table:<20} {n:>8} rows{note}  ({time.time() - t0:.0f}s)")
    release_id = release.cut(data)
    with transaction(conn):
        prepare(conn)
        for table, rel in CORPUS:
            path = os.path.join(data, rel)
            if not os.path.exists(path):
                log(f"  {table:<20} skipped: {rel} not found")
            elif not force and last_sha(conn, table) == corpus_sha(data, table, path):
                log(f"  {table:<20} unchanged")
            else:
                t0 = time.time()
                n, bad = load_corpus_table(conn, data, table, rel)
                log(f"  {table:<20} {n:>8} rows  ({time.time() - t0:.0f}s)")
        sha, rows = paragraph_projects(data)
        write("paragraph_projects", sha, ["paragraph_id", "project_id", "doc_id"], rows)
        sha, rows = search_unit_rows(data)
        write("search_units", sha, SEARCH_UNIT_COLS, rows)
        sha, rows = search_rollup(data)
        write("search_paragraphs", sha, ROLLUP_COLS, rows)
        log(f"  {'sentence_vectors':<20} {load_vectors(conn, data, force)}")
        m = release.manifest(data)
        fetched = {k: v.get("latest", "") for k, v in m["fetched"].items()}
        load_rows(conn, "data_release", ["release_id", "commit", "code_dirty", "loaded_at",
                                         "appraisal_fetched_date", "procurement_fetched_date",
                                         "projects_fetched_date"],
                  [{"release_id": release_id, "commit": m["code"]["commit"][:12],
                    "code_dirty": str(m["code"]["dirty"]).lower(), "loaded_at": _now(),
                    "appraisal_fetched_date": fetched.get("appraisal", ""),
                    "procurement_fetched_date": fetched.get("procurement", ""),
                    "projects_fetched_date": fetched.get("projects", "")}], release_id)
        finish(conn, log=log)
    log(f"  release {release_id}; load took {time.time() - t_all:.0f}s")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--force", action="store_true", help="reload unchanged tables too")
    args = ap.parse_args()
    with db.connect() as conn:
        load(conn, args.data, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
