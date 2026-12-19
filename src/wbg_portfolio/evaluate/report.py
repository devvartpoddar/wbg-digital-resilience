"""The tuning report and the holdout figures it carries (docs/method/evaluation.md, "Tuning and the report"): one
section a kind of item, each a list of Markdown lines, filling the holdout dict that becomes holdout_s<seed>.json.
"""
from collections import Counter

import numpy

from wbg_portfolio.evaluate.estimates import (Frame, asset_figures, measure_figures, measure_frame, measure_kept,
                                              strong_figures, types_figures)
from wbg_portfolio.evaluate.quality_rows import quality_rows
from wbg_portfolio.evaluate import regions
from wbg_portfolio.evaluate.sweep import grid, frontier, operating_points, threshold_sweep


def describe(r):
    return (f"low {r['low']:g}, mean(first, context) {r['context']:g}, grade {r['second_grade']:g}, "
            f"digital {r['digital']:g}")


def _p(x, rng=None):
    if x is None or (isinstance(x, float) and numpy.isnan(x)):
        return "-"
    s = f"{x:.2f}"
    if rng and not any(numpy.isnan(v) for v in rng):
        s += f" ({rng[0]:.2f}-{rng[1]:.2f})"
    return s


def measure_section(split, cur, extra, holdout, seed, log):
    """The band and digital rules: the frontier on the tuning set, the named rules on the holdout set."""
    lines = []
    tr, ho = split("measure", "tuning"), split("measure", "holdout")
    lines += ["## Measures: the band rule and the digital rule", "",
              f"Graded pairs: {len(tr)} tuning, {len(ho)} holdout.", ""]
    named = []
    if tr:
        ft = measure_frame(tr)
        pts = [(r, measure_figures(ft, r)) for r in grid()]
        base = measure_figures(ft, cur)
        front = frontier(pts)
        pf, bal = operating_points(pts, base, near=cur)
        lines += [f"### Frontier on the tuning set ({len(tr)} graded pairs; in-sample: expect less on new items)", "",
                  "| Rule | Lenient precision | Lenient recall (asked) | Strict precision | Strict recall (asked) |",
                  "|---|---|---|---|---|"]
        for r, m in front[:20]:
            lines.append(f"| {describe(r)} | {_p(m['lenient_precision'])} | {_p(m['lenient_recall_asked'])} | "
                         f"{_p(m['strict_precision'])} | {_p(m['strict_recall_asked'])} |")
        lines.append("")
        named = [("current", cur), ("precision first", pf[0]), ("balanced", bal[0])] + \
            ([("given on the command line", extra)] if extra else [])
        for name, r in named[1:3]:
            log(f"check tune: {name}: {describe(r) if r else 'none found'}")
    if ho:
        fh = measure_frame(ho)
        lines += ["### On the holdout set", "",
                  "| Settings | Rule | Pairs kept (estimate) | Graded pairs: kept / right and asked / all | "
                  "Lenient precision | Lenient recall (asked) | Lenient recall (right and digital) | Strict "
                  "precision | Strict recall (asked) | Strict recall (right and digital) |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        holdout["measure"] = {}
        for name, r in (named or [("current", cur)] + ([("given on the command line", extra)] if extra else [])):
            if not r:
                continue
            m = measure_figures(fh, r, ranges=True)
            holdout["measure"][name] = dict(rule=r, **m)
            kept_n = measure_kept(fh, r)
            base = f"{int(kept_n.sum())} / {int((fh.right['lenient'] * fh.cand).sum())} / {len(ho)}"
            holdout["measure"][name]["graded_kept"] = int(kept_n.sum())
            holdout["measure"][name]["graded_right_and_asked"] = int((fh.right["lenient"] * fh.cand).sum())
            holdout["measure"][name]["graded"] = len(ho)
            holdout["measure"][name]["graded_right_asked_digital"] = int((fh.right["lenient"] * fh.cand * fh.dig_t).sum())
            lines.append(f"| {name} | {describe(r)} | {m['kept_estimate']:,.0f} | {base} | "
                         + " | ".join(_p(m[k], m.get(k + '_range')) for k in (
                             "lenient_precision", "lenient_recall_asked", "lenient_recall_digital", "strict_precision",
                             "strict_recall_asked", "strict_recall_digital")) + " |")
        digital_n = int((fh.right["lenient"] * fh.cand * fh.dig_t).sum())
        lines += ["", f"The lenient recall over right and digital pairs rests on {digital_n} graded pairs (right, asked, "
                      f"and read as digital by at least two graders)."]
        gate = regions.FIRST_ASKED
        low = numpy.array([r["score_first"] < gate for r in ho], dtype=float)
        est, rng = fh.total(low * fh.right["lenient"])
        holdout["measure_right_below_gate"] = {"estimate": est, "range": rng}
        lines += ["", f"Right pairs (lenient) with a first score under {gate:g}, never asked a second look: about "
                      f"{est:,.0f} ({rng[0]:,.0f}-{rng[1]:,.0f}), from {int(low.sum())} graded pairs there.", ""]
        kept = measure_kept(fh, cur)
        ka, kd = kept * fh.aim_known, kept * fh.dig_known      # kept pairs with a truth for each question
        nd = kd * (1 - fh.dig_t)
        lines += [f"Kept pairs the graders read as only a general aim: {_p(fh.ratio(ka * fh.aim, ka), fh.boot(ka * fh.aim, ka))} "
                  f"(of {int(ka.sum())} kept graded pairs at least two graders answered it for); "
                  f"kept pairs the graders read as not digital: {_p(fh.ratio(nd, kd), fh.boot(nd, kd))} "
                  f"(of {int(kd.sum())} kept graded pairs at least two graders answered it for).", ""]
        holdout["quality"] = quality_rows(fh, ho, cur, seed)
    return lines


def strong_link_section(split, cur, extra, holdout):
    """link.strong_yes: swept on the tuning set, the named thresholds on the holdout set, and the never-asked gap."""
    lines = []
    strong_named = None
    lines += ["## The strong link (package asked about a measure)", ""]
    for s in ("tuning", "holdout"):
        rs = [r for r in split("package_measure", s) if r["score"] is not None]
        if not rs:
            continue
        f = Frame(rs)
        f.score = f.col(lambda r: r["score"])
        f.right = {h: f.col(lambda r, h=h: r["truth"][h]) for h in ("lenient", "strict")}
        if s == "tuning":
            pts = threshold_sweep(lambda t, f=f: strong_figures(f, t))
            lines += _sweep_table("link.strong_yes", pts, ("lenient_precision", "lenient_recall", "strict_precision",
                                                           "strict_recall"), len(rs))
            pf, bal = operating_points(pts, strong_figures(f, cur["strong_yes"]), rc="lenient_recall", near={"t": cur["strong_yes"]})
            strong_named = [("current", cur["strong_yes"]), ("precision first", pf[0] and pf[0]["t"]),
                            ("balanced", bal[0] and bal[0]["t"])] + ([("given", extra["strong_yes"])] if extra else [])
        else:
            pairs = strong_named or [("current", cur["strong_yes"])]
            holdout["strong_link"] = {}
            lines += ["On the holdout set:", "", "| Settings | link.strong_yes | Graded: at or above / right / all | Lenient "
                      "precision | Lenient recall | Strict precision | Strict recall |", "|---|---|---|---|---|---|---|"]
            for name, t in pairs:
                if t is None:
                    continue
                m = strong_figures(f, t, ranges=True)
                at_n, right_n = int((f.score >= t).sum()), int(f.right["lenient"].sum())
                holdout["strong_link"][name] = dict(threshold=t, graded_at_or_above=at_n, graded_right=right_n,
                                                    graded=len(f.rows), **m)
                lines.append(f"| {name} | {t:g} | {at_n} / {right_n} / {len(f.rows)} | " + " | ".join(_p(m[k], m.get(k + "_range")) for k in (
                    "lenient_precision", "lenient_recall", "strict_precision", "strict_recall")) + " |")
            lines.append("")
    gap = [r for r in split("package_measure", "holdout") if r["score"] is None]
    if gap:
        f = Frame(gap)
        for h in ("lenient", "strict"):
            est, rng = f.total(f.col(lambda r, h=h: r["truth"][h]))
            holdout.setdefault("never_asked", {})[h] = {"estimate": est, "range": rng}
        lines += [f"Packages with no package-measure score for any measure, each paired with a kept measure of its "
                  f"project (the packages the strong-link question never reached): about "
                  f"{holdout['never_asked']['lenient']['estimate']:,.0f} package x measure pairs are about the measure "
                  f"(lenient; range {holdout['never_asked']['lenient']['range'][0]:,.0f}-"
                  f"{holdout['never_asked']['lenient']['range'][1]:,.0f}), "
                  f"{holdout['never_asked']['strict']['estimate']:,.0f} strict, from {len(gap)} graded holdout pairs.", ""]
    return lines


def link_ladder_section(split, holdout):
    """The holdout share of links, by published level, where the package delivers the commitment."""
    lines = []
    ho_links = split("link", "holdout")
    if ho_links:
        lines += ["## Links by level (holdout set): share where carrying out the package delivers the commitment",
                  "", "| Level | Graded | Lenient | Strict | Graded, not cancelled | Lenient, not cancelled | "
                  "Graded, levels 1 to here | Cumulative lenient (levels 1 to here) |", "|---|---|---|---|---|---|---|---|"]
        f = Frame(ho_links)
        yes = {h: f.col(lambda r, h=h: r["truth"][h]) for h in ("lenient", "strict")}
        live = f.col(lambda r: not r["cancelled"])
        holdout["links"] = {}
        levels = sorted({r["region"] for r in ho_links})
        for lv in levels:
            at = f.col(lambda r, lv=lv: r["region"] == lv)
            upto = f.col(lambda r, lv=lv: r["region"] <= lv)
            m = {h: (f.ratio(at * yes[h], at), f.boot(at * yes[h], at)) for h in yes}
            holdout["links"][lv] = {"graded": int(at.sum()), **{h: {"share": v[0], "range": v[1]} for h, v in m.items()}}
            lines.append(f"| {lv} | {int(at.sum())} | {_p(*m['lenient'])} | {_p(*m['strict'])} | "
                         f"{int((at * live).sum())} | {_p(f.ratio(at * live * yes['lenient'], at * live))} | "
                         f"{int(upto.sum())} | {_p(f.ratio(upto * yes['lenient'], upto))} |")
        keyed = Counter(k for r in ho_links for k in r.get("commitment_keys", []))
        lines += ["", "Levels as published (commitment_package_links.level). The linked sentences' commitments, by "
                      "the key that made them: " + (", ".join(f"{k} {v}" for k, v in sorted(keyed.items())) or "none")
                  + ".", ""]
    return lines


def types_section(split, cur, extra, holdout):
    """floor.types: swept on the tuning set, the named floors on the holdout set."""
    lines = []
    types_named = None
    lines += ["## Types (floor.types)", ""]
    for s in ("tuning", "holdout"):
        rs = [r for r in split("types", s)]
        if not rs:
            continue
        f = Frame(rs, weight="types_pi")
        f.w = 1.0 / f.w
        if s == "tuning":
            pts = threshold_sweep(lambda t, f=f: types_figures(f, t))
            lines += _sweep_table("floor.types", pts, ("lenient_precision", "lenient_recall", "share_no_type"), len(rs),
                                  ("precision", "coverage", "share with no type"))
            pf, bal = operating_points(pts, types_figures(f, cur["types"]), rc="lenient_recall", near={"t": cur["types"]})
            types_named = [("current", cur["types"]), ("precision first", pf[0] and pf[0]["t"]),
                           ("balanced", bal[0] and bal[0]["t"])] + ([("given", extra["types"])] if extra else [])
        else:
            holdout["types"] = {}
            lines += ["On the holdout set:", "", "| Settings | floor.types | Precision | Coverage | Share with no type | Graded: with a type / "
                      "with a true type / all |", "|---|---|---|---|---|---|"]
            for name, t in types_named or [("current", cur["types"])]:
                if t is None:
                    continue
                m = types_figures(f, t, ranges=True)
                holdout["types"][name] = dict(threshold=t, **m)
                lines.append(f"| {name} | {t:g} | {_p(m['lenient_precision'], m['lenient_precision_range'])} | "
                             f"{_p(m['lenient_recall'], m['lenient_recall_range'])} | {_p(m['share_no_type'])} | "
                             f"{m['n_precision']} / {m['n_recall']} / {m['n']} |")
            lines.append("")
    return lines


def assets_section(split, cur, extra, holdout):
    """asset.floor: swept on the tuning set, the named floors on the holdout set, and the second look."""
    lines = []
    asset_named = None
    lines += ["## Sentence assets (asset.floor)", ""]
    for s in ("tuning", "holdout"):
        rs = [r for r in split("asset", s) if not r["truth"]["split"]]
        if not rs:
            continue
        f = Frame(rs)
        mult = cur["asset_multiple"]
        if s == "tuning":
            pts = threshold_sweep(lambda t, f=f, mult=mult: asset_figures(f, t, mult))
            lines += _sweep_table("asset.floor", pts, ("lenient_precision", "lenient_recall", "asset_where_none"), len(rs),
                                  ("precision", "coverage", "asset where the graders see none"))
            pf, bal = operating_points(pts, asset_figures(f, cur["asset"], mult), rc="lenient_recall", near={"t": cur["asset"]})
            asset_named = [("current", cur["asset"]), ("precision first", pf[0] and pf[0]["t"]),
                           ("balanced", bal[0] and bal[0]["t"])] + ([("given", extra["asset"])] if extra else [])
        else:
            holdout["assets"] = {}
            lines += ["On the holdout set:", "", "| Settings | asset.floor | Precision | Coverage | Asset where the "
                      "graders see none | Graded: with an asset / where graders see one / all |",
                      "|---|---|---|---|---|---|"]
            for name, t in asset_named or [("current", cur["asset"])]:
                if t is None:
                    continue
                m = asset_figures(f, t, mult, ranges=True)
                holdout["assets"][name] = dict(threshold=t, **m)
                lines.append(f"| {name} | {t:g} | {_p(m['lenient_precision'], m['lenient_precision_range'])} | "
                             f"{_p(m['lenient_recall'], m['lenient_recall_range'])} | {_p(m['asset_where_none'])} | "
                             f"{m['n_precision']} / {m['n_recall']} / {m['n']} |")
            unspec = f.col(lambda r: r["unspecified"])
            has = f.col(lambda r: bool(r["assets"]))
            g_unspec = f.col(lambda r: r["truth"]["type"] == "unspecified")
            g_has = f.col(lambda r: r["truth"]["asset"] not in (None, "none"))
            sl = f.col(lambda r: r["level"] == "second_look")
            sl_right = f.col(lambda r: r["level"] == "second_look" and r["truth"]["asset"] in r["second_look_assets"])
            sl_none = f.col(lambda r: r["level"] == "second_look" and r["truth"]["asset"] == "none")
            holdout["assets"]["published_unspecified_share"] = f.ratio(unspec, has)
            holdout["assets"]["graders_unspecified_share"] = f.ratio(g_unspec, g_has)
            holdout["assets"]["second_look_right"] = f.ratio(sl_right, sl)
            lines += ["", f"Published asset type 'unspecified': {_p(f.ratio(unspec, has))} of sentences with an asset "
                          f"({int(has.sum())} graded; graders: {_p(f.ratio(g_unspec, g_has))} of {int(g_has.sum())}). Assets from the second look: right "
                          f"{_p(f.ratio(sl_right, sl), f.boot(sl_right, sl))}, asset where the graders see none "
                          f"{_p(f.ratio(sl_none, sl))}, other asset {_p(f.ratio(sl - sl_right - sl_none, sl))} "
                          f"({int(sl.sum())} graded).", ""]
    return lines


def _sweep_table(setting, pts, keys, n, heads=None):
    heads = heads or tuple(k.replace("_", " ").capitalize() for k in keys)
    out = [f"Sweep of {setting} on the tuning set ({n} graded items):", "", f"| {setting} | " + " | ".join(heads) + " |",
           "|---" * (len(keys) + 1) + "|"]
    for r, m in pts:
        out.append(f"| {r['t']:g} | " + " | ".join(_p(m[k]) for k in keys) + " |")
    return out + [""]
