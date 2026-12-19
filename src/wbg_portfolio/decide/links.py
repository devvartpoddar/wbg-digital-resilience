"""Links from a commitment to a procurement package (docs/method/links.md).

  package_assets    every procurement package x its best link.asset_top assets by cosine: how far
                    the package is for the asset, graded 0 to 3
  package_measure   every package x its link.package_measure_top likeliest measures by cosine among
                    those its project has a kept sentence for: does the measure apply to the package
                    alone (the strong link)
  the rest          how a rule reads them: which asset a package has, and the level of each link"""
import csv, hashlib, os, re
from collections import defaultdict

import numpy

from wbg_portfolio.decide import ask, asset_map, kept, scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared.cohort import included_projects
from wbg_portfolio.search import embed, score as search
from wbg_portfolio.shared import control_panel, labels
from wbg_portfolio.shared import join_keys
from wbg_portfolio.shared.spend import Spend
from wbg_portfolio.shared.paths import where


def package_band():
    """(low, yes): the first-pass score (P(2)+P(3)) of a package x asset pair from which a chat yes counts
    (link.asset_band_low) and at which it counts without one (link.asset_yes). What the chat model
    is asked about is wider: package_ask()."""
    low, yes = float(control_panel.require("link.asset_band_low")), float(control_panel.require("link.asset_yes"))
    package_ask(low, yes)
    return low, yes


def package_ask(low=None, yes=None):
    """(ask_low, ask_high): the first-pass score (P(2)+P(3)) of a package x asset pair that gets the chat
    model's second look (link.asset_ask_low up to link.asset_ask_high); checked against the
    decision band."""
    low = float(control_panel.require("link.asset_band_low")) if low is None else low
    yes = float(control_panel.require("link.asset_yes")) if yes is None else yes
    a, b = float(control_panel.require("link.asset_ask_low")), float(control_panel.require("link.asset_ask_high"))
    kept.check_asked("link.asset_", a, low, b, yes)
    return a, b


def package_asset_posteriors(conn):
    """{(package_id, asset_id): P(2)+P(3)} of the first-pass package-to-asset
    question, through the asset's layer when one is fitted."""
    pq = Q.package_asset_questions()
    pa = scores.posterior(conn, "package_asset", Q.ASSETS, {a: Q.sha(q) for a, q in pq.items()}, lambda i: None)
    return {(pid, aid): pa(aid, pid, score)
            for _, aid, pid, score in scores.scores(conn, "package_asset", light=True)}


def package_asset_sets(conn, only=None):
    """{package_id: {asset_id}} the packages have. An asset counts at
    link.asset_yes or more, and from link.asset_band_low
    up to link.asset_yes when the chat model's second look (kind
    package_asset_second) says yes. A missing second look is never a yes.
    `only` limits the packages (indexed once as a set, so a list of 14,000 costs nothing per pair)."""
    only = None if only is None else set(only)
    low, yes = package_band()
    second = {(pid, aid): float(score) >= 1 for _, aid, pid, score in scores.scores(conn, "package_asset_second", light=True)}
    out = defaultdict(set)
    for (pid, aid), p in package_asset_posteriors(conn).items():
        if only is not None and pid not in only:
            continue
        if p >= yes or (low <= p < yes and second.get((pid, aid))):
            out[pid].add(aid)
    return out


def package_asset_types(conn):
    """{(package_id, asset_id): subtype_id} of the assets a package has (kind package_asset_subtype)."""
    return scores.choices(conn, "package_asset_subtype")


def package_measure_scores(conn):
    """{(label_set, package_id): P(yes)} of the package-alone question about a measure."""
    return {(lset, pid): float(score) for lset, _, pid, score in scores.scores(conn, "package_measure", light=True)}


# The levels of a link, most to least telling (docs/method/links.md says what each can be trusted to mean).
LINK_LEVELS = ("strong", "type_and_component", "type", "component", "asset")
STRONG, TYPE_AND_COMPONENT, TYPE, COMPONENT, ASSET = LINK_LEVELS     # the names, so no other place spells them
# A package whose description is about running the project rather than a digital thing (published as a
# flag, never a cut). Whole words only, and no bare "communication": "Unified Communication Tools" is not
# generic.
GENERIC = re.compile(r"\b(?:project management|project implementation unit|PIU|PMU|audit(?:s|ing|or|ors)?|"
                     r"vehicles?|(?:office )?furniture|workshops?|per diem|accounting|accountants?|"
                     r"salar(?:y|ies))\b", re.I)
# A description that names a digital thing, or an audit of security or of data, is never generic, whatever
# else it names ("Project Management Information System", "Accounting software ERP", "Training workshops
# for SCADA operators", "Supply of vehicles for monitoring network"). The acronyms are whole words in
# capitals, so the pronoun "it" is not IT.
NOT_GENERIC = re.compile(r"\b(?:(?:security|data)\s+audits?|information\s+systems?|software|data\s+cent(?:er|re)s?|"
                         r"platforms?|networks?|cyber\w*|digital|databases?|servers?)\b"
                         r"|\b(?-i:IT|ICT|ERP|PMIS|MIS|SCADA)\b", re.I)


def is_generic(description):
    """True when a package description matches the generic pattern (GENERIC) and names no digital thing
    and no audit of security or data (NOT_GENERIC). A flag only, never a cut."""
    d = description or ""
    return bool(GENERIC.search(d)) and not NOT_GENERIC.search(d)


# The plan statuses (as clean_procurement writes them) that mean a package was cancelled: the one list,
# read by the published package_cancelled flag here and by the views' wbg.is_cancelled (package_status).
CANCELLED = ("Canceled", "Terminated")


def is_cancelled(status):
    return (status or "").strip() in CANCELLED


def link_level(strong, same_type, relation):
    if strong:
        return STRONG
    if same_type:
        return TYPE_AND_COMPONENT if relation == "same" else TYPE
    return COMPONENT if relation == "same" else ASSET


def link_strength_rows(conn, corpus, names, ua, packages, asset_types_=None):
    """The commitment_package_links rows. A kept sentence and a package of the same project are
    linked when the package, asked alone, is about the sentence's measure at link.strong_yes or more
    (strength strong), or when they share a top-level asset (the sentence's, whichever look found it,
    and the package's; strength asset). A pair that is both is one row, strong. Each link
    also has a level (LINK_LEVELS): strong; else by whether the sentence and the package share an
    asset type (`asset_types_` is asset_types(); the package's from package_asset_types(); unspecified never
    counts) and a top-level component (both known and equal). The levels only order the links: none
    is added or removed by them. The package's cancelled and generic flags ride along."""
    strong_yes = float(control_panel.require("link.strong_yes"))
    has = package_asset_sets(conn)
    asked = package_measure_scores(conn)
    stype_of = asset_map.asset_types(conn) if asset_types_ is None else asset_types_
    ptype_of = package_asset_types(conn)
    by_project = defaultdict(list)
    for p in packages:
        by_project[p["project_id"]].append(p)
    typed = lambda pairs: {(a, t) for a, t in pairs if t and t != Q.UNSPECIFIED}
    out = []
    for name in names:
        for u in kept.committed_digital_units(conn, corpus, [name]):
            mine = linked_assets(ua.get(u, ({}, [], "none")))
            stypes = typed((a, stype_of.get((u, a), "")) for a in mine)
            scomp = join_keys.top_component(corpus.row(u).get("component_number", ""))
            for pid in corpus.projects(u):
                for p in by_project.get(pid, []):
                    pkg = p["package_id"]
                    shared = mine & has.get(pkg, set())
                    sp = asked.get((name, pkg))
                    strong = sp is not None and sp >= strong_yes
                    if not strong and not shared:
                        continue
                    same_type = bool({x for x in stypes if x[0] in shared}
                                     & typed((a, ptype_of.get((pkg, a), "")) for a in shared))
                    pcomp = join_keys.top_component(p.get("component_number", ""))
                    rel = join_keys.component_relation(scomp, pcomp)
                    level = link_level(strong, same_type, rel)
                    out.append({"project_id": pid, "label_set": name, "unit_id": u,
                                "package_id": pkg, "strength": "strong" if strong else "asset",
                                "shared_asset_ids": "|".join(sorted(shared)),
                                "strong_p": "" if sp is None else f"{sp:.4f}",
                                "package_category": p.get("category", ""),
                                "level": level, "level_rank": LINK_LEVELS.index(level) + 1,
                                "same_type": str(same_type).lower(), "component_relation": rel,
                                "sentence_component": scomp, "package_component": pcomp,
                                "package_cancelled": str(is_cancelled(p.get("status"))).lower(),
                                "package_generic": str(is_generic(p.get("text"))).lower()})
    return sorted(out, key=lambda r: (r["label_set"], r["unit_id"], r["level_rank"], r["package_id"]))


def linked_assets(ua):
    """The assets a unit's commitment carries: the assets the sentence has (unit_assets), whichever
    level found them."""
    own, win, level = ua
    return {a for a, _ in win} if level != "none" else set()


# ---------------------------------------------------------------- packages

def load_packages(data, projects=None):
    """The cleaned packages with a description worth asking about. A missing file is an error: read as
    no packages, the link stage and publish would write empty tables."""
    path = where(data, "procurement", "packages.csv")
    if not os.path.exists(path):
        raise SystemExit(f"link: {path} is missing; run the prepare stage (a file with no rows is no packages)")
    out, included = [], included_projects()
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["project_id"] not in included or projects and r["project_id"] not in projects or (r.get("is_placeholder") or "").lower() == "true":
                continue
            text = " ".join((r.get("description_clean") or "").split())
            if text:
                out.append({"package_id": r["package_id"], "project_id": r["project_id"], "text": text,
                            "sha": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                            "category": (r.get("category") or "").strip(),
                            "status": (r.get("status") or "").strip(),
                            "component_number": (r.get("component_number") or "").strip(),
                            "component": " ".join(f"{r.get('component_number') or ''} {r.get('component') or ''}".split())})
    return out


def package_vectors(conn, data, packages, api_key, log, dry_run=False):
    """(P, dim) unit vectors of the package texts, embedded once and cached. A description not embedded
    yet is paid for like the sentences' vectors: checked against --max-spend and counted in the ledger
    (stage link:embed). With no key that is an error on a real run (the text would be scored against
    nothing) and a reported gap on a dry run, where the text keeps a zero vector: an estimate must not
    call the model, and must not stop the run for the lack of a vector either."""
    model, dim = embed.DEFAULT_MODEL, embed.DEFAULT_DIM
    root = embed.cache_root(data, model, dim)
    unique = {p["sha"]: p["text"] for p in packages}
    todo = [s for s in unique if not embed.is_cached(root, s, dim)]
    if todo:
        if not api_key:
            if not dry_run:
                raise SystemExit(f"link: {len(todo)} package description(s) are not embedded yet and no key is set")
            log(f"link: {len(todo)} package description(s) are not embedded yet; a dry run does not embed them")
        else:
            with Spend(conn, "link:embed", "", model) as sp:
                sp.check(embed.estimate_usd(sum(len(unique[s]) for s in todo)),
                         "estimate from the descriptions' length")
                _, failures = embed.fetch_missing(todo, unique, root, dim, model=model, api_key=api_key,
                                                  base_url=embed.DEFAULT_BASE, log=log, spend=sp)
            if failures:
                raise SystemExit(f"link: {len(failures)} package description(s) failed to embed")
    out = numpy.zeros((len(packages), dim), dtype="float32")
    for i, p in enumerate(packages):
        blob = embed.read_cached(root, p["sha"], dim)
        if blob is None:                                    # dry run: a text not embedded yet
            continue
        out[i] = numpy.frombuffer(blob, dtype="<f4")
    return out


def package_assets(conn, data, corpus, *, model=Q.MODEL, api_key="", dry_run=False, workers=ask.WORKERS,
                   log=print, projects=None):
    """Package to asset, first pass: every package x its best link.asset_top
    assets by cosine, asked of the decision model. Writes kind 'package_asset'
    (label_set assets, label the asset, item the package); with projects, only
    those projects' packages are replaced. Returns the packages (an empty list when none is in
    scope: a valid run, nothing to ask), or None on a dry run or a failed request. Which assets a package has is decided once, at read time, by
    package_asset_sets (the layer's score, then the chat model's second look)."""
    packages = load_packages(data, projects)
    if not packages:
        log("link: no package in scope")
        return packages
    vecs = package_vectors(conn, data, packages, api_key, log, dry_run=dry_run)
    aq = Q.package_asset_questions()
    queries = search.load_queries(Q.ASSETS, labels.folder(Q.ASSETS))
    qv = search.query_vectors(queries, data, embed.DEFAULT_MODEL, embed.DEFAULT_DIM, embed.DEFAULT_BASE,
                              api_key, log=log)
    sims = vecs @ qv.T
    ids = sorted(aq)
    best = numpy.full((len(packages), len(ids)), -1.0, dtype="float32")
    for j, q in enumerate(queries):
        if q["label_id"] in ids:
            k = ids.index(q["label_id"])
            best[:, k] = numpy.maximum(best[:, k], sims[:, j])
    top = int(control_panel.require("link.asset_top"))
    cands = {}
    for i, p in enumerate(packages):
        order = numpy.argsort(-best[i], kind="stable")[:top]
        cands[p["package_id"]] = [(ids[k], float(best[i, k]), r + 1) for r, k in enumerate(order)]
    items = [(p["package_id"], Q.package_state(p), {a: aq[a] for a, _, _ in cands[p["package_id"]]})
             for p in packages]
    log(f"link: {len(packages):,} packages x {top} assets")
    got = scores.answers(conn, model, items, "link:assets", Q.ASSETS, api_key, dry_run, workers, log, data)
    if got is None:
        return None
    by_pkg = {p["package_id"]: p for p in packages}
    rows = []
    for pid, g in got.items():
        for a, cos, rank in cands[pid]:
            rows.append(scores.row("package_asset", Q.ASSETS, a, pid, Q.package_state(by_pkg[pid]), aq[a], g[a],
                             route="cosine", cosine=cos, rank=rank, score=Q.score(g[a])))
    scores.write_scoped(conn, "package_asset", Q.ASSETS, rows, by_pkg if projects else None)
    return packages


# ---------------------------------------------------------------- strong links

def measure_cosines(conn, data, packages, names, api_key, log, dry_run=False):
    """{measure: (P,) array}: each package's best cosine over the measure's phrases and definition
    (the measure's search queries), from the cached vectors."""
    vecs = package_vectors(conn, data, packages, api_key, log, dry_run=dry_run)
    out = {}
    for name in names:
        queries = search.load_queries(name, labels.folder(name))
        qv = search.query_vectors(queries, data, embed.DEFAULT_MODEL, embed.DEFAULT_DIM, embed.DEFAULT_BASE,
                                  api_key, log=log)
        out[name] = (vecs @ qv.T).max(axis=1)
    return out


def package_measure(conn, data, corpus, names, *, model=Q.MODEL, api_key="", dry_run=False,
                    workers=ask.WORKERS, log=print, projects=None):
    """The strong link: every package in scope (placeholders left out), whether or not it has an
    asset, asked on its own about the measures its project has a kept sentence for, but only its
    link.package_measure_top likeliest of them by cosine (the package's description against the measure's
    phrases and definition), and every one the store already answers (nothing paid for is dropped).
    Writes kind 'package_measure' (label_set the measure, item the package)."""
    if scores.cannot_estimate(conn, dry_run, log, "package_measure", ("package_asset", "link"), digital=True):
        return None
    packages = load_packages(data, projects)
    if not packages:
        log("package_measure: no package in scope")
        return 0
    by_pkg = {p["package_id"]: p for p in packages}
    wanted = defaultdict(set)                              # project -> measures with a kept sentence
    for name in names:
        for u in kept.committed_digital_units(conn, corpus, [name]):
            for pid in corpus.projects(u):
                wanted[pid].add(name)
    labs = {name: Q.measure_label(name) for name in names}
    qs = {name: {labs[name]["id"]: Q.package_measure_question(labs[name])} for name in names}
    cands = [(i, p, name) for i, p in enumerate(packages) for name in sorted(wanted.get(p["project_id"], ()))]
    have = ask.stored(conn, model, [(Q.sha(Q.package_state(p)), Q.sha(qs[n][labs[n]["id"]])) for _, p, n in cands])
    cos = (measure_cosines(conn, data, packages, sorted({n for _, _, n in cands}), api_key, log,
                           dry_run=dry_run) if cands else {})
    top = int(control_panel.require("link.package_measure_top"))
    chosen = defaultdict(list)                             # measure -> packages to ask
    for i, p in enumerate(packages):
        mine = sorted(wanted.get(p["project_id"], ()), key=lambda n: (-float(cos[n][i]), n))
        for rank, name in enumerate(mine):
            if rank < top or (Q.sha(Q.package_state(p)), Q.sha(qs[name][labs[name]["id"]])) in have:
                chosen[name].append(p)
    log(f"package_measure: {sum(len(v) for v in chosen.values()):,} package x measure pair(s) of "
        f"{len(cands):,} (each package's {top} likeliest measures of its project by cosine, and what is stored)")
    asked = {}
    for name in names:
        lab, q = labs[name], qs[name]
        items = [(p["package_id"], Q.package_state(p), q) for p in chosen.get(name, [])]
        got = scores.answers(conn, model, items, f"package_measure:{name}", name, api_key, dry_run, workers, log, data)
        if got is None:
            if dry_run:
                continue
            return None
        asked[name] = (lab, q, got)
    if dry_run:
        return None
    n, at = 0, {p["package_id"]: i for i, p in enumerate(packages)}
    for name, (lab, q, got) in asked.items():
        rows = [scores.row("package_measure", name, lab["id"], pid, Q.package_state(by_pkg[pid]), q[lab["id"]],
                     g[lab["id"]], cosine=float(cos[name][at[pid]]))
                for pid, g in got.items()]
        scores.write_scoped(conn, "package_measure", name, rows, by_pkg)
        n += len(rows)
    log(f"  {n:,} package-measure scores written")
    return n
