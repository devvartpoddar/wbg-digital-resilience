"""The asset map: which digital asset a sentence is about, read from the asset scores, the second
look and the types (docs/method/asset-map.md). Nothing here asks a model."""
from collections import defaultdict

from wbg_portfolio.decide import scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared import control_panel, labels


def asset_map(conn, corpus, only=None):
    """{unit_id: {asset_id: posterior}} from the asset map's scores; with `only` (a set of unit
    ids), of those units alone."""
    qs, _ = Q.graded_questions(Q.ASSETS)
    qshas = {lid: Q.sha(q) for lid, q in qs.items()}
    p = scores.posterior(conn, "asset", Q.ASSETS, qshas, corpus.vector)
    out = defaultdict(dict)
    for lset, lid, uid, score in scores.scores(conn, "asset", light=True):
        if uid in corpus.row_of and (only is None or uid in only):
            out[uid][lid] = p(lid, uid, score)
    return out


def sentence_assets(own, earlier, s=None, second=None):
    """([(asset, probability)] best first, level) for a sentence: its own
    assets at asset.floor (level unit); else the assets the chat model's
    second look named (`second`, a list of asset ids; level second_look,
    probability None: the second look gives no probability); else, with
    asset.decay on, the assets whose decayed sum over the earlier sentences
    of the paragraph reaches asset.paragraph_floor (level paragraph); else
    ([], none). Every asset at the floor with asset.multiple, the best only
    without."""
    s = s or asset_settings()
    rank = lambda d: sorted(d.items(), key=lambda x: (-x[1], x[0]))
    win = [(a, p) for a, p in rank(own) if p >= s["floor"]]
    if win:
        return (win if s["multiple"] else win[:1]), "unit"
    if second:
        return [(a, None) for a in (second if s["multiple"] else second[:1])], "second_look"
    if not s["decay"]:
        return [], "none"
    total = dict(own)
    for k, prev in enumerate(earlier, 1):
        for a, p in prev.items():
            total[a] = total.get(a, 0.0) + (s["decay"] ** k) * p
    win = [(a, min(p, 1.0)) for a, p in rank(total) if p >= s["paragraph_floor"]]
    if win:
        return (win if s["multiple"] else win[:1]), "paragraph"
    return [], "none"


def asset_settings():
    return {"floor": float(control_panel.require("asset.floor")), "decay": float(control_panel.require("asset.decay")),
            "paragraph_floor": float(control_panel.require("asset.paragraph_floor")),
            "multiple": control_panel.flag("asset.multiple")}


def asset_ask_high():
    """The best first-pass asset score under which a committed, digital sentence also gets the
    chat model's asset opinion (asset.ask_high); never below asset.floor, which decides."""
    high, fl = float(control_panel.require("asset.ask_high")), float(control_panel.require("asset.floor"))
    if high < fl:
        raise SystemExit(f"panel: asset.ask_high ({high}) is below asset.floor ({fl}); raise asset.ask_high "
                         f"to {fl} or more, else sentences the first pass gave no asset would not be asked")
    return high


def asset_second_looks(conn):
    """{unit_id: [asset_id]} the chat model's second look named (kind
    asset_second), only assets the asset file still has; a sentence it named
    none for is absent. (An answer stored before 2026-11-21 named "asset/type";
    only the asset is read.)"""
    known = {a["id"] for a in labels.load_set(Q.ASSETS) if a["active"] == "true"}
    out = {}
    for _, _, uid, _, answer, *_ in scores.scores(conn, "asset_second"):
        ids = [x.partition("/")[0] for x in (answer or {}).get("labels") or []]
        ids = [a for a in dict.fromkeys(ids) if a in known]
        if ids:
            out[uid] = ids
    return out


def asset_types(conn):
    """{(unit_id, asset_id): subtype_id} of the assets that count (kind
    asset_subtype), whichever look found them; absent where the question was not asked or answered."""
    return scores.choices(conn, "asset_subtype")


def unit_assets(corpus, amap, second=None):
    """{unit_id: (own {asset: p}, winners [(asset, p)], level)} for every
    indexed sentence, in reading order. `second` is asset_second_looks()."""
    second = second or {}
    s = asset_settings()
    before, out = {}, {}
    for r in corpus.index:
        uid, pid = r["unit_id"], r["paragraph_id"]
        earlier = before.setdefault(pid, [])
        own = amap.get(uid, {})
        win, level = sentence_assets(own, [amap.get(u, {}) for u in reversed(earlier)], s, second.get(uid, []))
        earlier.append(uid)
        out[uid] = (own, win, level)
    return out
