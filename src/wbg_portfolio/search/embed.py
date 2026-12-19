#!/usr/bin/env python3
"""Embed every search unit (src/wbg_portfolio/search/units.py) once and cache the vectors.

Reads  data/appraisal/{sentences,paragraphs,components}.csv and text/
Writes data/embeddings/cache/{model}.{dim}/{aa}/{sha256}.f32 (one vector per text),
       data/embeddings/sentence_emb.npy, sentence_index.csv,
       sentence_embedding_manifest.json, data/reports/embed_sentences.txt
       (the files keep the name they had when a search unit was always a sentence;
       src/wbg_portfolio/search/embed_outputs.py writes them)

The cache is keyed on the SHA-256 of the exact text embedded, so a re-run costs
nothing and an interrupted one resumes.

  PYTHONPATH=src python3 -m wbg_portfolio.search.embed [--dry-run] [--limit 5]
"""
import argparse, csv, hashlib, os, sys, time

import numpy

from wbg_portfolio.shared import control_panel, openrouter  # noqa: E402
from wbg_portfolio.shared import http  # noqa: E402
from wbg_portfolio.shared.spend import Spend, call_cost, require_window, tokens  # noqa: E402
from wbg_portfolio.shared import long_steps  # noqa: E402
from wbg_portfolio.shared.paths import data_root, where  # noqa: E402
from wbg_portfolio.search import embed_outputs, units  # noqa: E402

DEFAULT_MODEL = control_panel.require("embed.model")
DEFAULT_DIM = int(control_panel.require("embed.dimensions"))
DEFAULT_BASE = openrouter.BASE + "/v1"

# US$ a million tokens: the estimate, and the cost of a response that reports none.
PRICE_PER_MTOK = float(control_panel.require("embed.price_in_per_mtok"))

# A request carries an ARRAY of texts, so the corpus is a few hundred requests rather than
# tens of thousands of calls.
CHUNK_ITEMS = int(control_panel.require("embed.batch_items"))
CHUNK_CHARS = int(control_panel.require("embed.batch_chars"))

# The most one input may hold: the embedding model's own input limit, in characters.
MAX_TEXT_CHARS = int(control_panel.require("embed.max_text_chars"))

# A searched unit is never left out or a copy; 'copies' lists the units that print the same
# text in other documents (units.copies), pipe-separated.
SENTENCE_INDEX_COLS = ["row"] + [c for c in units.UNIT_COLS
                                 if c not in ("char_start", "char_end", "n_tokens",
                                              "left_out", "copy_of")] + ["copies",
                                                                         "embedded_sha256"]
# What is put in front of a unit's text before embedding (--context).
CONTEXTS = ("none", "section")


# Unpinned routing can serve identical text from a different provider and return a different
# vector for it. Sent with every request and recorded in the manifest.
PROVIDER_PIN = {"order": ["openai"], "allow_fallbacks": False}

# The vector length each model returns when no `dimensions` is sent, and none ever is: the
# length is the model's own, so embed.dimensions can only agree with it. A model not listed
# is not checked here; a response whose vectors all have another length stops the run (_embed_batch).
NATIVE_DIMENSIONS = {"text-embedding-3-large": 3072, "text-embedding-3-small": 1536,
                     "text-embedding-ada-002": 1536}


def _model_tail(name):
    """openai/text-embedding-3-large and text-embedding-3-large are the same
    model reached two ways, so compare on the part that names it."""
    return (name or "").split("/")[-1].split(":")[0].strip().lower()


def check_dimensions(model, dim):
    """Stop, before anything is paid, when embed.dimensions is not the length the model returns."""
    native = NATIVE_DIMENSIONS.get(_model_tail(model))
    if native and native != dim:
        raise SystemExit(f"embed: embed.dimensions is {dim}, but {model} returns {native} numbers a vector "
                         f"and the request never asks for fewer. Set embed.dimensions to {native} in "
                         f"inputs/config/control_panel.csv (a shorter vector is another model's design)")


check_dimensions(DEFAULT_MODEL, DEFAULT_DIM)


class TransportError(RuntimeError):
    """A request did not yield usable vectors. Raised by the transport, caught
    by the caller, which decides whether to split the chunk and try again."""


# --------------------------------------------------------------- the transport
#
# Everything below this line and everything above the caller is deliberately
# ignorant of how vectors arrive.

def embed_texts(texts, *, model, api_key, base_url=DEFAULT_BASE, before_retry=None):
    """Return (vectors, meta) for texts, in input order. THE transport seam. before_retry: http.request's."""
    url = base_url.rstrip("/") + "/embeddings"
    payload = {
        "model": model,
        "input": list(texts),
        "provider": PROVIDER_PIN,
    }
    try:
        r = http.request("POST", url, json=payload,
                         timeout=control_panel.require("embed.timeout_seconds"),
                         tries=control_panel.require("provider.tries"), before_retry=before_retry,
                        headers={**openrouter.OPENROUTER_HEADERS, "Authorization": f"Bearer {api_key}",
                                 "Content-Type": "application/json"})
    except http.Refused as exc:
        # Bad key, bad model, bad payload: retrying changes nothing.
        raise SystemExit(f"embed: {exc}") from None
    except (http.Transport, OSError) as exc:
        raise TransportError(str(exc)[:500]) from None
    return _parse(r, len(texts), model, sum(len(t) for t in texts))


def usd_for_tokens(n):
    """US$ `n` tokens cost at PRICE_PER_MTOK."""
    return n / 1e6 * PRICE_PER_MTOK


def estimate_usd(chars):
    """US$ embedding `chars` characters may cost (spend.tokens at PRICE_PER_MTOK): the one estimate."""
    return usd_for_tokens(tokens(chars))


def hold_usd(texts):
    """The most a request of these texts can cost, held against the cap before it is sent: a token is at
    least one byte of UTF-8, so the bytes bound the tokens; twice, for the per-text retry of a failed chunk."""
    return usd_for_tokens(2 * sum(len(t.encode("utf-8")) for t in texts))


def _parse(response, n_expected, model, chars=0):
    try:
        data = response.json()
    except ValueError:
        raise TransportError(f"response was not JSON: {response.text[:200]}")
    if not data.get("data") and data.get("error"):
        raise TransportError(f"api error: {str(data['error'])[:300]}")

    items = data.get("data") or []
    if len(items) != n_expected:
        raise TransportError(f"asked for {n_expected} vectors, got {len(items)}")

    # The response carries an explicit index per item.
    ordered = [None] * n_expected
    for item in items:
        i = item.get("index")
        if not isinstance(i, int) or not 0 <= i < n_expected:
            raise TransportError(f"item index {i!r} outside 0..{n_expected - 1}")
        if ordered[i] is not None:
            raise TransportError(f"index {i} returned twice")
        vec = item.get("embedding")
        if not isinstance(vec, list) or not vec:
            raise TransportError(f"item {i} carries no embedding")
        ordered[i] = vec

    # A response that names no model cannot be checked; the provider pin is what holds, and the
    # manifest records model_served as null for it. Stopping would block every such run.
    served = data.get("model") or ""
    # A mismatch means the provider pin did not hold, and vectors from a different model are
    # not comparable with the ones already cached.
    if served and _model_tail(served) != _model_tail(model):
        raise SystemExit(f"embed: asked for {model!r}, served {served!r}. "
                         f"The provider pin did not hold; stopping before the "
                         f"cache mixes two models.")

    usage = data.get("usage") or {}
    return ordered, {
        "tokens": int(usage.get("total_tokens") or usage.get("prompt_tokens") or 0),
        "cost": call_cost(usage, PRICE_PER_MTOK, upper_bound=estimate_usd(chars)),
        "model": served or model,
        # Provider rate limits, not price, decide whether a synchronous run scales.
        "rate_limit": {k.lower(): v for k, v in response.headers.items()
                       if k.lower().startswith("x-ratelimit")},
    }


# -------------------------------------------------------------------- the cache

def cache_root(data_dir, model, dim):
    slug = model.replace("/", "__").replace(":", "_") + f".{dim}"
    return where(data_dir, "embeddings", "cache", slug)


def cache_path(root, sha):
    # Sharded on the first byte: 256 directories, a few thousand files each.
    return os.path.join(root, sha[:2], sha + ".f32")


def is_cached(root, sha, dim):
    """Whether the vector is stored whole: read_cached would return it. Only
    the file's size is read, so a check over every text reads no vectors."""
    try:
        return os.path.getsize(cache_path(root, sha)) == dim * 4
    except OSError:
        return False


def read_cached(root, sha, dim):
    """The stored vector as bytes, or None if it is not there."""
    path = cache_path(root, sha)
    try:
        if os.path.getsize(path) != dim * 4:
            return None
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def write_cached(root, sha, blob):
    path = cache_path(root, sha)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, path)


def pack(vec, dim):
    """float32 bytes for one vector, after the checks that decide whether it is
    allowed into the cache at all."""
    if len(vec) != dim:
        raise TransportError(f"expected {dim} dimensions, got {len(vec)}")
    arr = numpy.asarray(vec, dtype="<f4")
    norm = float(numpy.linalg.norm(arr))
    # The model returns unit vectors: a norm far from 1 (a truncated or foreign body, a zero
    # vector, a NaN or an infinity) fails this one test.
    if not 0.9 <= norm <= 1.1:
        raise TransportError(f"vector norm {norm:.4f} is not ~1")
    return arr.tobytes()


# ------------------------------------------------------------------ the corpus

def context_prefix(row, paras):
    """The 'section' design's prefix for a unit, from its paragraph's row."""
    p = paras.get(row.get("paragraph_id", row.get("unit_id")), {})
    parts = []
    if p.get("section_title"):
        parts.append(f"Section: {p['section_title'].strip()}.")
    name = (p.get("subcomponent_name") if row.get("subcomponent_number") else "") or \
        p.get("component_name") or ""
    if name:
        parts.append(f"Component: {name.strip()}.")
    return " ".join(parts)


def resolve(data_dir, rows, id_field="unit_id", context="none", paras=None):
    """Unit text pulled back out of the clean files by offset, with the
    hash recorded at cleaning time re-checked against it."""
    cache, order, unique, empty = {}, [], {}, []
    for row in rows:
        did = row["doc_id"]
        if did not in cache:
            path = where(data_dir, "text", f"{did}.txt")
            with open(path, encoding="utf-8") as fh:
                cache[did] = fh.read()
        body = cache[did][int(row["char_start"]):int(row["char_end"])]
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        if sha != row["text_sha256"]:
            raise SystemExit(
                f"embed: {row[id_field]} does not match its recorded hash.\n"
                f"  paragraphs.csv and data/appraisal/text/ have diverged - re-run "
                f"src/wbg_portfolio/prepare/paragraphs.py before embedding.")
        if not body.strip():
            empty.append(row[id_field])
            continue
        # A list item is embedded with the sentence that introduces its list
        # (units.lead_ins), so '(b) towers;' carries what the towers are for.
        if row.get("lead_in_start"):
            lead = cache[did][int(row["lead_in_start"]):int(row["lead_in_end"])]
            body = lead + "\n" + body
        if context == "section":
            prefix = context_prefix(row, paras or {})
            if prefix:
                body = prefix + "\n" + body
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()   # of the text embedded
        if len(body) > MAX_TEXT_CHARS:
            raise SystemExit(
                f"embed: {row[id_field]} is {len(body):,} characters, over "
                f"the {MAX_TEXT_CHARS:,} ceiling. Truncating would cache a vector "
                f"under the hash of text it does not describe; fix the cleaner.")
        order.append((row[id_field], sha))
        unique.setdefault(sha, body)
    return order, unique, empty


def chunked(shas, unique):
    """Group unique texts into requests, capped by count and by characters."""
    batch, chars = [], 0
    for sha in shas:
        size = len(unique[sha])
        if batch and (len(batch) >= CHUNK_ITEMS or chars + size > CHUNK_CHARS):
            yield batch
            batch, chars = [], 0
        batch.append(sha)
        chars += size
    if batch:
        yield batch


EMBED_WORKERS = int(control_panel.require("embed.workers"))   # requests in flight at once


def _embed_batch(n, total, batch, unique, root, dim, *, model, api_key, base_url, log, before_retry=None):
    """One request, with the per-text retry. Returns (requests, tokens, cost,
    stored, retried_singly, rate_limit, served, failures). A request that stops the run (a refusal,
    a model not served, a dimension that does not agree) carries what was paid before it as `.paid`."""
    texts = [unique[s] for s in batch]
    requests_, n_tokens, cost, stored, singly, failures, rate_limit, served = 0, 0, 0.0, 0, 0, [], {}, ""
    try:
        try:
            vectors, meta = embed_texts(texts, model=model, api_key=api_key, base_url=base_url,
                                        before_retry=before_retry)
            requests_ += 1
            n_tokens += meta["tokens"]
            cost += meta["cost"]
            rate_limit = meta["rate_limit"] or rate_limit
            served = meta["model"] or served
            _refuse_another_size(vectors, dim)
            for sha, vec in zip(batch, vectors):
                write_cached(root, sha, pack(vec, dim))
                stored += 1
        except TransportError as exc:
            # One bad input must not cost the rest of the chunk: retry a text at a time.
            log(f"  chunk {n}/{total} failed ({exc}); retrying singly")
            singly += 1
            for sha in batch:
                if is_cached(root, sha, dim):
                    continue
                try:
                    vectors, meta = embed_texts([unique[sha]], model=model, api_key=api_key,
                                                base_url=base_url, before_retry=before_retry)
                    requests_ += 1
                    n_tokens += meta["tokens"]
                    cost += meta["cost"]
                    write_cached(root, sha, pack(vectors[0], dim))
                    stored += 1
                except TransportError as inner:
                    failures.append((sha, str(inner)[:200]))
    except SystemExit as stop:
        stop.paid = (requests_, n_tokens, cost)
        raise
    return requests_, n_tokens, cost, stored, singly, rate_limit, served, failures


def _refuse_another_size(vectors, dim):
    """Stop when every vector of a request has one length that is not embed.dimensions: it is the setting
    that is wrong, and retrying the texts one at a time would pay for the same mistake again."""
    sizes = {len(v) for v in vectors}
    if len(vectors) > 1 and len(sizes) == 1 and sizes != {dim}:
        raise SystemExit(f"embed: the model returned {sizes.pop()} numbers a vector, and embed.dimensions is "
                         f"{dim}; stopping before anything more is paid. Set embed.dimensions to the length "
                         f"the model returns (the request never asks for another)")


def _record_paid(spend, future, estimate):
    """Put into the ledger what a request that stopped the run had paid, and release its hold."""
    paid = getattr(future.exception(), "paid", None)
    if paid:                                    # a stop before the request (the cap) held nothing
        spend.add(paid[2], calls=paid[0], check=False, release=estimate)


def fetch_missing(todo, unique, root, dim, *, model, api_key, base_url, log, spend,
                  workers=EMBED_WORKERS):
    """Embed and cache every text in todo, several requests in flight at
    once. `spend` (a spend.Spend) holds each request's worst case (hold_usd) against the cap before it
    is sent and takes its cost as it is paid (a Spend is made only under a cap). A run that
    stops (the cap, a refused request) first records what the requests already paid cost.
    Returns (stats, failures)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    stats = {"requests": 0, "tokens": 0, "cost": 0.0, "stored": 0, "retried_singly": 0}
    rate_limit, served = {}, ""
    failures = []
    batches = list(chunked(todo, unique))
    estimates = [hold_usd(unique[s] for s in batch) for batch in batches]

    def sent(n, batch):
        first = estimates[n - 1]
        spend.hold(first)

        def hold_retry():                  # a try whose reply was lost may have been charged: hold the next one too
            spend.hold(first)
            estimates[n - 1] += first
        return _embed_batch(n, len(batches), batch, unique, root, dim,
                            model=model, api_key=api_key, base_url=base_url, log=log, before_retry=hold_retry)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(sent, n, batch): n for n, batch in enumerate(batches, 1)}
        progress = long_steps.Progress("  embed: requests", len(batches), log)
        counted = set()
        for f in as_completed(futures):
            counted.add(f)
            try:
                r, t, c, st, sg, rl, sv, fl = f.result()
                if r or c:
                    spend.add(c, calls=r, release=estimates[futures[f] - 1])
                else:
                    spend.release(estimates[futures[f] - 1])
            except SystemExit as stop:               # the cap, a refused request, a model not served
                pool.shutdown(wait=True, cancel_futures=True)       # nothing more is asked
                if f.exception() is stop:
                    _record_paid(spend, f, estimates[futures[f] - 1])
                for g in futures:                                   # what was in flight is paid: record it
                    if g not in counted and g.done() and not g.cancelled():
                        if g.exception() is None:
                            r2, _, c2 = g.result()[:3]
                            spend.add(c2, calls=r2, check=False, release=estimates[futures[g] - 1])
                        elif isinstance(g.exception(), SystemExit):
                            _record_paid(spend, g, estimates[futures[g] - 1])
                raise
            stats["requests"] += r
            stats["tokens"] += t
            stats["cost"] += c
            stats["stored"] += st
            stats["retried_singly"] += sg
            rate_limit = rl or rate_limit
            served = sv or served
            failures.extend(fl)
            progress.step(f"{stats['stored']:,} vectors cached")
    stats["rate_limit"] = rate_limit
    stats["served_model"] = served
    failures.sort()
    return stats, failures


def rows_to_embed(data, limit, log):
    """The search units that are neither left out nor a copy of another, each with the units that
    copy it; the first `limit` with --limit."""
    every = units.search_units(data)
    dupes = units.copies(every)
    rows = [dict(u, copies="|".join(dupes.get(u["unit_id"], [])))
            for u in every if not u["left_out"] and not u["copy_of"]]
    why = {}
    for u in every:
        if u["left_out"]:
            why[u["left_out"]] = why.get(u["left_out"], 0) + 1
    log(f"left out:        {sum(why.values()):,} ("
        + (", ".join(f"{k} {n:,}" for k, n in sorted(why.items())) or "none")
        + f"), {sum(1 for u in every if u['copy_of']):,} copies of another unit")
    return rows[:limit] if limit else rows


def _arguments():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--dim", type=int, default=DEFAULT_DIM)
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--dry-run", action="store_true",
                    help="counts and estimated spend; makes no network call")
    ap.add_argument("--limit", type=int, default=0,
                    help="first N units; artifacts go to data/embeddings/smoke_*")
    ap.add_argument("--context", choices=CONTEXTS, default="none",
                    help="what is embedded in front of a sentence: its list lead-in alone "
                         "(none) or also its section title and component heading (section)")
    return ap.parse_args()


def _plan(args, log):
    """What there is to embed, logged with its estimate: (rows, order, unique, empty, root, todo, have)."""
    rows = rows_to_embed(args.data, args.limit, log)
    paras = {}
    if args.context != "none":
        with open(where(args.data, "appraisal", "paragraphs.csv"), newline="",
                  encoding="utf-8") as fh:
            paras = {r["paragraph_id"]: r for r in csv.DictReader(fh)}
    order, unique, empty = resolve(args.data, rows, "unit_id", args.context, paras)
    root = cache_root(args.data, args.model, args.dim)
    have = {sha for sha in unique if is_cached(root, sha, args.dim)}
    todo = [sha for sha in unique if sha not in have]
    chars = sum(len(unique[s]) for s in todo)
    lo, hi = embed_outputs.token_range(sum(len(unique[s].split()) for s in todo), chars)
    log(f"{'search units:':<17}{len(rows):,}" + (f"  (--limit {args.limit})" if args.limit else ""))
    log(f"unique texts:    {len(unique):,}  "
        f"(deduplication removes {len(order) - len(unique):,})")
    log(f"already cached:  {len(have):,}")
    log(f"to embed:        {len(todo):,}  ({chars:,} characters)")
    log(f"estimated:       {embed_outputs.fmt_range(lo, hi)} tokens  ->  "
        f"${usd_for_tokens(lo):.2f} - ${estimate_usd(chars):.2f}")
    if empty:
        log(f"resolved empty:  {len(empty)} (excluded: {', '.join(empty[:5])})")
    return rows, order, unique, empty, root, todo


def _fetch(args, todo, unique, root, log):
    """The paid step: (stats, failures), checked against --max-spend before the first request and
    counted in the ledger as each request is paid, so a stop keeps the record of what was spent."""
    stats = {"requests": 0, "tokens": 0, "cost": 0.0, "stored": 0,
             "retried_singly": 0, "rate_limit": {}, "served_model": ""}
    if not todo:
        return stats, []
    require_window("embed")
    api_key = openrouter.key(required=True)
    log("")
    from wbg_portfolio.shared import db
    with db.connect() as conn:
        db.ensure(conn)
        with Spend(conn, "embed", "sentences", args.model) as sp:
            sp.check(estimate_usd(sum(len(unique[s]) for s in todo)))
            return fetch_missing(todo, unique, root, args.dim, model=args.model, api_key=api_key,
                                 base_url=args.base_url, log=log, spend=sp)


def main():
    args = _arguments()
    check_dimensions(args.model, args.dim)

    def log(msg):
        print(msg, flush=True)

    rows, order, unique, empty, root, todo = _plan(args, log)
    if args.dry_run:
        log("\n--dry-run: no request made, nothing written")
        return 0
    started = time.time()
    stats, failures = _fetch(args, todo, unique, root, log)
    elapsed = time.time() - started

    # Rebuilt from disk rather than from what the run believes it stored, so a vector that
    # failed to land is absent from the index rather than trusted.
    have = {sha for sha in unique if is_cached(root, sha, args.dim)}
    index = [(pid, sha) for pid, sha in order if sha in have]
    dropped = [pid for pid, sha in order if sha not in have]
    paths = embed_outputs.write_matrix(args, rows, index, root, SENTENCE_INDEX_COLS, stats, log, read_cached)
    embed_outputs.write_manifest(args, paths["manifest"], rows, unique, index, dropped, stats,
                                 PRICE_PER_MTOK, PROVIDER_PIN, root, log)
    body = embed_outputs.report(args, rows, unique, index, dropped, empty, failures, stats, elapsed,
                                have, PRICE_PER_MTOK, paths["matrix"])
    with open(paths["report"], "w", encoding="utf-8") as fh:
        fh.write(body + "\n")
    log("")
    log(body)
    log(f"\nwrote {paths['matrix']}\nwrote {paths['index']}\nwrote {paths['manifest']}\nwrote {paths['report']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
