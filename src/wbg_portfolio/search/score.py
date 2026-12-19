#!/usr/bin/env python3
"""Score every search unit against every query of a label set, then filter.

A label set (src/wbg_portfolio/shared/labels.py) is <set>.csv (one row per label) and an optional
<set>_queries.csv (search phrases); each label is searched with its definition and
each phrase. search() writes data/search/<set>-<version>/ (queries.csv, scores.npy
of every unit x query cosine, manifest.json), versioned on the query texts, model,
dimensions and sentence index. hits() filters the scores (min_score,
min_percentile within a query, top, labels, projects, kinds); paragraph_rollup()
gives one row per label and paragraph. Which filter works is decided against
examples a person checked.

  PYTHONPATH=src python -m wbg_portfolio.search.score assets
"""
import argparse, csv, hashlib, json, os, sys
from collections import defaultdict

import numpy

from wbg_portfolio.shared.paths import data_root, where  # noqa: E402
from wbg_portfolio.shared import openrouter  # noqa: E402
from wbg_portfolio.shared.spend import Spend  # noqa: E402
from wbg_portfolio.search import embed  # noqa: E402

from wbg_portfolio.shared import labels  # noqa: E402
from wbg_portfolio.shared.dates import utc_stamp  # noqa: E402

# Label sets live in inputs/taxonomy/ (the pipeline's) and analysis/labels/ (analysis sets);
# `taxonomy=None` finds the set in either (src/wbg_portfolio/shared/labels.py).
TAXONOMY = None
QUERY_COLS = ["query_id", "label_id", "kind", "text", "text_sha256"]
# 'copies': the units printing the same text in other documents (an additional financing
# repeating its appraisal document), searched once.
CONTEXT = ["unit_id", "kind", "paragraph_id", "doc_id", "project_ids", "component_number",
           "subcomponent_number", "component_key", "copies"]
# Rows of the sentence matrix scored at a time, so memory stays flat.
BLOCK = 20_000


# ------------------------------------------------------------------ the labels

from wbg_portfolio.shared.files import read_csv as _rows
from wbg_portfolio.shared.paths import file_sha256 as _sha_file  # noqa: E402
from wbg_portfolio.shared.files import write_csv as _write


def load_queries(name, folder=TAXONOMY):
    """[{query_id, label_id, kind, text, text_sha256, type_ids}] for a label
    set: each active label's definition, then its active phrases. A phrase
    may name the types it is written for (type_id, 'a|b'; optional): that
    only feeds the coverage check (type_coverage), never a score, so it is
    not part of the run's version."""
    folder = folder or labels.folder(name)
    path = os.path.join(folder, f"{name}.csv")
    rows = _rows(path)
    if not rows:
        raise SystemExit(f"search: {path} has no rows")
    id_col = next((c for c in rows[0] if c.endswith("_id")), None)
    name_col = next((c for c in rows[0] if c.endswith("_name")), None)
    if not id_col or not name_col or "definition" not in rows[0]:
        raise SystemExit(f"search: {path} needs an *_id, a *_name and a definition column")
    active = [r for r in rows if labels.is_active(r)]
    if not active:
        raise SystemExit(f"search: {path} has no active label")
    ids = [r[id_col].strip() for r in active]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"search: {path} repeats a label id")
    out = []
    for r in active:
        lid = r[id_col].strip()
        text = f"{r[name_col].strip()}: {' '.join(r['definition'].split())}"
        out.append({"query_id": f"{lid}:definition", "label_id": lid,
                    "kind": "definition", "text": text})
    qpath = os.path.join(folder, f"{name}_queries.csv")
    if os.path.exists(qpath):
        seen = set()
        for r in _rows(qpath):
            if not labels.is_active(r):
                continue
            lid = r[id_col].strip()
            if lid not in ids:
                raise SystemExit(f"search: {qpath} names {lid!r}, which is not an active "
                                 f"label in {name}.csv")
            qid = f"{lid}:{r['query_id'].strip()}"
            if qid in seen:
                raise SystemExit(f"search: {qpath} repeats query {qid}")
            seen.add(qid)
            out.append({"query_id": qid, "label_id": lid, "kind": "phrase",
                        "text": " ".join(r["query"].split()),
                        "type_ids": [t.strip() for t in (r.get("type_id") or "").split("|")
                                     if t.strip()]})
    for q in out:
        q["text_sha256"] = hashlib.sha256(q["text"].encode("utf-8")).hexdigest()
    return out


def type_coverage(name, queries=None, folder=TAXONOMY):
    """The active types of a measure that no active phrase is written for
    (phrases carry type_id): [(label_id, type_id, type_name)]. A type no
    phrase finds has to clear the gate on the definition alone, and is
    under-counted when it does not. A phrase naming a type the set does
    not have is an error."""
    folder = folder or labels.folder(name)
    types = [t for t in labels.load_types(name, taxonomy=folder) if not t.get("merge_into")] \
        if os.path.exists(os.path.join(folder, f"{name}_types.csv")) else []
    if not types:
        return []
    queries = load_queries(name, folder) if queries is None else queries
    known = {(t["label_id"], t["type_id"]) for t in types}
    tagged = set()
    for q in queries:
        for t in q.get("type_ids", []):
            if (q["label_id"], t) not in known:
                raise SystemExit(f"search: {name}_queries.csv: {q['query_id']} names type "
                                 f"{t!r}, which is not an active type of {q['label_id']}")
            tagged.add((q["label_id"], t))
    return [(t["label_id"], t["type_id"], t["type_name"]) for t in types
            if (t["label_id"], t["type_id"]) not in tagged]


def coverage_lines(name, queries=None, folder=TAXONOMY):
    """Log lines for the types no phrase is written for ([] when all are)."""
    gaps = type_coverage(name, queries, folder)
    if not gaps:
        return []
    return [f"  {len(gaps)} type(s) with no phrase written for them (type_id in "
            f"{name}_queries.csv): " + ", ".join(f"{t} ({n})" for _, t, n in gaps)]


_VERSIONS = {}


def run_version(queries, model, dim, index_path):
    """A SHA-256 over everything a run's scores depend on. The index's
    bytes are hashed once per process for an unchanged file (every stage
    looks a search run up, once per set and reader)."""
    st = os.stat(index_path)
    memo = (tuple((q["query_id"], q["text"]) for q in queries), model, dim, index_path,
            st.st_size, st.st_mtime_ns)
    if memo not in _VERSIONS:
        h = hashlib.sha256()
        for q in queries:
            h.update(f"{q['query_id']}\t{q['text']}\n".encode())
        h.update(f"{model}:{dim}\n".encode())
        with open(index_path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        _VERSIONS[memo] = h.hexdigest()[:12]
    return _VERSIONS[memo]


# ----------------------------------------------------------------- the scoring

def query_vectors(queries, data, model, dim, base_url, api_key, log=print, label_set=""):
    """(Q, dim) unit vectors for the query texts, from the cache or embedded
    now (and cached); what is embedded is recorded in the ledger under `label_set`."""
    root = embed.cache_root(data, model, dim)
    unique = {q["text_sha256"]: q["text"] for q in queries}
    todo = [s for s in unique if not embed.is_cached(root, s, dim)]
    if todo:
        if not api_key:
            raise SystemExit(f"search: {len(todo)} query text(s) are not embedded yet and "
                             f"${openrouter.KEY_VAR} is not set")
        from wbg_portfolio.shared import db
        # Paid like the sentences' vectors: checked against --max-spend and in the ledger.
        with db.connect() as conn:
            db.ensure(conn)
            with Spend(conn, "search", label_set, model) as sp:
                sp.check(embed.estimate_usd(sum(len(unique[s]) for s in todo)))
                _stats, failures = embed.fetch_missing(todo, unique, root, dim, model=model,
                                                       api_key=api_key, base_url=base_url, log=log,
                                                       spend=sp)
        if failures:
            raise SystemExit(f"search: {len(failures)} query text(s) failed to embed")
    out = numpy.zeros((len(queries), dim), dtype="float32")
    for i, q in enumerate(queries):
        out[i] = numpy.frombuffer(embed.read_cached(root, q["text_sha256"], dim), dtype="<f4")
    return out


def score_all(matrix, queries):
    """(units, queries) cosine similarities. Both sides are unit vectors."""
    n = matrix.shape[0]
    scores = numpy.empty((n, queries.shape[0]), dtype="float32")
    for start in range(0, n, BLOCK):
        block = numpy.asarray(matrix[start:start + BLOCK], dtype="float32")
        scores[start:start + block.shape[0]] = block @ queries.T
    return scores


def _paths(data):
    return (where(data, "embeddings", "sentence_emb.npy"),
            where(data, "embeddings", "sentence_index.csv"))


def run_folder(name, data, model=embed.DEFAULT_MODEL, dim=None,
               taxonomy=TAXONOMY):
    """(folder, queries) for the label set as it stands now."""
    dim = dim or embed.DEFAULT_DIM
    queries = load_queries(name, taxonomy)
    npy, idx = _paths(data)
    if not (os.path.exists(npy) and os.path.exists(idx)):
        raise SystemExit("search: no sentence embeddings yet - run src/wbg_portfolio/search/embed.py first")
    return where(data, "search", f"{name}-{run_version(queries, model, dim, idx)}"), queries


def _to_embed(queries, data, model, dim):
    """What a dry run says of the query texts not yet embedded: their number and the estimate."""
    root = embed.cache_root(data, model, dim)
    todo = {q["text_sha256"]: q["text"] for q in queries
            if not embed.is_cached(root, q["text_sha256"], dim)}
    return (f"{len(todo)} query text(s) to embed "
            f"(about US${embed.estimate_usd(sum(len(t) for t in todo.values())):.4f})")


def search(name, data, model=embed.DEFAULT_MODEL, dim=None,
           base_url=embed.DEFAULT_BASE, api_key="", taxonomy=TAXONOMY, dry_run=False,
           log=print):
    """Score every unit against every query of the label set; returns the run
    folder (None on a dry run)."""
    dim = dim or embed.DEFAULT_DIM
    if dry_run and not all(os.path.exists(p) for p in _paths(data)):
        # Before the first embedding run there is no index to version against: say what the
        # label set holds and what its queries would cost.
        queries = load_queries(name, taxonomy)
        for line in coverage_lines(name, queries, taxonomy):
            log(line)
        log(f"{name}: {len({q['label_id'] for q in queries})} labels, {len(queries)} queries; "
            f"--dry-run: {_to_embed(queries, data, model, dim)} once the search units are embedded")
        return None
    out, queries = run_folder(name, data, model, dim, taxonomy)
    n_labels = len({q["label_id"] for q in queries})
    log(f"{name}: {n_labels} labels, {len(queries)} queries -> {out}")
    for line in coverage_lines(name, queries, taxonomy):
        log(line)
    if os.path.exists(os.path.join(out, "manifest.json")):
        log("  already scored")
        return out
    if dry_run:
        log(f"  --dry-run: {_to_embed(queries, data, model, dim)}; nothing written")
        return None
    npy, idx = _paths(data)
    matrix = numpy.load(npy, mmap_mode="r")
    with open(idx, newline="", encoding="utf-8") as fh:
        n_units = sum(1 for _ in csv.DictReader(fh))
    if matrix.shape[0] != n_units:
        raise SystemExit("search: sentence_emb.npy and sentence_index.csv disagree on rows")
    scores = score_all(matrix, query_vectors(queries, data, model, dim, base_url, api_key, log, label_set=name))
    part = out + ".part"
    os.makedirs(part, exist_ok=True)
    _write(os.path.join(part, "queries.csv"), QUERY_COLS, queries)
    numpy.save(os.path.join(part, "scores.npy"), scores)
    with open(os.path.join(part, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"label_set": name, "version": os.path.basename(out).rsplit("-", 1)[1],
                   "labels": n_labels, "queries": len(queries), "units": n_units,
                   "index_sha256": _sha_file(idx),
                   "model": model, "dimensions": dim, "created_at":
                   utc_stamp()},
                  fh, indent=2, sort_keys=True)
        fh.write("\n")
    # The folder appears whole or not at all: an interrupted run leaves only the .part
    # folder, which the next run overwrites.
    os.replace(part, out)
    log("  scored")
    return out


# ---------------------------------------------------------------- the filters


_INDEX = {}


def _index(idx):
    """(rows, sha256) of the sentence index, read once per process while the
    file is unchanged: every set's run reads the same index (the measure
    stage runs every set in one process). The rows are shared: read them,
    never change them."""
    st = os.stat(idx)
    stamp = (os.path.abspath(idx), st.st_mtime, st.st_size)
    if _INDEX.get("stamp") != stamp:
        _INDEX.update(stamp=stamp, rows=_rows(idx), sha=_sha_file(idx))
    return _INDEX["rows"], _INDEX["sha"]


def load_run(folder, data):
    """(queries, scores, index) of a scored run, refusing one scored against
    another sentence index: its rows would be read against the wrong units."""
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    idx = _paths(data)[1]
    index, idx_sha = _index(idx)
    scores = numpy.load(os.path.join(folder, "scores.npy"), mmap_mode="r")
    if scores.shape[0] != len(index) or manifest.get("index_sha256", idx_sha) != idx_sha:
        raise SystemExit(f"search: {os.path.basename(folder)} was scored against another "
                         f"sentence index; run ./wbg_portfolio run --from search --max-spend <US$> again")
    return _rows(os.path.join(folder, "queries.csv")), scores, index


def run_labels(folder):
    """The label ids a scored run holds, in order."""
    return list(dict.fromkeys(q["label_id"] for q in _rows(os.path.join(folder, "queries.csv"))))


def percentiles(scores):
    """Each score's percentile among all units for the same query (0-100],
    ties sharing the higher rank."""
    n = scores.shape[0]
    out = numpy.empty_like(scores)
    for j in range(scores.shape[1]):
        col = scores[:, j]
        order = numpy.sort(col)
        out[:, j] = 100.0 * numpy.searchsorted(order, col, side="right") / n
    return out


def hits(folder, data, min_score=None, min_percentile=None, top=None, labels=None,
         projects=None, kinds=None):
    """The units that pass every filter given, per label, best first. A unit's
    score is its best cosine over the label's queries; its percentile is its
    best percentile over them, which may come from another query: raw cosine
    is not comparable between queries, a percentile within each is."""
    queries, scores, index = load_run(folder, data)
    scores = numpy.asarray(scores)
    pct = percentiles(scores)
    by_label = defaultdict(list)
    for j, q in enumerate(queries):
        by_label[q["label_id"]].append(j)
    out = []
    for lid in sorted(by_label):
        if labels and lid not in labels:
            continue
        cols = by_label[lid]
        sub = scores[:, cols]
        best_col = sub.argmax(axis=1)
        best = sub[numpy.arange(len(sub)), best_col]
        best_pct = pct[:, cols].max(axis=1)
        agree = (pct[:, cols] >= min_percentile).sum(axis=1) \
            if min_percentile is not None else numpy.zeros(len(sub), dtype=int)
        keep = numpy.ones(len(sub), dtype=bool)
        if min_score is not None:
            keep &= best >= min_score
        if min_percentile is not None:
            keep &= best_pct >= min_percentile
        rows = [i for i in numpy.nonzero(keep)[0].tolist()
                if (not projects or set(index[i]["project_ids"].split("|")) & set(projects))
                and (not kinds or index[i]["kind"] in kinds)]
        # Best first; ties by row, so the same filter gives the same list.
        rows.sort(key=lambda i: (-float(best[i]), i))
        if top:
            rows = rows[:top]
        for rank, i in enumerate(rows, 1):
            q = queries[cols[best_col[i]]]
            out.append(dict({c: index[i].get(c, "") for c in CONTEXT}, label_id=lid, rank=rank,
                            score=f"{best[i]:.6f}", percentile=f"{best_pct[i]:.3f}",
                            best_query_id=q["query_id"], best_query=q["text"],
                            queries_agreeing=int(agree[i]), queries=len(cols)))
    return out


def paragraph_rollup(rows):
    """paragraph_hits rows: per label and paragraph, its best unit."""
    best, count = {}, defaultdict(int)
    for h in rows:
        key = (h["label_id"], h["paragraph_id"])
        count[key] += 1
        if key not in best or float(h["score"]) > float(best[key]["score"]):
            best[key] = h
    out = [{"label_id": h["label_id"], "paragraph_id": h["paragraph_id"],
            "doc_id": h["doc_id"], "project_ids": h["project_ids"],
            "component_number": h["component_number"], "component_key": h["component_key"],
            "best_score": h["score"], "best_percentile": h["percentile"],
            "best_unit_id": h["unit_id"], "best_query_id": h["best_query_id"],
            "units_hit": count[key]} for key, h in best.items()]
    out.sort(key=lambda r: (r["label_id"], -float(r["best_score"]), r["paragraph_id"]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("label_set", help="a label set in inputs/taxonomy/ or analysis/labels/ "
                                      "(the file name without .csv): assets, measures")
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    key = "" if args.dry_run else openrouter.key()
    search(args.label_set, args.data, api_key=key, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
