"""The commitment rule: the kept sentences of a project and measure grouped by what they commit to,
with no model call, and how firm each is (docs/method/decisions.md)."""
import hashlib, re
from collections import defaultdict

from wbg_portfolio.decide import links, scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared import labels


# The wording's firmness, a column to filter on, never a cut: 'activity' (the
# project finances, builds, requires...), 'outcome' (what should follow), 'none'.
ACTIVITY = re.compile(
    r"\b(?:will|shall|to) (?:also |further |specifically |be )?(?:be )?"
    r"(?:financ|fund|support|install|deploy|build|construct|establish|develop|procur|"
    r"integrat|link|connect|upgrad|rehabilitat|conduct|carr(?:y|ied) out|undertak|prepar|"
    r"design|implement|introduc|provid|acquir|equip|strengthen(?:ed|ing)? (?:the|its)|"
    r"set up|put in place|creat|adopt|requir|includ|incorporat|expand|digiti[sz]|"
    r"mainstream|assess|map|bur(?:y|ied)|elevat|reinforc|harden|relocat|backup|back up)\w*"
    r"|\b(?:is|are) (?:being |to be )?(?:financed|supported|required|included|integrated|"
    r"deployed|installed|built|procured|conducted|undertaken|planned|designed)\b"
    r"|\b(?:activities|investments) (?:will )?includ\w*|\bthe following\b|\bincludes?\b"
    r"|\bsupported by the (?:project|component)|\bunder (?:this |the )?(?:sub-?)?component\b"
    r"|\bthe (?:project|component|program(?:me)?) (?:will )?(?:finances?|supports?)\b"
    r"|^\(?[a-z0-9ivx]{1,4}[).]\s", re.I)
OUTCOME = re.compile(
    r"\bwill (?:also |further |thus |therefore |thereby |in turn |greatly )?"
    r"(?:enable|allow|help|contribut|improv|enhanc|increas|reduc|mitigat|facilitat|"
    r"make it|lead|result|benefit|boost|promot|foster|minimi[sz]|lower|empower)\w*"
    r"|\bby enabling\b|\b(?:is|are) expected to\b", re.I)


def firmness(text):
    return "activity" if ACTIVITY.search(text) else "outcome" if OUTCOME.search(text) else "none"


# ---------------------------------------------------------------- commitments
#
# The commitment rule (docs/method/decisions.md, "Commitments"), no model call: the kept sentence x
# measure pairs of a project grouped by what they commit to.

PARAGRAPH_LABEL = "Sentences of one paragraph"


def commitment_keys(instrument, assets, types, paragraph_id):
    """[(key, asset_id, subtype_id, type_id, paragraph_id)] of one kept sentence of a project and measure.
    An investment sentence (or one whose instrument is not known yet, keyed as investment) belongs to one commitment per
    asset it has with a stated type (assets: [(asset_id, subtype_id)]; unspecified or no type yet is
    not stated); with no asset at all, to one per measure type it has (types); a policy sentence to one
    per measure type. A sentence left with none of these (no asset and no type, only unspecified asset
    types, a policy sentence with no type) is grouped by its paragraph."""
    if instrument != "policy":
        typed = [(a, t) for a, t in assets if t and t != Q.UNSPECIFIED]
        if typed:
            return [("asset_type", a, t, "", "") for a, t in typed]
        if assets:
            return [("paragraph", "", "", "", paragraph_id)]
    if types:
        return [("type", "", "", t, "") for t in types]
    return [("paragraph", "", "", "", paragraph_id)]


def commitment_assets(ua, type_of):
    """{unit_id: [(asset_id, subtype_id)]}: each sentence's assets (unit_assets()) with their types
    (asset_types(); '' where none was asked yet)."""
    return {u: [(a, type_of.get((u, a), "")) for a in sorted(links.linked_assets(x))] for u, x in ua.items()}


def commitment_names():
    """(asset names, {(asset, subtype): name}, {(measure, type): name}) from the label files, for a
    commitment's label. A proposed (OTH) type is named by its readable name, marked "(proposed)"."""
    assets, subtypes = Q.asset_catalogue()
    types = {}
    for name in scores.measure_sets():
        shown = labels.type_resolution(name)[1]
        types.update({(name, t): v["type_name"] for (_, t), v in shown.items()})
        for t in Q.oth_types(name):
            n = t["type_name"][len(Q.OTH):].strip() if t["type_name"].startswith(Q.OTH) else t["type_name"]
            types.setdefault((name, t["type_id"]), f"{n} (proposed)")
    return ({a["id"]: a["name"] for a in assets},
            {(a, s["id"]): s["name"] for a, v in subtypes.items() for s in v}, types)


def commitment_rows(findings, assets_of, link_rows, names_of):
    """(commitments rows, commitment_members rows) from the measure_findings rows (kept ones only:
    committed 'true'), each sentence's assets with their types (commitment_assets()) and the
    commitment_package_links rows. `names_of` is commitment_names(). One commitment per project,
    measure, instrument and key (commitment_keys); it carries its type tags (every type of its
    sentences), its counts of sentences, paragraphs and documents, the component numbers seen, and its
    links: the packages linked to any of its sentences, each at its best level."""
    assets_n, subtypes_n, types_n = names_of
    best = defaultdict(dict)                                   # (project, measure, unit) -> {package: rank}
    for r in link_rows:
        d = best[(r["project_id"], r["label_set"], r["unit_id"])]
        d[r["package_id"]] = min(d.get(r["package_id"], 9), r["level_rank"])
    groups, members = {}, []
    for f in findings:
        if f["committed"] != "true":
            continue
        uid, name = f["unit_id"], f["label_set"]
        assets = assets_of.get(uid, [])
        types = [t for t in f["types_yes"].split("|") if t]
        # a sentence with no policy answer yet is grouped as investment, so its commitment (and id) stays
        # the same when an investment answer arrives
        instrument = f["instrument"] or "investment"
        for pid in [p for p in f["project_ids"].split("|") if p]:
            for key, a, st, t, para in commitment_keys(instrument, assets, types, f["paragraph_id"]):
                cid = hashlib.md5("|".join((pid, name, instrument, key, a, st, t, para)).encode()).hexdigest()
                g = groups.setdefault(cid, {
                    "commitment_id": cid, "project_id": pid, "label_set": name, "instrument": instrument,
                    "commitment_key": key, "asset_id": a, "subtype_id": st, "type_id": t, "paragraph_id": para,
                    "commitment_label": (f"{assets_n.get(a, a)}: {subtypes_n.get((a, st), st)}" if key == "asset_type"
                              else types_n.get((name, t), t) if key == "type" else PARAGRAPH_LABEL),
                    "_units": set(), "_paragraphs": set(), "_documents": set(), "_components": set(),
                    "_types": set(), "_packages": {}})
                g["_units"].add(uid)
                g["_paragraphs"].add(f["paragraph_id"])
                g["_documents"].add(f["doc_id"])
                if f["component_number"]:
                    g["_components"].add(f["component_number"])
                g["_types"].update(types)
                for pkg, rank in best.get((pid, name, uid), {}).items():
                    g["_packages"][pkg] = min(g["_packages"].get(pkg, 9), rank)
                members.append({"commitment_id": cid, "project_id": pid, "label_set": name, "unit_id": uid,
                                "paragraph_id": f["paragraph_id"], "doc_id": f["doc_id"]})
    rows = []
    for g in groups.values():
        ranks = list(g["_packages"].values())
        rows.append({**{k: v for k, v in g.items() if not k.startswith("_")},
                     "type_ids": "|".join(sorted(g["_types"])), "sentences": len(g["_units"]),
                     "paragraphs": len(g["_paragraphs"]), "documents": len(g["_documents"]),
                     "components": "|".join(sorted(g["_components"])),
                     "linked_packages": len(ranks), "strong_packages": sum(1 for x in ranks if x == 1),
                     "best_link_level": links.LINK_LEVELS[min(ranks) - 1] if ranks else "",
                     "best_link_rank": min(ranks) if ranks else ""})
    rows.sort(key=lambda r: (r["project_id"], r["label_set"], r["commitment_key"], r["commitment_id"]))
    members.sort(key=lambda r: (r["commitment_id"], r["unit_id"]))
    return rows, members
