"""The published decision tables: every decision read once from the scores and the control panel,
into the tables the dashboards' views read (docs/method/decisions.md, docs/method/postgres.md).

  publish(conn, data)   rewrite measure_findings, paragraph_grades, unit_assets,
                        package_assets, commitment_package_links, commitments and
                        commitment_members (the commitment rule, no model call), the
                        label tables, then the views"""
import contextlib, os, pickle, tempfile, time

from wbg_portfolio.decide import asset_map, commitments, kept, links, questions as Q, scores, types
from wbg_portfolio.publish import load_pg
from wbg_portfolio.shared import control_panel, labels


# ---------------------------------------------------------------- the tables

def _probs(answer):
    pr = {int(k): float(v) for k, v in answer["probabilities"].items()}
    return {f"p{i}": f"{pr.get(i, 0.0):.4f}" for i in range(4)}


def measure_rows(conn, corpus, names, ua, stats=None):
    """One row per scored sentence x measure, yielded one at a time: there is one for every pair ever
    asked, and a list of them was most of what a publish held in memory. stats, a dict, collects the
    count of pairs waiting for a second look and of committed pairs with no digital answer; it is
    complete once the rows have all been taken."""
    stats = {} if stats is None else stats
    dig, dig_floor, instrument = kept.digital_scores(conn), kept.digital_floor(), kept.instruments(conn)
    for name in names:
        units = kept.measure_units(conn, corpus, name)
        tps = types.types_of(conn, corpus, name)
        placed, use_placed = types.type_places(conn, name), control_panel.flag("types.place_use")
        pats = labels.load_patterns(name)
        mapping = labels.type_resolution(name)[0]
        for uid, u in units.items():
            r = corpus.row(uid)
            stats["waiting"] = stats.get("waiting", 0) + u["waiting"]
            stats["no_digital_answer"] = stats.get("no_digital_answer", 0) + (
                u["committed"] and uid not in dig)
            own, win, level = ua.get(uid, ({}, [], "none"))
            best = max(own, key=own.get) if own else ""
            probs = tps.get(uid, {})
            yes = types.type_winners(probs) if u["committed"] else []
            shown = []
            for t in yes:
                t2 = mapping.get((u["label_id"], t), t)
                if t2 not in shown:
                    shown.append(t2)
            # a kept sentence no type reached on its own may have been placed under one (type_place); the
            # placement is always published beside the types, and counts as the type only when switched on
            place = placed.get(uid, "") if u["committed"] and not yes else ""
            place = mapping.get((u["label_id"], place), place) if place else ""
            if place and use_placed:
                shown = [place]
            text = corpus.texts[uid]
            digital = kept.is_digital(dig.get(uid), dig_floor)
            yield {
                "label_set": name, "label_id": u["label_id"], "unit_id": uid, "kind": r.get("kind", ""),
                "paragraph_id": r["paragraph_id"], "doc_id": r["doc_id"], "project_ids": r.get("project_ids", ""),
                "component_number": r.get("component_number", ""),
                "subcomponent_number": r.get("subcomponent_number", ""),
                "component_key": r.get("component_key", ""), "copies": r.get("copies", ""),
                "route": u["route"], "round": u["round"], "score": f"{u['cosine']:.6f}",
                "patterns": "|".join(p["pattern_id"] for p in pats if p["regex"].search(text)),
                "firmness": commitments.firmness(text),
                "asset_unit": best, "asset_p_unit": f"{own[best]:.4f}" if best else "",
                "assets_yes": "|".join(a for a, _ in win) if level == "unit" else "",
                "asset_link": win[0][0] if win else "", "asset_link_level": level,
                "asset_link_p": f"{win[0][1]:.4f}" if win and win[0][1] is not None else "",
                "asset_links": "|".join(a for a, _ in win),
                "template_projects": r.get("template_projects", ""),
                "template_share": r.get("template_share", ""),
                "sent": "true", "committed": str(u["committed"] and digital).lower(),
                "measure_rule": str(u["committed"]).lower(),
                "confidence": f"{float(u['answer'].get('confidence', 0) or 0):.3f}",
                **_probs(u["answer"]), "p_committed_calibrated": f"{u['posterior']:.4f}",
                "types_yes": "|".join(shown), "best_type": shown[0] if shown else "",
                "best_p": f"{probs[yes[0]]:.3f}" if yes else "", "type_placed": place,
                "score_first": f"{u['score_first']:.4f}",
                "score_context": "" if u["score_context"] is None else f"{u['score_context']:.4f}",
                "second_grade": "" if u["second_grade"] is None else f"{u['second_grade']:g}",
                "is_digital": str(digital).lower(),
                "digital_p": f"{dig[uid]:.4f}" if uid in dig else "",
                "instrument": instrument.get(uid, ""),
                "model_served": u["served"] or "", "text": text}


def spooled(rows, cols, data=None, keep=None, files=None):
    """(an open file of the rows, how many, the ones `keep` says yes to). A table with a row per
    sentence is not held as a list: its rows are written to a temporary file under the data folder as
    they are made, one tuple each in `cols` order, and only the rows a later step reads stay in
    memory. They cannot go straight into the table: making them reads the scores on the same
    connection the table is copied through. read_spool() gives the rows back; closing the file
    removes it."""
    spool = tempfile.TemporaryFile(dir=data if data and os.path.isdir(data) else None)
    if files is not None:
        files.enter_context(spool)          # closed with the caller's stack, even if the rows fail to come
    chosen, n = [], 0
    for r in rows:
        pickle.dump(tuple(r.get(c) for c in cols), spool, pickle.HIGHEST_PROTOCOL)
        n += 1
        if keep and keep(r):
            chosen.append(r)
    return spool, n, chosen


def read_spool(spool, n, cols):
    spool.seek(0)
    for _ in range(n):
        yield dict(zip(cols, pickle.load(spool)))


def grade_rows(conn, corpus, amap):
    """The paragraph_grades rows, one at a time: one per sentence and asset asked."""
    for lset, lid, uid, score, answer, served, route, rnd, cos, rank in scores.scores(conn, "asset"):
        if uid not in corpus.row_of:
            continue
        r = corpus.row(uid)
        yield {"label_set": lset, "unit_id": uid, "paragraph_id": r["paragraph_id"],
               "doc_id": r["doc_id"], "project_ids": r.get("project_ids", ""),
               "component_number": r.get("component_number", ""), "label_id": lid,
               "asked": "true", "route": route, "round": rnd, "best_cosine": f"{float(cos or 0):.6f}",
               "confidence": f"{float(answer.get('confidence', 0) or 0):.3f}", **_probs(answer),
               "p_committed_calibrated": f"{amap[uid][lid]:.4f}", "model_served": served or ""}


def unit_asset_rows(corpus, ua, type_of=None, second=None):
    """The unit_assets rows, one at a time: one per sentence and asset it has, or one with no asset.
    `type_of` is asset_types() and `second` asset_second_looks(): a row's subtype_id is the chat
    model's type of that asset for that sentence, '' where none was asked."""
    type_of, second = type_of or {}, second or {}
    for r in corpus.index:
        uid = r["unit_id"]
        own, win, level = ua[uid]
        best = max(own, key=own.get) if own else ""
        base = {"unit_id": uid, "paragraph_id": r["paragraph_id"], "project_ids": r.get("project_ids", ""),
                "asset_level": level, "own_best_asset_id": best,
                "own_best_probability": f"{own[best]:.4f}" if best else ""}
        chat_assets = "|".join(second.get(uid, []))
        for k, (a, p) in enumerate(win, 1):
            yield dict(base, asset_rank=k, asset_id=a, subtype_id=type_of.get((uid, a), ""),
                       second_look_asset_id=chat_assets, probability="" if p is None else f"{p:.4f}")
        if not win:
            yield dict(base, asset_rank=0, asset_id="", subtype_id="", probability="",
                       second_look_asset_id=chat_assets)


def package_asset_rows(conn, packages):
    """The package_assets rows: every package x asset the first pass asked about, with the asset's type
    where the package has the asset and its type was asked (kind package_asset_subtype)."""
    pq = Q.package_asset_questions()
    type_of, has = links.package_asset_types(conn), links.package_asset_sets(conn)
    pa = scores.posterior(conn, "package_asset", Q.ASSETS, {a: Q.sha(q) for a, q in pq.items()}, lambda i: None)
    by_pkg = {p["package_id"]: p for p in packages}
    assets = []
    for lset, aid, pid, score, answer, served, route, rnd, cos, rank in scores.scores(conn, "package_asset"):
        if pid not in by_pkg:
            continue
        assets.append({"package_id": pid, "project_id": by_pkg[pid]["project_id"], "label_id": aid,
                       "cosine": f"{float(cos or 0):.4f}", "cosine_rank": rank or "",
                       "probability": f"{float(score):.3f}", "p_calibrated": f"{pa(aid, pid, score):.3f}",
                       "has_asset": str(aid in has.get(pid, ())).lower(),
                       "subtype_id": type_of.get((pid, aid), "") if aid in has.get(pid, ()) else "",
                       "model_served": served or ""})
    return assets


def publish(conn, data, *, corpus=None, log=print, views=True):
    """Rewrite every decision table from the scores as the panel reads them
    now, then the views. Returns {table: rows}."""
    t0 = time.time()
    corpus = corpus or Q.Corpus(data)
    names = scores.measure_sets()
    amap = asset_map.asset_map(conn, corpus)
    second = asset_map.asset_second_looks(conn)
    ua = asset_map.unit_assets(corpus, amap, second)
    type_of = asset_map.asset_types(conn)
    # every temporary file is closed (and so removed) however the publish ends
    with contextlib.ExitStack() as files:
        # the three tables with a row per sentence go through files, never lists (spooled)
        def spool_of(rows, cols, keep=None):
            return spooled(rows, cols, data, keep, files)
        g_spool, n_grades, _ = spool_of(grade_rows(conn, corpus, amap), load_pg.GRADE_COLS)
        a_spool, n_assets, _ = spool_of(unit_asset_rows(corpus, ua, type_of, second), load_pg.UNIT_ASSET_COLS)
        counts = {}
        spool, n_findings, findings = spool_of(measure_rows(conn, corpus, names, ua, counts), load_pg.FINDING_COLS,
                                           keep=lambda f: f["committed"] == "true")
        if counts.get("waiting"):
            log(f"  {counts['waiting']:,} pair(s) in the band are waiting for a second look; not committed")
        if counts.get("no_digital_answer"):
            log(f"  {counts['no_digital_answer']:,} committed pair(s) have no digital answer yet; not digital")
        packages = links.load_packages(data)
        pk_assets = package_asset_rows(conn, packages)
        strengths = links.link_strength_rows(conn, corpus, names, ua, packages, type_of)
        groups, members = commitments.commitment_rows(findings, commitments.commitment_assets(ua, type_of), strengths, commitments.commitment_names())
        written = {}
        with load_pg.transaction(conn):
            load_pg.prepare(conn)
            for table, cols, rows in (("labels", load_pg.LABEL_COLS, load_pg.label_rows()),
                                      ("measure_types", load_pg.TYPE_COLS, load_pg.type_rows(data)),
                                      ("asset_subtypes", load_pg.SUBTYPE_COLS, load_pg.subtype_rows()),
                                      ("flags", load_pg.FLAG_COLS, load_pg.flag_rows()),
                                      *zip(("label_queries", "label_patterns", "label_scale"),
                                           (load_pg.QUERY_COLS, load_pg.PATTERN_COLS, load_pg.SCALE_COLS),
                                           load_pg.definition_rows()),
                                      ("measure_findings", load_pg.FINDING_COLS, read_spool(spool, n_findings, load_pg.FINDING_COLS)),
                                      ("paragraph_grades", load_pg.GRADE_COLS, read_spool(g_spool, n_grades, load_pg.GRADE_COLS)),
                                      ("unit_assets", load_pg.UNIT_ASSET_COLS, read_spool(a_spool, n_assets, load_pg.UNIT_ASSET_COLS)),
                                      ("package_assets", load_pg.PACKAGE_ASSET_COLS, pk_assets),
                                      ("commitment_package_links", load_pg.STRENGTH_COLS, strengths),
                                      ("commitments", load_pg.COMMITMENT_COLS, groups),
                                      ("commitment_members", load_pg.MEMBER_COLS, members)):
                written[table] = load_pg.load_rows(conn, table, cols, rows, "decide")[0]
            if views:
                load_pg.finish(conn, log=log)
        # The reads above opened a transaction on this connection, so the block's
        # load_rows ran as savepoints inside it. Only this commit makes the publish
        # real: without it, ./wbg_portfolio run's publish stage prints its counts and the
        # process exit throws them away, leaving the dashboards at the last publish.
    conn.commit()
    log("  postgres: " + ", ".join(f"{t} {n:,}" for t, n in written.items()) + f" ({time.time() - t0:.0f}s)")
    return written
