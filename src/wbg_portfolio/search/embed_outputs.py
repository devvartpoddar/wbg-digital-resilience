"""The files an embedding run writes beside the vector cache: the matrix, its index, the manifest
of what was paid for and served, and the run's report (src/wbg_portfolio/search/embed.py plans and pays).

The files keep the names they had when a search unit was always a sentence (sentence_emb.npy,
sentence_index.csv, sentence_embedding_manifest.json, embed_sentences.txt), and the manifest its
keys: readers and stored runs name them.
"""
import csv, json, os, socket

import numpy

from wbg_portfolio.shared import control_panel, files
from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.shared.paths import REPO as ROOT, where
from wbg_portfolio.shared.spend import tokens

MATRIX, INDEX, MANIFEST, REPORT = ("sentence_emb.npy", "sentence_index.csv",
                                   "sentence_embedding_manifest.json", "embed_sentences.txt")


def assemble(npy_path, index, root, dim, log, read_cached):
    """Write the matrix in index order, streaming so memory stays flat; `read_cached(root, sha, dim)`
    gives a vector's bytes (embed.read_cached: this file does not import embed)."""
    tmp = npy_path + ".part"
    arr = numpy.lib.format.open_memmap(tmp, mode="w+", dtype="float32",
                                       shape=(len(index), dim))
    for i, (_pid, sha) in enumerate(index):
        arr[i] = numpy.frombuffer(read_cached(root, sha, dim), dtype="<f4")
        if (i + 1) % 20000 == 0:
            log(f"  assembled {i + 1:,}/{len(index):,} rows")
    arr.flush()
    del arr
    os.replace(tmp, npy_path)


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def _matrix_shape(path):
    try:
        return tuple(numpy.load(path, mmap_mode="r").shape)
    except (OSError, ValueError):
        return None


def fmt_range(lo, hi, unit=""):
    return f"{lo:,.0f} - {hi:,.0f}{unit}"


def token_range(words, chars):
    """(low, high) token estimates from the per-word and per-character rules of
    thumb, which disagree on this corpus; the manifest records the tokens billed. The low end
    counts 1.3 tokens a word."""
    return int(words * 1.3), int(tokens(chars))


def write_index(path, cols, rows, index):
    """The index beside the matrix, a row per vector in matrix order. Every unit's context rides with
    its row, so a search result names its paragraph, document, projects and component directly."""
    by_id = {r["unit_id"]: r for r in rows}
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for i, (uid, sha) in enumerate(index):
            r = dict(by_id[uid], embedded_sha256=sha)
            w.writerow([i] + [r[c] for c in cols[1:]])


def write_matrix(args, rows, index, root, cols, stats, log, read_cached):
    """Write the index and the matrix (not the matrix again when the index is the one on disk and
    nothing was fetched: it is large); the paths of the four files, smoke_ in front with --limit."""
    prefix = "smoke_" if args.limit else ""
    paths = {"matrix": where(args.data, "embeddings", f"{prefix}{MATRIX}"),
             "index": where(args.data, "embeddings", f"{prefix}{INDEX}"),
             "manifest": where(args.data, "embeddings", f"{prefix}{MANIFEST}"),
             "report": where(args.data, "reports", f"{prefix}{REPORT}")}
    for d in (os.path.dirname(paths["matrix"]), os.path.dirname(paths["report"])):
        os.makedirs(d, exist_ok=True)
    log("")
    idx = paths["index"]
    write_index(idx + ".part", cols, rows, index)
    if stats["stored"] == 0 and _same_file(idx + ".part", idx) \
            and _matrix_shape(paths["matrix"]) == (len(index), args.dim):
        os.remove(idx + ".part")
        log(f"  {os.path.basename(paths['matrix'])} unchanged")
    else:
        assemble(paths["matrix"], index, root, args.dim, log, read_cached)
        os.replace(idx + ".part", idx)
    return paths


# The manifest's fields about the run that paid for the vectors; every other field describes the matrix on disk.
PAID_BY_RUN = ("model_served", "tokens_reported", "usd_spent", "requests", "rate_limit_headers", "created_at", "host")


def write_manifest(args, path, rows, unique, index, dropped, stats, price, pin, root, log):
    """The provenance of the vectors: what was paid for and served, and which matrix they are in."""
    manifest = {
        "model_requested": args.model,
        "model_served": stats["served_model"] or None,
        "dimensions": args.dim,
        "endpoint": "synchronous",
        "base_url": args.base_url,
        "provider_pin": pin,
        "cache_dir": os.path.relpath(root, ROOT),
        "unit": "sentences",
        "context": args.context,
        "sentences": len(rows),
        "unique_texts": len(unique),
        "rows_embedded": len(index),
        "sentences_without_a_vector": len(dropped),
        "tokens_reported": stats["tokens"],
        "usd_per_mtok": price,
        "usd_spent": round(stats["cost"], 4),
        "requests": stats["requests"],
        "rate_limit_headers": stats["rate_limit"],
        # Stamped once, with the run that paid: a run that embeds nothing keeps this stamp and its spend.
        "created_at": utc_stamp(),
        "host": socket.gethostname(),
    }
    if not stats["requests"] and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            kept = json.load(fh)
        for k in PAID_BY_RUN:                       # what the run that paid did stays with it
            if k in kept:
                manifest[k] = kept[k]
        if manifest == kept:
            log(f"  {os.path.basename(path)} kept (nothing embedded this run)")
            return
        log(f"  {os.path.basename(path)} brought up to date with the matrix on disk (nothing embedded this run)")
    files.write_atomic(path, json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def report(args, rows, unique, index, dropped, empty, failures, stats, elapsed, have, price,
           matrix_path):
    """The text of this run's report: a log of this run, so its counts and wall clock differ
    from one run to the next."""
    out = [
        f"{'search units read:':<28}{len(rows):,}",
        f"unique texts:               {len(unique):,}",
        f"cache hits before this run: {len(have) - stats['stored']:,}",
        f"requests made:              {stats['requests']:,}"
        f"   (chunks retried singly: {stats['retried_singly']})",
        f"vectors stored this run:    {stats['stored']:,}",
        f"tokens reported by the API: {stats['tokens']:,}",
        f"spend this run:             ${stats['cost']:.4f} (as the provider reported it, else ${price}/Mtok)",
        f"wall clock:                 {elapsed / 60:.1f} min",
        "",
        f"rows in {os.path.basename(matrix_path)}: {len(index):,} x {args.dim}"
        f"  ({len(index) * args.dim * 4 / 1e9:.2f} GB)",
        f"{'search units with no vector:':<28}{len(dropped)}",
    ]
    if dropped:
        out.append("  " + ", ".join(dropped[:20]))
    if empty:
        out.append(f"search units resolving empty: {len(empty)}")
    if failures:
        out += ["", f"texts that failed after retries ({len(failures)}):"]
        out += [f"  {sha[:12]}  {why}" for sha, why in failures[:20]]
    if stats["rate_limit"]:
        out += ["", "rate limit headers, for sizing a larger cohort:"]
        out += [f"  {k}: {stats['rate_limit'][k]}" for k in sorted(stats["rate_limit"])]
    out += ["", f"Requests are issued {control_panel.require('embed.workers')} at a time (embed.workers)."]
    return "\n".join(out)
