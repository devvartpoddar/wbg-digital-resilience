"""The evaluation sample (docs/method/evaluation.md): a reproducible Poisson draw with unequal chances from
what is published, so three grader models can mark it and the thresholds can be tuned on one part and
reported on the other.

  draw(conn, data, seed, dry_run=False) -> {kind: rows}   writes data/samples/s<seed>/<kind>.jsonl

Four kinds of item, each a population read from the published tables (db.SCHEMA) and the stored scores:

  measure          every scored sentence x measure (measure_findings)
  package_measure  every package x measure with a package_measure score, and the packages never asked it
  link             every kept sentence x package linked in commitment_package_links, at its published level
  asset            every kept sentence (is_committed and is_digital, in measure_findings)

Each unit falls in one region of its stored scores, and each region has a target: the number of its
units the sample should hold in expectation. A unit's chance pi is its region's target over the region's
size (at most 1); a measure whose expected count is under MEASURE_MIN has the chances of its pairs from
0.3 up raised until it reaches it, and a project whose expected count is over PROJECT_CAP of the kind's
total has its chances scaled down to the cap. A unit is in the sample when a hash of the seed, the kind and
its ids, read as a number in [0, 1), is below pi; a second, independent hash puts it in the tuning set
(TUNING of them) or the holdout set. Every row carries pi, so every estimate weighs it by 1 / pi.

The regions and their targets are regions.py, the chances and the draw by them chances.py, the populations
populations.py; this file reads a drawn sample and writes one.

Nothing here assumes a threshold: the regions are fixed bins of the scores, what is kept is read from the
published tables, and what a package has is read through decide (the settings loader). The rows carry the
text the graders are shown (sentence, the paragraph with the sentence marked, section, component,
lead-in; package description, category, component, method, amount), so they are data, never committed.
"""
import json
import os
import re
from collections import Counter

from wbg_portfolio.decide import asset_map
from wbg_portfolio.decide import types
from wbg_portfolio.decide.corpus import Corpus, window
from wbg_portfolio.evaluate import chances, populations, regions
from wbg_portfolio.evaluate.hashing import uniform
from wbg_portfolio.shared import control_panel, db, files
from wbg_portfolio.shared.paths import where

KINDS = ("measure", "package_measure", "link", "asset")
TYPES_ASKED = int(control_panel.require("evaluation.types_asked"))       # kept pairs also asked the types, expected
PARAGRAPH_CHARS = int(control_panel.require("evaluation.paragraph_chars"))  # of a paragraph a grader is shown


def folder(data, seed):
    return where(data, "samples", f"s{seed}")


def path_of(data, seed, kind):
    return os.path.join(folder(data, seed), f"{kind}.jsonl")


def read(data, seed, kind):
    """The rows of one kind of a drawn sample ([] when the file is missing)."""
    p = path_of(data, seed, kind)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def require_whole(data, seed):
    """Stop unless the seed's sample is whole: the manifest (written last) and every kind's file exist, so
    a draw killed part way is never graded or tuned as if it were the sample."""
    missing = [n for n, p in [("sample.json", os.path.join(folder(data, seed), "sample.json"))]
               + [(f"{k}.jsonl", path_of(data, seed, k)) for k in KINDS] if not os.path.exists(p)]
    if missing:
        raise SystemExit(f"check: the sample of seed {seed} is not whole ({', '.join(missing)} missing in "
                         f"{folder(data, seed)}); run check sample first (a part-drawn seed is never used: "
                         f"remove its folder and draw again, or use another --seed)")


# ------------------------------------------------------------------ text

def mark(paragraph, sentence):
    """The paragraph with the sentence marked >>> <<< (the trial ruler's mark), cut to PARAGRAPH_CHARS
    around the sentence."""
    p, s = paragraph or "", sentence or ""
    i = p.find(s)
    if i < 0:
        s2, p2 = re.sub(r"\s+", " ", s), re.sub(r"\s+", " ", p)
        i = p2.find(s2)
        if i >= 0:
            p, s = p2, s2
    if i < 0:                       # the paragraph does not hold the sentence: show it alone, never a context it is not in
        return ">>> " + s + " <<<"
    lo, hi = window(len(p), i, i + len(s), PARAGRAPH_CHARS)
    return p[lo:i] + ">>> " + s + " <<<" + p[i + len(s):hi]


def sentence_text(corpus, uid):
    """The fields a grader is shown of a sentence."""
    text = corpus.texts[uid]
    parts = text.split("\n")          # the corpus text is any list lead-in lines, then the sentence: the last line
    body, lead = parts[-1], "\n".join(parts[:-1])
    r = corpus.row(uid)
    return {"sentence": body, "lead_in": lead,
            "section": corpus.paras.get(r["paragraph_id"], {}).get("section_title", ""),
            "component": corpus.component(uid),
            "paragraph": mark(corpus.paragraph_text(r["paragraph_id"]), body)}


# ------------------------------------------------------------------ the draw

def shown(kind, u, corpus, packages, seed, q_types):
    """A drawn unit with the text the graders are shown (and, for a measure pair, whether it is also asked the types)."""
    u = dict(u, kind=kind)
    u.pop("group", None)
    if kind in ("measure", "asset", "link"):
        u.update(sentence_text(corpus, u["unit_id"]))
    if kind in ("package_measure", "link"):
        p = packages[u["package_id"]]
        u.update(package=p["description"], category=p["category"], method=p["method"], amount=p["amount"],
                 package_component=p["component"], status=p["status"])
    if kind == "measure":
        u["ask_types"] = bool(u["kept"] and u["type_scores"] and uniform(seed, f"types\t{u['key']}") < q_types)
        u["types_pi"] = u["pi"] * q_types if u["ask_types"] else None
    return u


def draw(conn, data, seed, corpus=None, log=print, dry_run=False):
    """Draw the sample for a seed (refuses a seed already drawn) or, with dry_run, print the expected counts
    per region only. Returns {kind: drawn rows}. (Over 60 lines on purpose: one run of steps, each reading what the
    one before it made; the steps share the corpus, the populations and the chances.)"""
    out_dir = folder(data, seed)
    if os.path.exists(os.path.join(out_dir, "sample.json")) and not dry_run:
        raise SystemExit(f"check sample: {out_dir} is drawn and may be graded; use another --seed")
    # The corpus first: building it is the largest moment of memory, and it settles before the
    # populations are read. The measure population is read as columns (Population), not a dict a pair.
    corpus = corpus or Corpus(data)
    log("check sample: corpus read")
    pop, kept = populations.measure_population(conn)
    log(f"check sample: {len(pop):,} sentence x measure pair(s) read, {len(kept):,} kept")
    kept_units = {uid for _, uid, _ in kept}
    s_ = db.SCHEMA
    need = ("measure_findings", "unit_assets", "commitment_package_links")
    missing = [t for t in need if not db.exists(conn, f"{s_}.{t}")]
    if missing:
        raise SystemExit(f"check sample: {s_} has no {', '.join(missing)}; publish first")
    ua = db.rows(conn, f"SELECT unit_id, asset_rank, asset_id, subtype_id, asset_level, own_best_probability, "
                       f"second_look_asset_id, project_ids FROM {s_}.unit_assets WHERE unit_id = ANY(%s) "
                       f"ORDER BY unit_id, asset_rank",
                 (sorted(kept_units),))
    link_rows = db.rows(conn, f"SELECT project_id, label_set, unit_id, package_id, strength, shared_asset_ids, strong_p, "
                          f"level, level_rank, same_type, component_relation, sentence_component, package_component, "
                          f"package_cancelled FROM {s_}.commitment_package_links "
                          f"ORDER BY label_set, unit_id, package_id, project_id")
    # the type and asset probabilities as publish reads them (through a fitted layer when one is on)
    type_scores = {}
    for name in sorted(set(pop.lsets)):
        for uid, probs in types.types_of(conn, corpus, name).items():
            type_scores[(name, uid)] = dict(probs)
    pop.type_scores = type_scores
    own = asset_map.asset_map(conn, corpus, only=kept_units)
    packages = populations.load_packages(data)
    units = {"asset": populations.asset_units(kept, ua, own),
             "package_measure": populations.package_measure_units(conn, kept, packages, seed),
             "link": populations.link_units(link_rows, packages, populations.commitments_of(conn))}
    # A unit that cannot be shown to a grader (its sentence is not in this data folder's corpus, or its
    # package not in the package list) is left out of the population before the chances are set, so every
    # drawn unit is graded and the weighted totals are of the population that can be graded, not short
    # of it; how many were left out is reported and kept in the manifest.
    left_out = {}
    n = len(pop)
    pop.keep([u in corpus.texts for u in pop.uids])
    left_out["measure"] = n - len(pop)
    for kind in KINDS:
        if kind == "measure":
            continue
        ok = [u for u in units[kind]
              if (kind not in ("asset", "link") or u["unit_id"] in corpus.texts)
              and (kind not in ("package_measure", "link") or u["package_id"] in packages)]
        left_out[kind] = len(units[kind]) - len(ok)
        units[kind] = ok
    lines, short = [], []
    for kind in KINDS:
        if left_out[kind]:
            lines.append(f"{kind}: {left_out[kind]:,} unit(s) left out of the population before the draw: not in the "
                         f"corpus or the package list of this data folder")
        if kind == "measure":
            short = chances.chances_columns(pop, regions.TARGETS["measure"], minimum=chances.MEASURE_MIN)
            lines += chances.expected_lines_columns(kind, pop, short)
            continue
        targets = regions.asset_targets(units[kind]) if kind == "asset" else regions.TARGETS[kind]
        chances.chances(units[kind], targets)
        lines += chances.expected_lines(kind, units[kind])
    kept_e = float(sum(pop.pi[i] for i in range(len(pop)) if pop.kept(i)
                       and (pop.lsets[i], pop.uids[i]) in type_scores))
    q_types = min(1.0, TYPES_ASKED / kept_e) if kept_e else 0.0
    lines.append(f"types: about {min(TYPES_ASKED, kept_e):,.0f} kept measure pair(s) of the sample also asked "
                 f"their measure's types (chance {q_types:.3f} each)")
    for line in lines:
        log(line)
    if dry_run:
        log("check sample: --dry-run: nothing drawn or written")
        return {}
    rows = {}
    for kind in KINDS:
        drawn = chances.drawn_columns(pop, seed) if kind == "measure" else chances.drawn(units[kind], seed, kind)
        rows[kind] = [shown(kind, u, corpus, packages, seed, q_types) for u in drawn]
    for kind in KINDS:
        files.write_atomic(path_of(data, seed, kind),
                            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows[kind]))
        sets = Counter(r["set"] for r in rows[kind])
        log(f"check sample: {kind}: {len(rows[kind]):,} drawn ({sets['tuning']:,} tuning, {sets['holdout']:,} "
            f"holdout) -> {path_of(data, seed, kind)}")
    manifest = {"seed": seed, "schema": db.SCHEMA, "store": db.STORE,
                "drawn": {k: len(v) for k, v in rows.items()},
                "expected": dict({k: round(sum(u["pi"] for u in units[k]), 1) for k in units},
                                 measure=round(float(pop.pi.sum()), 1)),
                "population": dict({k: len(units[k]) for k in units}, measure=len(pop)),
                "left_out_before_draw": left_out,
                "types_chance": q_types,
                "short_of_minimum": short}
    files.write_atomic(os.path.join(out_dir, "sample.json"), json.dumps(manifest, indent=1, sort_keys=True))
    return rows
