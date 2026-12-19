"""The scores: what each question's answer is stored as, how a step asks and writes them, and how
every rule reads them.

A score is the model's answer to one question about one item (src/wbg_portfolio/decide/funnel.py and the
steps after it write them). A rule reads only the rows asked with the question as it is written now,
through the label's probability layer when one is fitted and on (docs/method/decisions.md)."""
from wbg_portfolio.decide import ask, fits, funnel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared import db, labels


# ---------------------------------------------------------------- reading scores

def measure_sets():
    """Every measure set (every label set but the assets)."""
    return [n for n in labels.label_sets() if n != Q.ASSETS]


def question_shas(kind, label_set=None):
    """{(label_set, label_id): sha} of the question each label of a kind is asked now (every measure
    set for a measure-level kind when no set is named). A score stored under another sha was asked
    under an earlier wording and is not an answer to the current question."""
    if kind in ("measure", "measure_ctx", "measure_second", "type", "type_place", "package_measure"):
        out = {}
        for name in ([label_set] if label_set else measure_sets()):
            labs, scale = Q.load(name)
            for lab in labs:
                if kind == "measure":
                    q = {lab["id"]: Q.graded_question(lab, scale)}
                elif kind == "measure_ctx":
                    q = {lab["id"]: Q.in_context(Q.graded_question(lab, scale))}
                elif kind == "measure_second":
                    q = {lab["id"]: Q.second_grade_question(lab, scale)}
                elif kind == "package_measure":
                    q = {lab["id"]: Q.package_measure_question(lab)}
                elif kind == "type_place":
                    q = {lab["id"]: Q.type_place_question(lab, Q.placement_types(name, lab))}
                else:
                    q = {**Q.type_questions(name).get(lab["id"], {}),
                         **Q.oth_type_questions(name).get(lab["id"], {})}
                out.update({(name, lid): Q.sha(x) for lid, x in q.items()})
        return out
    if kind == "digital":
        qs = {"digital": Q.digital_question()}
    elif kind == "policy":
        qs = {"policy": Q.policy_question()}
    elif kind == "asset":
        qs = Q.graded_questions(Q.ASSETS)[0]
    elif kind == "asset_second":
        qs = {"second": Q.asset_second_question(Q.asset_catalogue()[0])}
    elif kind == "asset_subtype":
        assets, subtypes = Q.asset_catalogue()
        qs = {a["id"]: Q.asset_subtype_question(a, subtypes[a["id"]]) for a in assets if subtypes.get(a["id"])}
    elif kind == "package_asset":
        qs = Q.package_asset_questions()
    elif kind == "package_asset_second":
        qs = {a["id"]: Q.package_asset_second_question(a) for a in Q.asset_catalogue()[0]}
    elif kind == "package_asset_subtype":
        qs = Q.package_subtype_questions()
    else:
        raise ValueError(f"scores: no current question known for kind {kind!r}")
    lset = kind if kind in ("digital", "policy") else Q.ASSETS
    return {(lset, lid): Q.sha(q) for lid, q in qs.items()}


IGNORED = {}            # (kind, label_set) -> rows the last read left out as asked under an earlier question


def scores(conn, kind, label_set=None, log=print, light=False):
    """Rows of the scores table for a kind (and set) whose question is the current one
    (question_shas). A row asked under an earlier wording is left out, read as not asked yet, and
    counted in IGNORED; the count is logged once per kind, set and number. light=True returns only
    (label_set, label_id, item_id, score): for a reader of those four, the answer JSON of half a
    million rows is a gigabyte it does not need."""
    t = f"{db.SCHEMA}.scores"
    if not db.exists(conn, t):
        return []
    cols = ("label_set, label_id, item_id, score" if light else
            "label_set, label_id, item_id, score, answer, served, route, round, cosine, rank")
    sql = f"SELECT {cols}, question_sha FROM {t} WHERE kind = %s"
    params = [kind]
    if label_set:
        sql += " AND label_set = %s"
        params.append(label_set)
    current = question_shas(kind, label_set)
    out, dropped = [], 0
    for r in db.rows(conn, sql + " ORDER BY label_set, label_id, item_id", params):
        if current.get((r[0], r[1])) == r[-1]:
            out.append(r[:-1])
        else:
            dropped += 1
    key = (kind, label_set or "")
    if dropped and IGNORED.get(key) != dropped and log:
        log(f"  scores: {dropped:,} {kind} row(s){' of ' + label_set if label_set else ''} were asked under an "
            f"earlier wording of the question; ignored (read as not asked yet)")
    IGNORED[key] = dropped
    return out


def posterior(conn, kind, label_set, qshas, vector_of):
    """probability(label_id, item, score): through the label's layer when fitted and on."""
    lays = fits.layers(conn, "layer", label_set, qshas, vector_of)

    def p(lid, item, score):
        lay = lays.get(lid)
        return lay.probability(item, score) if lay else float(score)
    return p


def choices(conn, kind, label_set=None):
    """{(item_id, label_id): the option picked} of a kind the chat model answers with one choice
    (asset_subtype, package_asset_subtype, type_place); absent where the question was not asked or
    answered."""
    out = {}
    for _, lid, item, _, answer, *_ in scores(conn, kind, label_set):
        labs = (answer or {}).get("labels") or []
        if labs:
            out[(item, lid)] = labs[0]
    return out


def has_scores(conn, kind):
    """Whether any score of this kind is stored (what a dry run needs of the step before)."""
    t = f"{db.SCHEMA}.scores"
    return db.exists(conn, t) and bool(db.one(conn, f"SELECT count(*) FROM {t} WHERE kind = %s", (kind,))[0])


def write_scores(conn, kind, label_set, rows, replace_where=None, params=()):
    t = funnel.table(conn)
    with conn.transaction():
        where_ = "kind = %s AND label_set = %s" + (f" AND {replace_where}" if replace_where else "")
        db.replace(conn, t, funnel.SCORE_COLS, rows, where_, [kind, label_set, *params])
    conn.commit()


def cannot_estimate(conn, dry_run, log, step, *needs, digital=False):
    """On a dry run, say so when a step this one reads has not run: (kind, step name) pairs, and
    with digital the digital step. True when it said so, so the caller returns
    before printing a number (0) that is not an estimate."""
    if not dry_run:
        return False
    needs = needs + ((("digital", "digital"),) if digital else ())
    missing = [name for kind, name in needs if not has_scores(conn, kind)]
    for name in missing:
        log(f"  {step}: cannot estimate until {name} has run")
    return bool(missing)


def write_scoped(conn, kind, label_set, rows, scope=None, replace_where="item_id = ANY(%s)"):
    """write_scores replacing the kind's rows of the set (scope None: all of them) or only the
    rows `replace_where` picks out of the items in scope (a run over named projects replaces
    only its own rows)."""
    if scope is None:
        write_scores(conn, kind, label_set, rows)
    else:
        write_scores(conn, kind, label_set, rows, replace_where, [sorted(scope)])


def row(kind, label_set, label_id, item, state, q, answer, route="", rnd=0, cosine=None, rank=None, score=None):
    """A scores row. score: the answer's P(yes) of a fit question unless the step names it."""
    score = Q.score(answer, fit=True) if score is None else score
    return {"kind": kind, "label_set": label_set, "label_id": label_id, "item_id": item,
            "state_sha": Q.sha(state), "question_sha": Q.sha(q), "score": round(float(score), 6),
            "answer": {k: v for k, v in answer.items() if k != "served"}, "served": answer.get("served", ""),
            "route": route, "round": rnd, "cosine": None if cosine is None else round(cosine, 6), "rank": rank}


def answers(conn, model, items, stage, name, api_key, dry_run, workers, log, data):
    got, st = ask.ask(conn, model, items, stage=stage, label_set=name, api_key=api_key, dry_run=dry_run,
                      workers=workers, log=log, data=data)
    log(ask.estimate_line(stage, st))
    if dry_run:
        return None
    skipped = ask.refused_items(st)
    if st["failures"] or len(got) + len(skipped) < len(items):
        log(f"  {len(st['failures'])} request(s) failed; nothing written. Run again to resume.")
        return None
    return got
