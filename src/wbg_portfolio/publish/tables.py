"""The published decision tables: their columns, the label tables beside them, and the publish that
reads every decision once from the scores and the control panel into the tables the dashboards'
views read (docs/method/decisions.md, docs/method/postgres.md).

  prepare(conn)         create each decision table empty when it is missing, so every view builds
  publish(conn, data)   rewrite measure_findings, paragraph_grades, unit_assets,
                        package_assets, commitment_package_links, commitments and
                        commitment_members (the commitment rule, no model call), the
                        label tables, then the views
  replace_quality       the quality rows an evaluation writes, replaced whole"""
import contextlib, os, pickle, tempfile, time

from wbg_portfolio.decide import asset_map, commitments, kept, links, scores, types
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.publish import postgres, schema as S, views
from wbg_portfolio.shared import control_panel, db, labels
from wbg_portfolio.shared.paths import file_sha256
from wbg_portfolio.shared.paths import where


# The decision tables, by their CSV column names.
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


def replace_quality(conn, rows, sheets, source):
    """Replace the measure_quality rows of the named sheets with rows, keeping every other sheet's (the
    evaluation of person-graded sheets writes evaluation and training; the sample's tuning writes holdout).
    In the caller's transaction. The table is changed in place, never dropped: a DROP ... CASCADE here took
    wbg.measure_summary (17_measure_pages.sql) with it on 2026-12-02 and the app's measure page failed."""
    prepare(conn)
    t = postgres.ident("measure_quality")
    sheet, scope = S.rename("measure_quality", "sheet"), S.rename("measure_quality", "scope")
    conn.execute(f'DELETE FROM {t} WHERE "{sheet}" = ANY(%s)', (sorted(sheets),))
    conn.execute(f'UPDATE {t} SET "{scope}" = \'measure\' WHERE coalesce("{scope}", \'\') = \'\'')
    return postgres.load_rows(conn, "measure_quality", QUALITY_COLS, list(rows), source, recreate=False)


def prepare(conn):
    """The schema, the loads table, and every decision table created empty
    where missing, so the views always build."""
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {db.SCHEMA}")
    conn.execute(f"CREATE TABLE IF NOT EXISTS {postgres.loads()} (table_name text, source_sha256 text, "
                 f"row_count integer, loaded_at timestamptz)")
    for table, cols in DECISION_TABLES.items():
        kind = conn.execute("SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = %s AND c.relname = %s", (db.SCHEMA, table)).fetchone()
        if kind and kind[0] in ("v", "m"):
            # a view of the same name from an earlier publish (commitments was a view until 2026-11-21):
            # the views are rebuilt after the tables
            conn.execute(f"DROP {'MATERIALIZED VIEW' if kind[0] == 'm' else 'VIEW'} {postgres.ident(table)} CASCADE")
        if not db.exists(conn, postgres.ident(table)):
            postgres.create_table(conn, table, cols)
        else:
            # a table left by an earlier publish can lack columns added since (measure_quality.scope made
            # the views fail on 2026-11-21): add them, so the views build; the owning load replaces the rows
            have = {c for (c,) in conn.execute("SELECT column_name FROM information_schema.columns "
                                               "WHERE table_schema = %s AND table_name = %s", (db.SCHEMA, table))}
            for c in cols:
                n = S.rename(table, c)
                if n not in have:
                    conn.execute(f'ALTER TABLE {postgres.ident(table)} ADD COLUMN "{n}" {S.col_type(n)}')
    db.scores_table(conn)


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


def publish(conn, data, *, corpus=None, log=print, with_views=True):
    """Rewrite every decision table from the scores as the panel reads them
    now, then the views. Returns {table: rows}. with_views=False (a test's
    shortcut) is refused on a schema that holds views: replacing a table drops
    every view over it, and the app's pages would fail until the next publish."""
    if not with_views:
        held = conn.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = %s AND c.relkind IN ('v', 'm')", (db.SCHEMA,)).fetchone()[0]
        if held:
            raise SystemExit(f"publish: schema {db.SCHEMA} holds {held} view(s), which a publish without "
                             "the views would drop; publish with the views")
    t0 = time.time()
    corpus = corpus or Corpus(data)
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
        g_spool, n_grades, _ = spool_of(grade_rows(conn, corpus, amap), GRADE_COLS)
        a_spool, n_assets, _ = spool_of(unit_asset_rows(corpus, ua, type_of, second), UNIT_ASSET_COLS)
        counts = {}
        spool, n_findings, findings = spool_of(measure_rows(conn, corpus, names, ua, counts), FINDING_COLS,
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
        with postgres.transaction(conn):
            prepare(conn)
            for table, cols, rows in (("labels", LABEL_COLS, label_rows()),
                                      ("measure_types", TYPE_COLS, type_rows(data)),
                                      ("asset_subtypes", SUBTYPE_COLS, subtype_rows()),
                                      ("flags", FLAG_COLS, flag_rows()),
                                      *zip(("label_queries", "label_patterns", "label_scale"),
                                           (QUERY_COLS, PATTERN_COLS, SCALE_COLS),
                                           definition_rows()),
                                      ("measure_findings", FINDING_COLS, read_spool(spool, n_findings, FINDING_COLS)),
                                      ("paragraph_grades", GRADE_COLS, read_spool(g_spool, n_grades, GRADE_COLS)),
                                      ("unit_assets", UNIT_ASSET_COLS, read_spool(a_spool, n_assets, UNIT_ASSET_COLS)),
                                      ("package_assets", PACKAGE_ASSET_COLS, pk_assets),
                                      ("commitment_package_links", STRENGTH_COLS, strengths),
                                      ("commitments", COMMITMENT_COLS, groups),
                                      ("commitment_members", MEMBER_COLS, members)):
                written[table] = postgres.load_rows(conn, table, cols, rows, "decide")[0]
            if with_views:
                views.finish(conn, log=log)
        # The reads above opened a transaction on this connection, so the block's
        # load_rows ran as savepoints inside it. Only this commit makes the publish
        # real: without it, ./wbg_portfolio run's publish stage prints its counts and the
        # process exit throws them away, leaving the dashboards at the last publish.
    conn.commit()
    log("  postgres: " + ", ".join(f"{t} {n:,}" for t, n in written.items()) + f" ({time.time() - t0:.0f}s)")
    return written
