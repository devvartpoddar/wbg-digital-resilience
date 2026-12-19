"""The funnel, the same for the asset map and for every measure: which
sentences a label's question goes to, the ask, and the feedback rounds below
the gate (docs/method/decisions.md).

1. Round 0: every in-scope sentence a word pattern of the label matches, plus
   every one whose best cosine over the label's phrases reaches the label's
   gate (the fitted skip gate, else the panel's starting gate; 0 asks all),
   plus every sentence the store already holds an answer for under the
   current question (nothing paid for is dropped).
2. The ask (src/wbg_portfolio/decide/ask.py).
3. Rounds (Rocchio relevance feedback, src/wbg_portfolio/decide/feedback.py): the sentences that
   count at the ask floor against those asked that do not; the next batch of
   unasked sentences nearest that query; until a round yields too few or the
   rounds run out.
4. Every answer becomes one row of <schema>.scores: kind, label set, label,
   unit, the score (src/wbg_portfolio/decide/questions.py score) and the route it was asked by.
   src/wbg_portfolio/decide/kept.py reads the band rule onto it.
"""

import numpy

from wbg_portfolio.decide import ask
from wbg_portfolio.shared import db
from wbg_portfolio.decide import feedback
from wbg_portfolio.decide import fits
from wbg_portfolio.shared import labels
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.search import score

SCORE_COLS = ["kind", "label_set", "label_id", "item_id", "state_sha", "question_sha", "score",
              "answer", "served", "route", "round", "cosine", "rank"]


def table(conn):
    return db.scores_table(conn)


def kind_of(name):
    """asset for the asset set, scratch for a set under data/scratch/
    (./wbg_portfolio try), measure otherwise."""
    if name == Q.ASSETS:
        return "asset"
    return "scratch" if labels.is_scratch(name) else "measure"


def settings(name):
    """The funnel's numbers for a set: the measures' lines, or the asset
    map's where the panel writes one."""
    asset = name == Q.ASSETS
    fb = feedback.settings(feedback.ASSET if asset else "feedback.")
    return {"gate": float(control_panel.require("asset.gate_cosine" if asset else "measure.gate_cosine")),
            "ask_floor": float(control_panel.require("asset.ask_floor" if asset else "floor.ask")),
            "top": 0 if asset else int(control_panel.require("measure.top")), **fb}


def best_cosines(name, data, corpus):
    """(search run name, {label_id: best cosine per index row})."""
    folder, _ = score.run_folder(name, data)
    queries, scores, index = score.load_run(folder, data)
    if len(index) != len(corpus.index):
        raise SystemExit(f"{name}: the search run and the corpus disagree on rows")
    cols = {}
    for j, q in enumerate(queries):
        cols.setdefault(q["label_id"], []).append(j)
    import os
    return os.path.basename(folder), {lid: numpy.asarray(scores[:, js]).max(axis=1)
                                      for lid, js in cols.items()}


def stored_units(conn, model, corpus, qshas, states):
    """{label_id: set of unit ids} the store already answers under the
    current questions, so a sentence once asked stays scored."""
    db.temp_keys(conn, "funnel_states", ["state_sha", "unit_id"],
                 [(s, u) for u, s in states.items()])
    got = db.rows(conn, f"SELECT a.question_sha, k.unit_id FROM {db.STORE}.answers a "
                  f"JOIN funnel_states k USING (state_sha) WHERE a.model = %s AND a.question_sha = ANY(%s)",
                  (model, list(qshas.values())))
    by_q = {q: lid for lid, q in qshas.items()}
    out = {lid: set() for lid in qshas}
    for q, u in got:
        out[by_q[q]].add(u)
    return out


def up_to_date(conn, kind, name, fingerprint):
    """True when the last finished run of this set had the same fingerprint (the questions, gates,
    patterns, settings, search run and the state of every sentence in scope) and its scores are still
    there: nothing a run could ask or change."""
    row = db.one(conn, f"SELECT fingerprint FROM {db.SCHEMA}.funnel_state WHERE kind = %s AND label_set = %s",
                 (kind, name))
    if not row or row[0] != fingerprint:
        return False
    n = db.one(conn, f"SELECT count(*) FROM {db.SCHEMA}.scores WHERE kind = %s AND label_set = %s", (kind, name))
    return bool(n and n[0])


def summary_from_scores(conn, kind, name, qs, ask_floor):
    rows = db.rows(conn, f"SELECT label_id, count(*), count(*) FILTER (WHERE score >= %s) FROM {db.SCHEMA}.scores "
                         f"WHERE kind = %s AND label_set = %s GROUP BY label_id", (ask_floor, kind, name))
    got = {lid: (a, y) for lid, a, y in rows}
    return {lid: {"asked": got.get(lid, (0, 0))[0], "yes": got.get(lid, (0, 0))[1], "rounds": []} for lid in qs}


def _record_round(conn, kind, name, this_run, picks, rnd, cosine):
    """Before a feedback round is asked, what it picked (and, as round 0, whether the rounds run),
    committed, so a run stopped part way can be started again and replay the same rounds."""
    with conn.transaction():
        for (u, lid), route in picks.items():
            conn.execute(f"INSERT INTO {db.SCHEMA}.funnel_rounds (kind, label_set, run, item_id, label_id, "
                         f"round, route, cosine) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                         (kind, name, this_run, u, lid, rnd, route, cosine.get((u, lid), 0.0)))
    conn.commit()


def first_round(corpus, qs, scope, cos, gate, pats, stored, top_n):
    """Round 0, why each pair is asked: near its label's queries (at the gate, or in the top_n
    cosines), a pattern hit, or an answer already stored. Returns (asked {unit: {label}}, route,
    round, cosine), the last three keyed (unit, label)."""
    asked, route, rnd_of, cosine = {}, {}, {}, {}
    for lid in qs:
        best = cos.get(lid)
        order = numpy.argsort(-best, kind="stable") if best is not None and top_n else None
        top = set(order[:top_n].tolist()) if order is not None else set()
        for u in scope:
            i = corpus.row_of[u]
            c = float(best[i]) if best is not None else 0.0
            near = c >= gate[lid] or i in top
            hit = any(p["regex"].search(corpus.texts[u]) for p in pats.get(lid, ()))
            if near or hit or u in stored[lid]:
                asked.setdefault(u, set()).add(lid)
                route[(u, lid)] = "both" if near and hit else ("pattern" if hit else
                                                              "embedding" if near else "stored")
                rnd_of[(u, lid)] = 0
                cosine[(u, lid)] = c                    # read only for what is asked
    return asked, route, rnd_of, cosine


def write_scores(conn, t, kind, name, rows, scope, projects, this_run, fingerprint):
    """In one transaction: the set's scores (table t) replace its old ones (a scoped run's only within its
    projects), the run's round record goes, and a whole-cohort run records its fingerprint."""
    with conn.transaction():
        where = "kind = %s AND label_set = %s"
        params = [kind, name]
        if projects:
            where += " AND item_id = ANY(%s)"
            params.append(scope)
        db.replace(conn, t, SCORE_COLS, rows, where, params)
        conn.execute(f"DELETE FROM {db.SCHEMA}.funnel_rounds WHERE kind = %s AND label_set = %s AND run = %s",
                     (kind, name, this_run))
        if projects is None:
            conn.execute(f"INSERT INTO {db.SCHEMA}.funnel_state (kind, label_set, fingerprint, finished_at) "
                         f"VALUES (%s, %s, %s, now()) ON CONFLICT (kind, label_set) DO UPDATE SET "
                         f"fingerprint = EXCLUDED.fingerprint, finished_at = now()", (kind, name, fingerprint))
    conn.commit()


# Exception to the 100-line rule: round 0, the feedback rounds and the write share the answers, the asked set and
# the round record, and every paid request goes through one_ask in this order; a split would pass them all around.
def run(conn, data, name, *, corpus=None, model=Q.MODEL, api_key="", dry_run=False, workers=ask.WORKERS,
        log=print, projects=None):
    """The set through the funnel; writes its scores. Returns a summary dict
    ({label_id: {asked, yes}}, calls, cost) or None when a request failed."""
    corpus = corpus or Corpus(data)
    kind = kind_of(name)
    s = settings(name)
    qs, _ = Q.graded_questions(name)
    qshas = {lid: Q.sha(q) for lid, q in qs.items()}
    run_name, cos = best_cosines(name, data, corpus)
    gate = fits.gates(conn, name, qshas, run_name, s["gate"]) if s["gate"] else {lid: 0.0 for lid in qs}
    pats = {}
    for pt in labels.load_patterns(name):
        pats.setdefault(pt["label_id"], []).append(pt)
    t = table(conn)
    scope = [r["unit_id"] for r in corpus.index if corpus.in_scope(r["unit_id"], projects)]
    states = {u: Q.sha(corpus.state(u)) for u in scope}
    print_ = Q.sha({"model": model, "states": sorted(states.items()), "questions": sorted(qshas.values()),
                    "gate": sorted(gate.items()),
                    "patterns": sorted((p["label_id"], p["pattern"], p["regex"].flags) for ps in pats.values() for p in ps),
                    "settings": sorted(s.items()), "search": run_name, "context": corpus.context})
    if projects is None and not dry_run and up_to_date(conn, kind, name, print_):
        log(f"{name}: up to date (same questions, gates, patterns, search run and settings as the "
            f"last finished run); nothing asked, scores kept")
        return {"labels": summary_from_scores(conn, kind, name, qs, s["ask_floor"]), "calls": 0,
                "cost_usd": 0.0, "skipped": True}
    stored = stored_units(conn, model, corpus, qshas, states)
    # A run of this set with these settings that was stopped before it wrote its scores left the
    # record of its rounds (funnel_rounds): what each feedback round picked, and whether the rounds
    # ran. Started again, the run replays the same rounds from it (the answers come from the store)
    # instead of taking that round's answers into round 0, so it asks and writes what the
    # uninterrupted run would have.
    this_run = Q.sha({"fingerprint": print_, "projects": sorted(projects) if projects else None})
    picked_before = {} if dry_run else {
        (u, lid): (r, rt) for u, lid, r, rt in db.rows(
            conn, f"SELECT item_id, label_id, round, route FROM {db.SCHEMA}.funnel_rounds "
                  f"WHERE kind = %s AND label_set = %s AND run = %s", (kind, name, this_run))}
    for (u, lid), (r, _) in picked_before.items():
        if r and u in stored.get(lid, ()):
            stored[lid].discard(u)
    asked, route, rnd_of, cosine = first_round(corpus, qs, scope, cos, gate, pats, stored, s["top"])
    n0 = sum(len(v) for v in asked.values())
    log(f"{name}: {len(qs)} label(s), {len(scope):,} sentences, {n0:,} questions in round 0 "
        f"(gates {', '.join(f'{l} {g:.2f}' for l, g in sorted(gate.items()))})")
    answers, total = {}, {"calls": 0, "cost_usd": 0.0, "failures": []}
    layers = fits.layers(conn, "layer", name, qshas, corpus.vector)

    def yes(u, lid):
        sc = Q.score(answers[u][lid])
        if lid in layers:
            sc = layers[lid].probability(u, sc)
        return sc >= s["ask_floor"]

    def one_ask(batch):
        items = [(u, corpus.state(u), {lid: qs[lid] for lid in sorted(lids)}) for u, lids in sorted(batch.items())]
        got, st = ask.ask(conn, model, items, stage=f"{kind}:{name}", label_set=name, api_key=api_key,
                          dry_run=dry_run, workers=workers, log=log, data=data, partial=True)
        total["calls"] += st["calls"]
        total["cost_usd"] += st["cost_usd"]
        total["failures"] += st["failures"]
        log(ask.estimate_line(name, st))
        for u, g in got.items():
            answers.setdefault(u, {}).update(g)
        for u, lid in st["refused"]:                    # refused by the provider: skipped, not scored
            batch.get(u, set()).discard(lid)
            asked.get(u, set()).discard(lid)
        return st

    st = one_ask(asked)
    if dry_run:
        fb = s["max_rounds"]
        log(f"  then up to {fb} feedback round(s) of {s['batch']} sentences a label; --dry-run: "
            f"nothing asked, nothing written")
        return None
    if total["failures"] or any(lid not in answers.get(u, {}) for u, lids in asked.items() for lid in lids):
        log(f"  {len(total['failures'])} request(s) failed; nothing written. Run again to resume.")
        return None
    history = {lid: [] for lid in qs}
    going = set(qs) if s["max_rounds"] and s["gate"] else set()
    if corpus.matrix is None and going:           # a Corpus(vectors=False): no vectors to rank by
        log("  no sentence vectors loaded: the feedback rounds are skipped")
        going = set()
    # a sentence asked in an earlier run keeps the route and round it was first
    # asked by; and when round 0 asked nothing new of a set already scored, the
    # rounds have nothing new to learn from: re-seeding them from a larger pool
    # would only move the admitted set between otherwise identical runs
    earlier = {(u, lid): (r, k) for u, lid, r, k in db.rows(
        conn, f"SELECT item_id, label_id, route, round FROM {t} WHERE kind = %s AND label_set = %s",
        (kind, name))}
    if ("", "") in picked_before:                       # this run, started before: as it decided then
        if picked_before[("", "")][1] != "rounds":
            going = set()
    else:
        if earlier and st["to_ask"] == 0:
            going = set()
        _record_round(conn, kind, name, this_run, {("", ""): "rounds" if going else "none"}, 0, {})
    for rnd in range(1, s["max_rounds"] + 1):
        lids, queries = [], []
        for lid in sorted(going):
            mine = [u for u, ls in asked.items() if lid in ls]
            q = feedback.query(corpus.matrix, [corpus.row_of[u] for u in mine if yes(u, lid)],
                               [corpus.row_of[u] for u in mine if not yes(u, lid)], s["negative_weight"])
            if q is None:
                going.discard(lid)
                continue
            lids.append(lid)
            queries.append(q)
        if not lids:
            break
        new = {}
        in_scope = set(scope)
        for lid, (order, sims) in zip(lids, feedback.ranked(corpus.matrix, queries)):
            picked = feedback.next_rows(order, lambda i, lid=lid, in_scope=in_scope: corpus.index[i]["unit_id"] in in_scope and
                                        lid not in asked.get(corpus.index[i]["unit_id"], ()), s["batch"])
            for i in picked:
                u = corpus.index[i]["unit_id"]
                new.setdefault(u, set()).add(lid)
                route[(u, lid)], rnd_of[(u, lid)] = "feedback", rnd
                cosine[(u, lid)] = float(sims[i])
        if not new:
            break
        _record_round(conn, kind, name, this_run, {(u, lid): "feedback" for u, ls in new.items() for lid in ls},
                      rnd, cosine)
        one_ask(new)
        if total["failures"]:
            log("  a feedback round failed; nothing written. Run again to resume.")
            return None
        found = {lid: 0 for lid in lids}
        for u, ls in new.items():
            asked.setdefault(u, set()).update(ls)
            for lid in ls:
                found[lid] += yes(u, lid)
        for lid in lids:
            history[lid].append({"round": rnd, "asked": sum(1 for u in new if lid in new[u]),
                                 "yes": found[lid]})
            if found[lid] < s["min_yield"]:
                going.discard(lid)
        log(f"  round {rnd}: {sum(len(v) for v in new.values()):,} questions, "
            f"{sum(found.values())} at the ask floor or more")
    # write the scores; a sentence asked in an earlier run keeps the route and
    # round it first entered the pool by, whatever gate or pattern admits it now
    for k, v in earlier.items():
        if k in route:
            route[k], rnd_of[k] = v
    rows = []
    for u, ls in asked.items():
        for lid in ls:
            a = answers[u][lid]
            rows.append({"kind": kind, "label_set": name, "label_id": lid, "item_id": u,
                         "state_sha": states[u], "question_sha": qshas[lid],
                         "score": round(Q.score(a), 6), "answer": {k: v for k, v in a.items() if k != "served"},
                         "served": a.get("served", ""), "route": route[(u, lid)],
                         "round": rnd_of[(u, lid)], "cosine": round(cosine.get((u, lid), 0.0), 6),
                         "rank": None})
    write_scores(conn, t, kind, name, rows, scope, projects, this_run, print_)
    summary = {lid: {"asked": sum(1 for u, ls in asked.items() if lid in ls),
                     "yes": sum(1 for u, ls in asked.items() if lid in ls and yes(u, lid)),
                     "rounds": history[lid]} for lid in qs}
    for lid, v in sorted(summary.items()):
        log(f"  {lid}: {v['asked']:,} asked, {v['yes']:,} at the ask floor {s['ask_floor']}"
            + (f"; rounds {[(r['asked'], r['yes']) for r in v['rounds']]}" if v["rounds"] else ""))
    log(f"  {total['calls']:,} calls, US${total['cost_usd']:.4f}; {len(rows):,} scores written")
    return {"labels": summary, "calls": total["calls"], "cost_usd": total["cost_usd"]}

