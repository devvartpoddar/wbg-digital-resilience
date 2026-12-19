"""The person-graded sheets' check (`check evaluate`): it fits the layers and gates and reports precision and
recall (docs/method/decisions.md, "Grading and evaluation"). It is the sheets' check, not a fit (the fits are layer_fit.fit and
skip_gate.fit); the file keeps its name because check.py and the tests import it so (docs/method/evaluation.md).

  fit_and_report(conn, data, corpus)   -> fits, measure_quality, data/reports/evaluate.md

Design weights (one over the item's chance of being drawn) weight every
precision and recall reported; the fits use them raised to
posterior.fit_weight_power (0 = unweighted)."""
import math

from wbg_portfolio.decide import asset_map, fits, kept, scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.evaluate import draws, layer_fit, skip_gate, weighted_scores
from wbg_portfolio.shared import control_panel, db, files, labels
from wbg_portfolio.shared.paths import where
from wbg_portfolio.shared.dates import utc_stamp


FIT_KINDS = ("type",)            # yes, unsure or no; every other kind is graded 0-3
# The kinds a layer is fitted for: its input is a sentence's vector. A package has none, and its labels are
# the assets set's ids, whose one layer row each (fits key) belongs to the asset kind.
LAYER_KINDS = ("measure", "asset", "type")
FLOOR_OF = {"measure": None, "asset": "asset.floor", "type": "floor.types", "package_asset": "link.asset_yes"}


# ---------------------------------------------------------------- evaluation

def wilson(k, n, z=1.96):
    if not n:
        return None, None
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def grades_of(conn, kind, label_set=None):
    sql = f"SELECT label_set, label_id, item_sha, design, grade, weight, stratum FROM {db.STORE}.grades WHERE kind = %s"
    params = [kind]
    if label_set:
        sql += " AND label_set = %s"
        params.append(label_set)
    sql += " ORDER BY label_set, label_id, item_sha, design"     # a fixed order: float sums repeat to the last digit
    return db.rows(conn, sql, params)


def units_by_sha(corpus):
    """{text checksum: unit}: a grade finds its sentence by checksum; sentence text is taken as unique, so two
    units with the same text map to the last in corpus order (docs/method/evaluation.md, "Assumptions")."""
    return {draws.sha(t): u for u, t in corpus.texts.items()}


def yes_of(kind, grade):
    return grade in ("yes",) if kind in FIT_KINDS else draws.counts_as_right(grade)


def blocks(conn, corpus, kind, names):
    """{label (set, id): (rows [(item, y, w, projects)], scores {item: raw},
    vectors {item: vec}, question_sha, design {item})} of a kind: every graded
    item that has a score now, matched by the text's checksum."""
    by_sha = units_by_sha(corpus)
    out = {}
    if kind in ("measure", "asset"):
        for name in names:
            units = kept.measure_units(conn, corpus, name) if kind == "measure" else None
            amap = asset_map.asset_map(conn, corpus) if kind == "asset" else None
            qs, _ = Q.graded_questions(name)
            for lset, lid, item_sha, design, grade, w, stratum in grades_of(conn, kind, name):
                u = by_sha.get(item_sha)
                if u is None or lid not in qs:
                    continue
                score = units[u]["score"] if kind == "measure" and u in units else \
                    amap.get(u, {}).get(lid) if kind == "asset" else None
                if score is None:
                    continue
                b = out.setdefault((name, lid), ([], {}, {}, Q.sha(qs[lid]), {}))
                b[0].append((u, 1 if yes_of(kind, grade) else 0, float(w or 1), set(corpus.projects(u))))
                b[1][u] = float(score)
                v = corpus.vector(u)
                if v is not None:
                    b[2][u] = v
                b[4][u] = design
    elif kind == "type":
        for name in names:
            tps = scores.scores(conn, "type", name)
            raw = {(lid, u): float(s) for _, lid, u, s, *_ in tps}
            tq = Q.type_questions(name)
            for lset, tid, item_sha, design, grade, w, stratum in grades_of(conn, kind, name):
                u = by_sha.get(item_sha)
                if u is None or (tid, u) not in raw:
                    continue
                q = next((ts[tid] for ts in tq.values() if tid in ts), None)
                b = out.setdefault((name, tid), ([], {}, {}, Q.sha(q) if q else "", {}))
                b[0].append((u, 1 if grade == "yes" else 0, float(w or 1), set(corpus.projects(u))))
                b[1][u] = raw[(tid, u)]
                v = corpus.vector(u)
                if v is not None:
                    b[2][u] = v
                b[4][u] = design
    elif kind == "package_asset":
        from wbg_portfolio.decide import links
        packages = {p["sha"]: p for p in links.load_packages(corpus.data)}
        raw = {(aid, pid): float(s) for _, aid, pid, s, *_ in scores.scores(conn, "package_asset")}
        pq = Q.package_asset_questions()
        for lset, aid, item_sha, design, grade, w, stratum in grades_of(conn, kind):
            p = packages.get(item_sha)
            if not p or (aid, p["package_id"]) not in raw:
                continue
            b = out.setdefault((Q.ASSETS, aid), ([], {}, {}, Q.sha(pq[aid]), {}))
            if not str(grade).isdigit():
                continue                 # a yes or no to the earlier fit question, not a grade of this one
            b[0].append((p["package_id"], int(yes_of(kind, grade)), float(w or 1), {p["project_id"]}))
            b[1][p["package_id"]] = raw[(aid, p["package_id"])]
            b[4][p["package_id"]] = design
    return out


def pr_table(rows, probs, floor, label):
    """Weighted precision and recall of probs against the grades at a range
    of floors, Wilson intervals on Kish's effective sample size."""
    ys, ws = [r[1] for r in rows], [r[2] for r in rows]
    ps = [probs[r[0]] for r in rows]
    f = lambda x: "-" if x is None else f"{x:.2f}"
    lines = [f"| {label}: floor | precision (95% CI) | recall (95% CI) | rows kept |", "|---|---|---|---|"]
    # the floors a table reports are the report's design (docs/method/evaluation.md, "The design numbers")
    for t in sorted({0.3, 0.5, 0.6, 0.7, 0.8, 0.9, round(floor, 2)}):
        p, r, kept = weighted_scores.weighted_pr(ps, ys, ws, t)
        nk = weighted_scores.effective_n([w for p_, w in zip(ps, ws) if p_ >= t])
        npos = weighted_scores.effective_n([w for y, w in zip(ys, ws) if y])
        pl, ph = wilson(round((p or 0) * nk), round(nk)) if p is not None and nk else (None, None)
        rl, rh = wilson(round((r or 0) * npos), round(npos)) if r is not None and npos else (None, None)
        mark = " (the floor)" if abs(t - floor) < 1e-9 else ""
        lines.append(f"| {t:.2f}{mark} | {f(p)} ({f(pl)}-{f(ph)}) | {f(r)} ({f(rl)}-{f(rh)}) | "
                     f"{sum(1 for p_ in ps if p_ >= t)} |")
    return lines


def fit_kind(conn, corpus, kind, names, log, grid=False):
    """Fit the kind's layers and (for measures and assets) gates from the
    training grades, report every grade out of sample, write the fits."""
    s = layer_fit.settings()
    bl = blocks(conn, corpus, kind, names)
    train = {k: ([r for r in b[0] if b[4][r[0]] != "eval"], b[1], b[2], b[3]) for k, b in bl.items()}
    train = {k: v for k, v in train.items() if v[0]}
    lines = [f"## {kind}", ""]
    if not bl:
        return lines + ["- no grades with a score", ""], {}
    specs = {}
    if kind in LAYER_KINDS:
        specs = layer_fit.fit_pooled(train, s) if s["pool"] else \
            {k: sp for k, (g, sc, v, q) in train.items() if (sp := layer_fit.fit(g, sc, v, q, k, s))}
        for lset in {k[0] for k in bl}:
            fits.write(conn, "layer", lset, {k[1]: dict(sp, question_sha=sp["question_sha256"])
                                             for k, sp in specs.items() if k[0] == lset},
                       label_ids={k[1] for k in bl if k[0] == lset})
    oof = layer_fit.out_of_fold_all(train, s) if train else {}
    layer_on = control_panel.flag("posterior.on")
    target = float(control_panel.require("floor.target_precision"))
    lines.append(f"- {sum(len(b[0]) for b in bl.values())} graded rows over {len(bl)} labels; layer "
                 f"{'fitted for ' + str(len(specs)) + ' labels' if specs else 'not fitted (too few grades)' if kind in LAYER_KINDS else 'not fitted (a package has no sentence vector)'}; "
                 f"posterior.on is {'on: the layer decides' if layer_on else 'off: the raw score decides'}; "
                 f"fit weights = design weight ** {s['fit_weight_power']}")
    raw_all, oof_all, ys, ws = [], [], [], []
    for k, (rows, score, vecs, qsha, design) in sorted(bl.items()):
        o = oof.get(k, {})
        for item, y, w, _ in rows:
            raw_all.append(score[item])
            oof_all.append(o.get(item, score[item]))
            ys.append(y)
            ws.append(w)
    fl = float(control_panel.require(FLOOR_OF[kind])) if FLOOR_OF.get(kind) else draws.measure_floor()
    all_rows = [(i, y, w, None) for i, (y, w) in enumerate(zip(ys, ws))]
    lines += ["", "Raw score:"] + pr_table(all_rows, dict(enumerate(raw_all)), fl, kind)
    if oof:
        lines += ["", "Layer, out of fold by project:"] + pr_table(all_rows, dict(enumerate(oof_all)), fl, kind)
        a_raw, a_oof = weighted_scores.wauc(raw_all, ys, ws), weighted_scores.wauc(oof_all, ys, ws)
        lines.append(f"- weighted AUC: raw {a_raw:.3f}, layer {a_oof:.3f}" if a_raw is not None else "")
        sug = weighted_scores.suggest_floor(oof_all if layer_on else raw_all, ys, target, ws)
    else:
        sug = weighted_scores.suggest_floor(raw_all, ys, target, ws)
    if sug and sug[1] is not None:
        f2 = lambda x: "-" if x is None else f"{x:.2f}"
        lines.append(f"- suggested floor at {target:.0%} precision on the {'layer' if layer_on and oof else 'raw score'}: "
                     f"{sug[0]:.2f} (precision {f2(sug[1])}, recall {f2(sug[2])}); the panel's is {fl}")
    if kind in ("measure", "asset"):
        lines += gate_lines(conn, corpus, kind, names, bl)
    if grid and kind == "measure" and train:
        lines += grid_lines(train, s, log)
    return lines + [""], bl


def gate_lines(conn, corpus, kind, names, bl):
    """The skip rule's gate per label from the graded yes (training rows),
    written for the next run."""
    from wbg_portfolio.decide import funnel
    out = ["", "Skip rule:"]
    by_sha = units_by_sha(corpus)
    for name in names:
        run, cos = funnel.best_cosines(name, corpus.data, corpus)
        pats = labels.load_patterns(name)
        gates = {}
        for (lset, lid), (rows, *_rest, design) in bl.items():
            if lset != name:
                continue
            pos = []
            for u, y, w, _ in rows:
                if y and design.get(u) != "eval" and cos.get(lid) is not None:
                    pos.append((float(cos[lid][corpus.row_of[u]]),
                                any(p["regex"].search(corpus.texts[u]) for p in pats if p["label_id"] == lid), w))
            # sentences named on the closing line: graded yes the pool never read
            for ls2, lid2, item_sha, design2, grade, w, stratum in grades_of(conn, "other", name if kind == "measure" else Q.ASSETS):
                u = by_sha.get(item_sha)
                if u is not None and design2 != "eval" and (kind == "asset" and lid2 == lid or kind == "measure") \
                        and cos.get(lid) is not None:
                    pos.append((float(cos[lid][corpus.row_of[u]]), False, float(w or 1)))
            got = skip_gate.fit(pos)
            if got is None:
                out.append(f"- {lset}/{lid}: {len(pos)} graded yes, too few or all pattern-matched: the panel's gate stands")
                continue
            gate, lost, n = got
            bound = skip_gate.loss_bound(lost, [p[2] for p in pos])
            gates[lid] = {"gate": gate, "lost": lost, "lost_upper_95": bound, "positives": n,
                          "question_sha": Q.sha(Q.graded_questions(name)[0][lid]), "search_run": run}
            out.append(f"- {lset}/{lid}: gate {gate:.4f} on the best cosine; {lost:.1%} of {n} graded yes below it "
                       f"(at most {bound:.0%} with 95% confidence); the next run uses it")
        fits.write(conn, "gate", name, gates)
    return out


# Design exception (docs/method/evaluation.md, "The design numbers"): the fit grid is the search space of the
# layer fit, part of the method, not a setting a person tunes.
GRID = {"sharpness": [5.0, 10.0, 20.0, 40.0, 80.0], "ridge": [0.25, 1.0, 4.0], "centroid": [True, False],
        "pool": [False, True], "fit_weight_power": [0.0, 0.5, 1.0]}


def grid_lines(train, s, log):
    """Every GRID combination out of sample, ranked by weighted log loss."""
    import itertools
    results = []
    combos = list(itertools.product(*GRID.values()))
    for i, combo in enumerate(combos):
        st = dict(s, **dict(zip(GRID, combo)))
        oof = layer_fit.out_of_fold_all(train, st)
        ll, n, aucs = 0.0, 0.0, []
        for k, (rows, score, *_rest) in train.items():
            ps = [oof.get(k, {}).get(r[0], score[r[0]]) for r in rows]
            ys, ws = [r[1] for r in rows], [r[2] for r in rows]
            tot = sum(ws)
            for p, y, w in zip(ps, ys, ws):
                p = min(max(p, 1e-6), 1 - 1e-6)
                ll -= w / tot * len(ws) * (math.log(p) if y else math.log(1 - p))
                n += w / tot * len(ws)
            a = weighted_scores.wauc(ps, ys, ws)
            if a is not None:
                aucs.append(a)
        results.append((ll / n if n else None, combo, sum(aucs) / len(aucs) if aucs else None))
        if (i + 1) % 30 == 0:
            log(f"  grid: {i + 1} of {len(combos)}")
    results.sort(key=lambda r: (r[0] is None, r[0]))
    f = lambda x: "-" if x is None else f"{x:.3f}"
    lines = ["", f"Layer settings, {len(combos)} combinations out of fold (log loss, lower is better):", "",
             "| rank | " + " | ".join(GRID) + " | log loss | mean AUC |", "|---|" + "---|" * (len(GRID) + 2)]
    for k, (ll, combo, a) in enumerate(results[:15], 1):
        lines.append(f"| {k} | " + " | ".join(str(c) for c in combo) + f" | {f(ll)} | {f(a)} |")
    return lines


def band_on(rows, units, label_id):
    """1.0 for each of rows [(unit, y, w, projects)] the published band rule commits for the label
    (kept.measure_units), else 0.0."""
    return [1.0 if (u := units.get(r[0])) and u["committed"] and u["label_id"] == label_id else 0.0 for r in rows]


def band_pr(rows, units, label_id):
    """(precision, recall) of the pairs the published band rule commits for a label, against the grades of
    rows, design-weighted; None where undefined. The figure measure_quality stores for the evaluation and
    training sheets, so it is the published rule's, not a raw score's at a floor."""
    p, r, _ = weighted_scores.weighted_pr(band_on(rows, units, label_id), [x[1] for x in rows], [x[2] for x in rows], 1.0)
    return p, r


def fit_and_report(conn, data, corpus=None, names=None, log=print, grid=False):
    """Every kind against every stored grade; fits written; measure_quality
    and data/reports/evaluate.md written. Returns the report path."""
    corpus = corpus or Corpus(data)
    names = names or [n for n in labels.label_sets() if n != Q.ASSETS]
    lines = ["# Evaluation: every decision against the grades", "",
             "Yes = graded at a grade the panel counts (read.grades; the type question, a fit question: yes). Weighted figures use each row's design weight "
             "(one over its chance of being drawn); intervals are 95 per cent Wilson on Kish's effective "
             "sample size. Training rows fit the layers and gates; evaluation rows never do. Figures on "
             "training rows are upper estimates: quote an evaluation draw's.", ""]
    quality, failed, committed = [], [], {}
    for kind, ns in (("measure", names), ("asset", [Q.ASSETS]), ("type", names), ("package_asset", names)):
        try:
            got, bl = fit_kind(conn, corpus, kind, ns, log, grid=grid and kind == "measure")
        except SystemExit as exc:
            got, bl = [f"## {kind}", "", f"- {exc}", ""], {}
            failed.append(kind)
        lines += got
        if kind == "measure":
            for (lset, lid), (rows, score, vecs, qsha, design) in sorted(bl.items()):
                for des in ("train", "eval"):
                    rs = [r for r in rows if design[r[0]] == des]
                    if not rs:
                        continue
                    if lset not in committed:
                        committed[lset] = kept.measure_units(conn, corpus, lset)
                    p, r = band_pr(rs, committed[lset], lid)
                    n_kept = int(sum(band_on(rs, committed[lset], lid)))     # the pairs the precision rests on, as the holdout sheet counts
                    quality.append({"label_set": lset, "version": "", "question_sha256": qsha,
                                    "sheet": "evaluation" if des == "eval" else "training", "graded_units": n_kept,
                                    "precision": p, "recall": r, "evaluated_at": utc_stamp(),
                                    "report_path": "data/reports/evaluate.md", "scope": "measure"})
    from wbg_portfolio.publish import decision_tables
    if "measure" in failed:
        # Replacing with nothing would delete the published figures: keep them, and say so.
        log("evaluate: the measure evaluation failed (see the report); measure_quality is left as it was")
    else:
        with conn.transaction():
            decision_tables.replace_quality(conn, quality, {"evaluation", "training"}, "evaluate")
        conn.commit()
    out = where(data, "reports", "evaluate.md")
    files.write_atomic(out, "\n".join(lines) + "\n")
    log(f"check: report -> {out}")
    if failed:        # the report keeps each failure's line; the run still ends non-zero
        raise SystemExit(f"check evaluate: the {', '.join(failed)} evaluation failed (see {out}); "
                         f"the rest of the report is written")
    return out
