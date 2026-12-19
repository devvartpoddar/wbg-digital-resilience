"""The corpus tables into Postgres.

The CSV tables under data/ (projects, documents, paragraphs with their text,
components, packages, notices, awards), the derived search_units,
paragraph_projects and search_paragraphs, the sentence vectors and the
release row are loaded here, each replaced whole inside one transaction and
skipped when its source checksum is unchanged. The decision tables are
created empty when missing so every view builds (src/wbg_portfolio/publish/tables.py),
then the views are built (src/wbg_portfolio/publish/views.py).

  PYTHONPATH=src python3 -m wbg_portfolio.publish.corpus_tables [--force]"""
import argparse, csv, os, sys, time

from wbg_portfolio.publish import postgres, tables, views
from wbg_portfolio.shared import db, labels
from wbg_portfolio.shared.paths import file_sha256
from wbg_portfolio.shared.paths import PACKAGE, data_root, where


# (table, path under data/)
CORPUS = [("projects", "projects/projects.csv"), ("documents", "raw/documents.csv"),
          ("paragraphs", "appraisal/paragraphs.csv"), ("components", "appraisal/components.csv"),
          ("packages", "procurement/packages.csv"), ("notices", "procurement/notices.csv"),
          ("awards", "procurement/awards.csv")]


ROLLUP_COLS = ["label_set", "run", "label_id", "paragraph_id", "doc_id", "project_ids",
               "component_number", "component_key", "best_score", "best_percentile",
               "best_unit_id", "best_query_id", "units_hit"]
SEARCH_UNIT_COLS = ["unit_id", "kind", "paragraph_id", "doc_id", "project_ids", "block",
                    "section_path", "component_number", "subcomponent_number", "component_key",
                    "char_start", "char_end", "n_tokens", "text_sha256", "lead_in",
                    "left_out_reason", "copy_of_unit_id", "template_projects", "template_share",
                    "text"]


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
        return postgres.load_rows(conn, table, cols, rows, corpus_sha(data, table, path))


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


def load_vectors(conn, data, force):
    """sentence_vectors with pgvector, or a note why not."""
    npy, idx = where(data, "embeddings", "sentence_emb.npy"), where(data, "embeddings", "sentence_index.csv")
    if not (os.path.exists(npy) and os.path.exists(idx)):
        return "skipped: no embeddings yet"
    sha = file_sha256(npy) + file_sha256(idx)
    if not force and postgres.last_sha(conn, "sentence_vectors") == sha:
        return "unchanged"
    ver = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    if not ver:
        return "skipped: the vector extension is not installed in this database"
    import numpy
    matrix = numpy.load(npy, mmap_mode="r")
    with open(idx, newline="", encoding="utf-8") as fh:
        index = list(csv.DictReader(fh))
    if len(index) != matrix.shape[0]:
        raise SystemExit("load: sentence_emb.npy and sentence_index.csv disagree on rows")
    half = tuple(int(x) for x in ver[0].split(".")[:2]) >= (0, 7)
    kind = f"{'halfvec' if half else 'vector'}({matrix.shape[1]})"
    rows = ({"unit_id": r["unit_id"], "paragraph_id": r["paragraph_id"], "doc_id": r["doc_id"],
             "project_ids": r["project_ids"], "text_sha256": r["text_sha256"],
             "embedding": "[" + ",".join(f"{x:.6g}" for x in matrix[i]) + "]"} for i, r in enumerate(index))
    after = [f"CREATE INDEX ON {postgres.ident('sentence_vectors')} USING hnsw (embedding halfvec_cosine_ops)"] if half else []
    n, _ = postgres.load_rows(conn, "sentence_vectors", ["unit_id", "paragraph_id", "doc_id", "project_ids",
                                                 "text_sha256", "embedding"], rows, sha,
                     types={"embedding": kind}, after=after)
    return f"{n:>8} rows ({kind})"


# ---------------------------------------------------------------- main

def refuse_unparseable(table, bad):
    """Stop the load when a column held values its type cannot read: loaded, they would be NULL, and a
    NULL date or amount reads as "not given" on every page."""
    if bad:
        raise SystemExit(f"load: {table} has values that do not parse as their column's type ("
                         + ", ".join(f"{k}: {v:,}" for k, v in sorted(bad.items()))
                         + "); fix the cleaning stage that writes them, then load again")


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
                postgres.load_rows(conn, table, cols, [], "empty", **kw)
                log(f"  {table:<20} no source yet: created empty")
            else:
                log(f"  {table:<20} skipped: no source")
        elif not force and postgres.last_sha(conn, table) == sha:
            log(f"  {table:<20} unchanged")
        else:
            n, bad = postgres.load_rows(conn, table, cols, rows, sha, **kw)
            refuse_unparseable(table, bad)
            log(f"  {table:<20} {n:>8} rows  ({time.time() - t0:.0f}s)")
    release_id = release.cut(data)
    with postgres.transaction(conn):
        tables.prepare(conn)
        for table, rel in CORPUS:
            path = os.path.join(data, rel)
            if not os.path.exists(path):
                log(f"  {table:<20} skipped: {rel} not found")
            elif not force and postgres.last_sha(conn, table) == corpus_sha(data, table, path):
                log(f"  {table:<20} unchanged")
            else:
                t0 = time.time()
                n, bad = load_corpus_table(conn, data, table, rel)
                refuse_unparseable(table, bad)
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
        postgres.load_rows(conn, "data_release", ["release_id", "commit", "code_dirty", "loaded_at",
                                         "appraisal_fetched_date", "procurement_fetched_date",
                                         "projects_fetched_date"],
                  [{"release_id": release_id, "commit": m["code"]["commit"][:12],
                    "code_dirty": str(m["code"]["dirty"]).lower(), "loaded_at": postgres.now(),
                    "appraisal_fetched_date": fetched.get("appraisal", ""),
                    "procurement_fetched_date": fetched.get("procurement", ""),
                    "projects_fetched_date": fetched.get("projects", "")}], release_id)
        views.finish(conn, log=log)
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
