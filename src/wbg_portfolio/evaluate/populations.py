"""The populations the evaluation sample is drawn from, read from the published tables and the stored scores
(docs/method/evaluation.md): measure pairs (as columns), kept sentences' assets, links, and package x measure
pairs, each unit with its region and project. Only what the graders must be shown is added later, by sample.py.
"""
import os
from array import array
from collections import defaultdict

from wbg_portfolio.decide import links
from wbg_portfolio.decide import scores
from wbg_portfolio.decide.kept import is_kept
from wbg_portfolio.decide.links import STRONG
from wbg_portfolio.evaluate.hashing import uniform
from wbg_portfolio.evaluate.regions import asset_band, link_region, measure_region, score_region
from wbg_portfolio.shared import db, files, labels
from wbg_portfolio.shared.cohort import included_projects
from wbg_portfolio.shared.paths import where


def _f(x):
    return None if x is None else float(x)



def _cluster(project_ids):
    """(the bootstrap cluster, the sorted project ids): the cluster of a unit is its lowest project id, "" for none."""
    ids = sorted(p for p in (project_ids or []) if p)
    return (ids[0] if ids else ""), ids



def commitments_of(conn):
    """{(label_set, unit_id): [(commitment_id, commitment_key)]} of the published commitments, {} before any."""
    s = db.SCHEMA
    if not (db.exists(conn, f"{s}.commitment_members") and db.exists(conn, f"{s}.commitments")):
        return {}
    out = defaultdict(list)
    for lset, uid, cid, key in db.rows(conn, f"SELECT m.label_set, m.unit_id, m.commitment_id, c.commitment_key "
                                             f"FROM {s}.commitment_members m JOIN {s}.commitments c USING "
                                             f"(commitment_id) ORDER BY 1, 2, 3"):
        out[(lset, uid)].append((cid, key))
    return out



class Population:
    """The measure pairs as columns, not one dict a pair: at three million pairs a dict each is over
    the memory a job may use. Strings that repeat (measure, label, region, project) are held once;
    region, group and project are integer codes. row(i) builds the same dict measure_units builds,
    for a drawn pair only."""

    def __init__(self):
        self.lsets, self.lids, self.uids, self.pids = [], [], [], []
        self.first, self.ctx, self.grade, self.dig = (array("d"), array("d"), array("d"), array("d"))
        self.committed, self.digital = array("b"), array("b")
        self.region, self.group, self.project = array("l"), array("l"), array("l")
        self.codes = {"region": {}, "group": {}, "project": {}}
        self._names, self._tuples = {}, {}
        self.pi = None
        self.type_scores = {}

    def _name(self, s):
        return self._names.setdefault(s, s)

    def _code(self, kind, value):
        c = self.codes[kind]
        return c.setdefault(value, len(c))

    def add(self, lset, lid, uid, pids, first, ctx, grade, dig, committed, digital):
        project, ids = _cluster(pids)
        ids = tuple(ids)
        first = _f(first) or 0.0
        ctx, grade, dig = _f(ctx), _f(grade), _f(dig)
        self.lsets.append(self._name(lset))
        self.lids.append(self._name(lid))
        self.uids.append(uid)
        self.pids.append(self._tuples.setdefault(ids, ids))
        nan = float("nan")
        self.first.append(first)
        self.ctx.append(nan if ctx is None else ctx)
        self.grade.append(nan if grade is None else grade)
        self.dig.append(nan if dig is None else dig)
        self.committed.append(bool(committed))
        self.digital.append(bool(digital))
        self.region.append(self._code("region", measure_region(first, ctx, grade, dig)))
        self.group.append(self._code("group", self._name(lset)))
        self.project.append(self._code("project", self._name(project)))

    def __len__(self):
        return len(self.uids)

    def keep(self, mask):
        """Only the pairs where mask holds (the codes are kept as they are)."""
        idx = [i for i, m in enumerate(mask) if m]
        for name in ("lsets", "lids", "uids", "pids"):
            col = getattr(self, name)
            setattr(self, name, [col[i] for i in idx])
        for name in ("first", "ctx", "grade", "dig", "committed", "digital", "region", "group", "project"):
            col = getattr(self, name)
            setattr(self, name, array(col.typecode, (col[i] for i in idx)))

    def key(self, i):
        return f"{self.lsets[i]}|{self.uids[i]}"

    def kept(self, i):
        return is_kept(self.committed[i], self.digital[i])

    def regions(self):
        names = {c: r for r, c in self.codes["region"].items()}
        return [names[c] for c in range(len(names))]

    def row(self, i):
        """The dict measure_units builds for pair i, with its chance."""
        f = lambda col: None if col[i] != col[i] else col[i]          # nan is None
        lset, uid = self.lsets[i], self.uids[i]
        return {"key": self.key(i), "label_set": lset, "label_id": self.lids[i], "unit_id": uid,
                "project": self.pids[i][0] if self.pids[i] else "", "project_ids": list(self.pids[i]),
                "group": lset, "score_first": self.first[i], "score_context": f(self.ctx),
                "second_grade": f(self.grade), "digital_p": f(self.dig),
                "is_committed": bool(self.committed[i]), "is_digital": bool(self.digital[i]),
                "kept": self.kept(i), "type_scores": self.type_scores.get((lset, uid), {}),
                "region": self.regions()[self.region[i]], "pi": float(self.pi[i])}



def measure_population(conn):
    """(Population of every published sentence x measure, [(label_set, unit_id, project_ids)] of the kept
    ones), read through a server-side cursor so the table is never all in memory at once."""
    pop, kept = Population(), []
    with conn.cursor(name="sample_measure_findings") as cur:
        cur.itersize = 20000
        cur.execute(f"SELECT label_set, label_id, unit_id, project_ids, score_first, score_context, "
                    f"second_grade, digital_p, is_committed, is_digital FROM {db.SCHEMA}.measure_findings "
                    f"ORDER BY label_set, label_id, unit_id")
        for lset, lid, uid, pids, first, ctx, grade, dig, committed, digital in cur:
            pop.add(lset, lid, uid, pids, first, ctx, grade, dig, committed, digital)
            if is_kept(committed, digital):
                kept.append((pop.lsets[-1], uid, list(pids or [])))
    return pop, kept



def asset_units(kept_pairs, ua, own_scores):
    """Every kept sentence (kept_pairs: [(label_set, unit_id, project_ids)] of the pairs that are committed and
    digital) with its published asset level, assets and types, its first-pass asset probabilities
    (`own_scores`, asset_map.asset_map) and the second look's assets."""
    kept = {}
    for _lset, uid, pids in kept_pairs:
        kept.setdefault(uid, pids)
    rows = defaultdict(list)
    for r in ua:
        rows[r[0]].append(r)
    out = []
    for uid, pids in sorted(kept.items()):
        rs = sorted(rows.get(uid, []), key=lambda r: r[1] or 0)
        level = rs[0][4] if rs else "none"
        assets = [(r[2], r[3] or "") for r in rs if r[2]]
        best = _f(rs[0][5]) if rs else None
        second = [a for a in ((rs[0][6] or "") if rs else "").split("|") if a]
        unspecified = any(st == "unspecified" for _, st in assets)
        project, ids = _cluster(pids)
        out.append({"key": uid, "unit_id": uid, "project": project, "project_ids": ids, "level": level,
                    "assets": assets, "own_best_probability": best, "own_scores": own_scores.get(uid, {}),
                    "second_look_assets": second, "unspecified": unspecified,
                    "region": f"{level}|{asset_band(best)}" + ("|unspecified" if unspecified else "")})
    return out



def link_units(links, packages, commitments=None):
    """Every kept sentence x package linked, at the best level of its links (one per measure), read as
    published: level, same asset type, component relation, the package's cancelled flag, and the
    commitments the sentence belongs to under the link's measure."""
    commitments = commitments or {}
    pairs = defaultdict(list)
    for pid_, lset, uid, pkg, strength, shared, sp, level, rank, same, rel, sc, pc, cancelled in links:
        pairs[(uid, pkg)].append({"label_set": lset, "strength": strength, "shared": list(shared or []),
                                  "strong_p": _f(sp), "project": pid_, "level": level, "rank": rank or 9,
                                  "same_type": bool(same), "relation": rel, "sc": sc or "", "pc": pc or "",
                                  "cancelled": bool(cancelled)})
    out = []
    for (uid, pkg), rs in sorted(pairs.items()):
        p = packages.get(pkg, {})
        best = min(rs, key=lambda r: (r["rank"], -(r["strong_p"] or 0), r["label_set"]))
        out.append({"key": f"{uid}|{pkg}", "unit_id": uid, "package_id": pkg, "label_set": best["label_set"],
                    "label_sets": sorted({r["label_set"] for r in rs}), "project": best["project"],
                    "project_ids": [best["project"]], "strong": best["level"] == STRONG,
                    "strong_p": max((r["strong_p"] for r in rs if r["strong_p"] is not None), default=None),
                    "shared_asset_ids": sorted({a for r in rs for a in r["shared"]}), "level": best["level"],
                    "same_type": best["same_type"], "sentence_component": best["sc"],
                    "package_component": best["pc"], "component_relation": best["relation"],
                    "commitment_ids": [c for c, _ in commitments.get((best["label_set"], uid), [])],
                    "commitment_keys": sorted({k for _, k in commitments.get((best["label_set"], uid), [])}),
                    "status": p.get("status", ""), "cancelled": best["cancelled"],
                    "region": link_region(best["level"], best["relation"])})
    return out



def package_measure_units(conn, kept_pairs, packages, seed):
    """Every scored package x measure by its score, and the packages never asked the question (no
    package_measure score for any measure), each paired with the kept measures of its project that its
    description matches a word pattern of, else with one of them chosen by the seed."""
    has = links.package_asset_sets(conn)
    scored = defaultdict(dict)
    for lset, _, pkg, score, *_ in scores.scores(conn, "package_measure"):
        scored[pkg][lset] = float(score)
    out = []
    for pkg, by in scored.items():
        project = packages.get(pkg, {}).get("project_id", "")
        for lset, sc in by.items():
            out.append({"key": f"{lset}|{pkg}", "label_set": lset, "package_id": pkg, "project": project,
                        "project_ids": [project], "score": sc, "has_asset": bool(has.get(pkg)),
                        "region": score_region(sc)})
    kept = defaultdict(set)
    for lset, _uid, pids in kept_pairs:
        for p in pids or []:
            kept[p].add(lset)
    pats = {n: labels.load_patterns(n) for n in sorted({m for v in kept.values() for m in v})}
    for pkg, p in sorted(packages.items()):
        if pkg in scored or not kept.get(p["project_id"]):
            continue
        measures = sorted(kept[p["project_id"]])
        hit = [m for m in measures if any(x["regex"].search(p["description"]) for x in pats.get(m, []))]
        chosen = hit or [measures[int(uniform(seed, f"measure\t{pkg}") * len(measures))]]
        for lset in chosen:
            out.append({"key": f"{lset}|{pkg}", "label_set": lset, "package_id": pkg, "project": p["project_id"],
                        "project_ids": [p["project_id"]], "score": None, "has_asset": bool(has.get(pkg)),
                        "region": "never asked|" + ("pattern match" if hit else "no match")})
    return out



def load_packages(data):
    """{package_id: the plan row's fields the graders read} of the non-placeholder packages
    of included projects with a description."""
    included = included_projects()
    path = where(data, "procurement", "packages.csv")
    if not os.path.exists(path):
        raise SystemExit(f"check sample: {path} is missing; the package items cannot be drawn without it")
    out = {}
    for r in files.read_csv(path):
        # a blank description_clean falls back to the raw description (docs/method/evaluation.md, assumptions)
        text = " ".join((r.get("description_clean") or r.get("description") or "").split())
        if r["project_id"] not in included or (r.get("is_placeholder") or "").lower() == "true" or not text:
            continue
        out[r["package_id"]] = {
            "project_id": r["project_id"], "description": text, "category": (r.get("category") or "").strip(),
            "method": (r.get("method") or "").strip(), "amount": (r.get("estimated_amount") or "").strip(),
            "status": (r.get("status") or "").strip(), "component_number": (r.get("component_number") or "").strip(),
            "component": " ".join(f"{r.get('component_number') or ''} {r.get('component') or ''}".split())}
    return out
