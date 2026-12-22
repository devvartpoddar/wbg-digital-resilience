"""The tasks a person or an agent grades (`check draw`; the graded sample is sample.py)
(docs/method/decisions.md, "Grading and evaluation").

  draw_tasks(conn, data, corpus, seed, design)   -> data/review/tasks_s<seed>.jsonl

A task is one decision on one item, self-contained: the sentence (or
package), its passage, project, section and component, the label's name
and definition, the exact question the model was asked, the scale, and the
values allowed. Each item carries its design weight: one over its chance of
being drawn."""
import hashlib, json, math, os
from collections import defaultdict

from wbg_portfolio.decide import asset_map, kept, links, scores, types
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.evaluate.hashing import uniform
from wbg_portfolio.shared import control_panel, files, labels
from wbg_portfolio.shared.paths import where


# Design exception (docs/method/evaluation.md, "The design numbers"): the strata sizes and bands below are the
# draw's design, fixed so drawn tasks stay comparable; they are not settings a person tunes.
NEAR = 0.2                       # "near" a floor: within this of it
ELUSION_BAND = 0.10              # "near" a gate: within this much below it
TRAIN = {"measure": {"train:near": 30, "train:far": 10}, "asset": {"train:near": 15, "train:far": 5},
         "asset_paragraph": 60, "random": 50, "package_assets": 15}
EVAL = {"committed_total": 900, "not_committed": 30, "asset": {"eval:asset_yes": 20, "eval:asset_no": 5},
        "asset_paragraph": 40, "random": 50, "package_assets": 15}
ELUSION = {"near": 25, "far": 25}
GRADES = ["0", "1", "2", "3", "unsure"]
YES_NO = ["yes", "no", "unsure"]


def measure_floor():
    """The cut the evaluation reads a measure's first-pass score at, and the draw's "near" strata
    are measured from (floor.default); the pipeline's own commitment is the band rule."""
    return float(control_panel.require("floor.default"))


def counts_as_right(grade):
    """Whether a 0-3 grade counts as right: the lowest grade the panel adds up (read.grades). The one rule the
    model graders' truth, the person-graded sheets and the fits read."""
    return int(grade) >= min(control_panel.grades())


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def stratum_chances(members, targets):
    """{item: chance}: each stratum's target over its size, the largest over
    an item's strata, at most 1."""
    size = defaultdict(int)
    for strata in members.values():
        for s in set(strata):
            size[s] += 1
    out = {}
    for item, strata in members.items():
        p = max((min(1.0, targets.get(s, 0) / size[s]) for s in set(strata)), default=0.0)
        if p > 0:
            out[item] = p
    return out


def band(x, bands):
    return next((b[0] for b in bands if b[1] <= x < b[2]), None)


BANDS = [("p<0.3", 0.0, 0.3), ("p0.3-0.5", 0.3, 0.5), ("p0.5-0.7", 0.5, 0.7), ("p0.7+", 0.7, 1.01)]


# ---------------------------------------------------------------- what the decisions say

def frames(conn, data, corpus, names):
    """Everything the draw reads, from the scores as the panel reads them."""
    f = {"measures": {}, "names": {}}
    for name in names:
        units = kept.measure_units(conn, corpus, name)
        if not units:
            continue
        lab = Q.load(name)[0][0]
        f["measures"][name] = {"units": units, "label_id": lab["id"], "name": lab["name"],
                               "definition": lab["definition"], "floor": measure_floor(),
                               "types": types.types_of(conn, corpus, name),
                               "type_defs": {t["type_id"]: t for t in labels.load_types(name)}}
    amap = asset_map.asset_map(conn, corpus)
    assets = Q.load(Q.ASSETS)[0]
    f["assets"] = {"amap": amap, "ua": asset_map.unit_assets(corpus, amap), "defs": {a["id"]: a for a in assets},
                   "floor": float(control_panel.require("asset.floor"))}
    f["packages"] = {p["package_id"]: p for p in links.load_packages(data)}
    f["package_assets"] = [(lset, aid, pid, float(score)) for lset, aid, pid, score, *_ in
                           scores.scores(conn, "package_asset") if pid in f["packages"]]
    return f


def items_and_targets(f, corpus, design, data):
    """({item: [stratum]}, {stratum: target}) over sentences and packages. An
    item is (kind, id, lines): the lines a stratum wants answered together."""
    items, targets = defaultdict(list), {}
    ev = design == "eval"
    add = lambda key, s: items[key].append(s)
    if design == "elusion":
        from wbg_portfolio.decide import funnel
        for name, m in f["measures"].items():
            run, cos = funnel.best_cosines(name, data, corpus)
            gate = funnel.settings(name)["gate"]
            lid = m["label_id"]
            for r in corpus.index:
                uid = r["unit_id"]
                if uid in m["units"] or cos.get(lid) is None:
                    continue
                c = float(cos[lid][corpus.row_of[uid]])
                s = "near" if c >= gate - ELUSION_BAND else "far"
                add(("sentence", uid, (("measure", name),)), f"elusion:{name}:{s}")
                targets[f"elusion:{name}:{s}"] = ELUSION[s]
        return items, targets
    per_yes = math.ceil(EVAL["committed_total"] / max(1, len(f["measures"])))
    for name, m in f["measures"].items():
        for uid, u in m["units"].items():
            if ev:
                s = "eval:committed" if u["committed"] else "eval:not_committed"
            else:
                s = "train:near" if abs(u["posterior"] - m["floor"]) <= NEAR else "train:far"
            add(("sentence", uid, (("measure", name),)), f"measure:{name}:{s}")
        if ev:
            targets[f"measure:{name}:eval:committed"] = per_yes
            targets[f"measure:{name}:eval:not_committed"] = EVAL["not_committed"]
        else:
            for s, n in TRAIN["measure"].items():
                targets[f"measure:{name}:{s}"] = n
    a = f["assets"]
    for uid, own in a["amap"].items():
        if uid not in corpus.row_of:
            continue
        _, win, level = a["ua"][uid]
        winners = {x for x, _ in win}
        for asset, p in own.items():
            if ev:
                s = "eval:asset_yes" if level == "unit" and asset in winners else "eval:asset_no"
            else:
                s = "train:near" if abs(p - a["floor"]) <= NEAR else "train:far"
            add(("sentence", uid, (("asset", asset),)), f"asset:{asset}:{s}")
    for asset in a["defs"]:
        for s, n in (EVAL if ev else TRAIN)["asset"].items():
            targets[f"asset:{asset}:{s}"] = n
    for uid, (own, win, level) in a["ua"].items():
        if level == "paragraph":
            for asset, _ in win:
                add(("sentence", uid, (("asset", asset),)), "asset_paragraph")
    targets["asset_paragraph"] = (EVAL if ev else TRAIN)["asset_paragraph"]
    for r in corpus.index:
        add(("sentence", r["unit_id"], (("block",),)), "random")
    targets["random"] = (EVAL if ev else TRAIN)["random"]
    pre = "eval:" if ev else ""
    for lset, aid, pid, score in f["package_assets"]:
        s = band(score, BANDS)
        if s:
            add(("package", pid, (("package_asset", aid),)), f"package_assets:{pre}{s}")
    for s, *_ in BANDS:
        targets[f"package_assets:{pre}{s}"] = (EVAL if ev else TRAIN)["package_assets"]
    return items, targets


def line_chances(chance, f):
    """{(kind, id): {line: chance}}: a line's chance is the largest of the
    items it is in; the asset lines of a shown commitment take at least its
    measure line's chance, so measure and asset are judged together."""
    out = defaultdict(dict)
    for (kind, key, lines), p in chance.items():
        d = out[(kind, key)]
        for ln in lines:
            d[ln] = max(d.get(ln, 0.0), p)
    ua = f["assets"]["ua"]
    for name, m in f["measures"].items():
        for (kind, uid), d in out.items():
            p, u = d.get(("measure", name)), m["units"].get(uid)
            if kind == "sentence" and p and u and u["committed"]:
                for asset in links.linked_assets(ua.get(uid, ({}, [], "none"))):
                    d[("asset", asset)] = max(d.get(("asset", asset), 0.0), p)
    return out


def draw_lines(lines, seed):
    """[(key, chance, {line: chance})] in draw order: one uniform per item
    (permanent random numbers) decides all its lines, so each line is shown
    with exactly its own chance."""
    got = []
    for key, d in lines.items():
        x = uniform(seed, key)
        shown = {ln: p for ln, p in d.items() if x < p}
        if shown:
            got.append((x, key, max(d.values()), shown))
    return [(key, c, shown) for _, key, c, shown in sorted(got)]


def strata_of(items, key):
    out = defaultdict(set)
    for (kind, k, lines), ss in items.items():
        if (kind, k) == key:
            for ln in lines:
                out[ln].update(ss)
    return out


# ---------------------------------------------------------------- tasks

def tasks_path(data, seed):
    return where(data, "review", f"tasks_s{seed}.jsonl")


def _mark(corpus, uid):
    """The paragraph with the sentence marked »like this« for a person's task sheet; the marker a model grader
    is sent is sample.mark's, whose bytes are part of every stored answer, so the two stay apart."""
    r = corpus.row(uid)
    para = corpus.paragraph_text(r["paragraph_id"])
    body = corpus.texts[uid].split("\n")[-1]
    i = para.find(body)
    return para[:i] + "»" + body + "«" + para[i + len(body):] if i >= 0 else para


def build_tasks(f, corpus, drawn, items, design, seed, scale):
    """One task per decision line, self-contained. (Over 60 lines on purpose: one loop whose branches are the task
    kinds and share the block's running counter k; a split by kind would pass k and the block around.)"""
    out = []
    graded_q = {name: Q.graded_questions(name)[0] for name in f["measures"]}
    asset_q, _ = Q.graded_questions(Q.ASSETS)
    type_q = {name: Q.type_questions(name)[m["label_id"]] for name, m in f["measures"].items()}
    pk_q = Q.package_asset_questions()
    scale_text = [f"{i} = {g}" for i, g in enumerate(scale)]
    fit_text = [f"{v} = {g.split(':', 1)[1].strip()}" for v, g in zip(("no", "unsure", "yes"), Q.FIT_SCALE)]
    for n, ((kind, key), chance, shown) in enumerate(drawn, 1):
        block = f"{'S' if kind == 'sentence' else 'K'}{n:04d}"
        strata = strata_of(items, (kind, key))
        base = {"block": block, "design": design, "seed": seed, "block_chance": round(chance, 6)}
        if kind == "sentence":
            uid = key
            r = corpus.row(uid)
            base.update(unit_id=uid, item_sha=sha(corpus.texts[uid]), sentence=corpus.texts[uid],
                        paragraph=_mark(corpus, uid), project_ids=corpus.projects(uid),
                        section=corpus.paras.get(r["paragraph_id"], {}).get("section_title", ""),
                        component=corpus.component(uid))
        else:
            p = f["packages"][key]
            base.update(package_id=key, item_sha=p["sha"], package=p["text"], project_ids=[p["project_id"]],
                        component=p["component"])
        k = 0
        for ln, p in sorted(shown.items(), key=lambda x: (x[0][0] != "measure", x[0])):
            k += 1
            t = dict(base, task_id=f"{block}.{k:02d}", chance=round(p, 6), weight=round(1 / p, 6),
                     strata=sorted(strata.get(ln, ())))
            if ln[0] == "measure":
                name = ln[1]
                m = f["measures"][name]
                t.update(kind="measure", label_set=name, label_id=m["label_id"], label_name=m["name"],
                         definition=m["definition"],
                         question=graded_q[name][m["label_id"]]["instructions"], scale=scale_text,
                         answer="grade", allowed=GRADES)
                out.append(t)
                if m["units"].get(uid, {}).get("committed"):
                    for tid, td in sorted(m["type_defs"].items()):
                        k += 1
                        out.append(dict(base, task_id=f"{block}.{k:02d}", chance=t["chance"], weight=t["weight"],
                                        strata=t["strata"], kind="type", label_set=name, label_id=tid,
                                        label_name=td["type_name"], definition=td["definition"],
                                        parent={"label_set": name, "task_id": t["task_id"],
                                                "note": "answer only when the measure task is graded 2 or 3"},
                                        question=type_q[name][tid]["instructions"], scale=fit_text,
                                        answer="grade", allowed=YES_NO))
            elif ln[0] == "asset":
                a = f["assets"]["defs"][ln[1]]
                t.update(kind="asset", label_set=Q.ASSETS, label_id=ln[1], label_name=a["name"],
                         definition=a["definition"], question=asset_q[ln[1]]["instructions"], scale=scale_text,
                         answer="grade", allowed=GRADES)
                out.append(t)
            elif ln[0] == "block":
                k -= 1
            elif ln[0] == "package_asset":
                a = f["assets"]["defs"][ln[1]]
                # the pipeline's own question (questions.package_asset_questions), graded on its scale
                t.update(kind="package_asset", label_set=Q.ASSETS, label_id=ln[1], label_name=a["name"],
                         definition=a["definition"], question=pk_q[ln[1]]["instructions"],
                         scale=[f"{i} = {g}" for i, g in enumerate(pk_q[ln[1]]["criteria"])],
                         answer="grade", allowed=GRADES)
                out.append(t)
        # the closing task: anything else that applies (measures and assets not listed)
        k += 1
        listed = {x["label_set"] if x["kind"] == "measure" else x["label_id"]
                  for x in out if x["block"] == block and x["kind"] in ("measure", "asset", "package_asset")}
        ids = sorted(set(f["measures"]) | set(f["assets"]["defs"])) if kind == "sentence" else sorted(f["assets"]["defs"])
        out.append(dict(base, task_id=f"{block}.{k:02d}", chance=round(chance, 6), weight=round(1 / chance, 6),
                        strata=sorted(strata.get(("block",), ())), kind="other",
                        question=("Which of these ids, not asked above, does the item commit the project to or "
                                  "concern? Answer none, or ids joined by |."),
                        allowed=["none"] + [i for i in ids if i not in listed], answer="ids"))
    return out


def draw_tasks(conn, data, corpus, seed, design="train", names=None, log=print, dry_run=False):
    """Write the tasks for a seed. Refuses a seed already drawn."""
    path = tasks_path(data, seed)
    if os.path.exists(path) and not dry_run:
        raise SystemExit(f"check: {path} exists and may have grades; use another --seed")
    names = names or [n for n in labels.label_sets() if n != Q.ASSETS]
    f = frames(conn, data, corpus, names)
    if not f["measures"]:
        raise SystemExit("check: no measure has scores; run the measure stage first")
    items, targets = items_and_targets(f, corpus, design, data)
    chances = line_chances(stratum_chances(items, targets), f)
    drawn = draw_lines(chances, seed)
    scale = Q.load(next(iter(f["measures"])))[1]
    tasks = build_tasks(f, corpus, drawn, items, design, seed, scale)
    n_s = sum(1 for k, *_ in drawn if k[0] == "sentence")
    log(f"check: {n_s} sentences and {len(drawn) - n_s} packages drawn, {len(tasks)} tasks"
        + ("; --dry-run: nothing written" if dry_run else ""))
    if dry_run:
        return tasks
    files.write_atomic(path, "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in tasks))
    log(f"  -> {path}")
    return tasks


def read_tasks(data, seed):
    with open(tasks_path(data, seed), encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]
