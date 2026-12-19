"""Tune the thresholds on the tuning set of a graded sample and report on the holdout set
(docs/method/evaluation.md). Asks nothing: the graders' answers are read from the store, the scores from the
sample's rows, so it can be run again at any time.

  tune(conn, data, seed, graders, settings) -> data/reports/evaluation_s<seed>.md and holdout_s<seed>.json,
                                               and the holdout rows of <schema>.measure_quality

The figures are estimates.py, the sweep and operating points sweep.py, the report report.py and the
measure_quality rows quality_rows.py. Precision and recall are given twice: lenient (two of three graders
give 2 or 3, or yes) and strict (two of three give 3, or yes with none unsure).
"""
import json
import math
from collections import Counter

from wbg_portfolio.decide import kept
from wbg_portfolio.evaluate import graders as G
from wbg_portfolio.evaluate import report
from wbg_portfolio.evaluate.quality_rows import write_quality
from wbg_portfolio.shared import control_panel, files
from wbg_portfolio.shared.paths import where


def current():
    """The settings as the panel reads them now."""
    b = kept.band()
    return {"low": b["low"], "context": b["context"], "second_grade": b["second_grade"],
            "digital": kept.digital_floor(), "strong_yes": float(control_panel.require("link.strong_yes")),
            "types": float(control_panel.require("floor.types")), "asset": float(control_panel.require("asset.floor")),
            "asset_multiple": control_panel.flag("asset.multiple")}


SETTING_KEYS = {"band.low": "low", "band.context": "context",
                "band.second_grade": "second_grade", "digital.floor": "digital", "link.strong_yes": "strong_yes",
                "floor.types": "types", "asset.floor": "asset"}


def given(settings):
    """[name=value, ...] from the command line over the current settings, or None."""
    if not settings:
        return None
    out = current()
    for s in settings:
        k, _, v = s.partition("=")
        if k.strip() not in SETTING_KEYS:
            raise SystemExit(f"check tune: --setting {s!r}: one of {', '.join(SETTING_KEYS)}")
        out[SETTING_KEYS[k.strip()]] = float(v)
    return out


def load(conn, data, seed, graders):
    """{kind: [row with "truth"]} of the sample, and the counts of items with no truth (fewer than two
    readable graders) and left out (their measure no longer in the label files)."""
    got, gone = G.answers(conn, data, seed, graders)
    out, no_truth = {}, Counter()
    for kind, its in got.items():
        rows = []
        for item_id, r, by in its:
            t = G.truth(kind, by)
            if t is None:
                no_truth[kind] += 1
                continue
            rows.append(dict(r, truth=t, item_id=item_id))
        out[kind] = rows
    return out, no_truth, gone


def _without_nan(x):
    """x with every undefined number (a range or ratio with nothing under it) as None: JSON has no NaN."""
    if isinstance(x, dict):
        return {k: _without_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_without_nan(v) for v in x]
    return None if isinstance(x, float) and math.isnan(x) else x


def tune(conn, data, seed, graders=G.GRADERS, settings=None, log=print, replace_partly_graded=False):
    """The sweep on the tuning set, the named settings on the holdout set, the report and the holdout
    figures. Returns the report's path. The holdout rows of measure_quality, which the app quotes, are replaced
    only when every measure item of the seed has a truth; for a partly graded seed the report is written and the
    run stops, unless `replace_partly_graded`."""
    rows, no_truth, gone = load(conn, data, seed, graders)
    split = lambda kind, s: [r for r in rows.get(kind, []) if r["set"] == s]
    cur, extra = current(), given(settings)
    lines = [f"# Evaluation of sample s{seed}: tuned on the tuning set, reported on the holdout set", "",
             "Graded by three models (" + ", ".join(graders) + "), not by people. Lenient: at least two of the "
             "three give 2 or 3 (or yes); strict: at least two give 3 (or yes, with none unsure). The graders are "
             "known to be generous on sentences that say the project may do something, so read the strict figure "
             "beside the lenient one. Every figure is weighted by one over the item's chance of being drawn; ranges "
             "are 90 per cent, from resampling projects. Recall counts only what the pipeline asked about.", "",
             "Items with no truth (fewer than two readable graders): "
             + (", ".join(f"{k} {v}" for k, v in sorted(no_truth.items())) or "none")
             + (f"; {gone} left out because their measure is no longer in the label files" if gone else "") + ".", ""]
    holdout = {"seed": seed, "graders": list(graders)}

    lines += report.measure_section(split, cur, extra, holdout, seed, log)
    lines += report.strong_link_section(split, cur, extra, holdout)
    lines += report.link_ladder_section(split, holdout)
    lines += report.types_section(split, cur, extra, holdout)
    lines += report.assets_section(split, cur, extra, holdout)

    path = where(data, "reports", f"evaluation_s{seed}.md")
    files.write_atomic(path, "\n".join(lines) + "\n")
    files.write_atomic(where(data, "reports", f"holdout_s{seed}.json"),
                        json.dumps(_without_nan(holdout), indent=1, sort_keys=True, default=str, allow_nan=False))
    log(f"check tune: report -> {path}")
    if holdout.get("quality"):
        if no_truth["measure"] and not replace_partly_graded:
            raise SystemExit(f"check tune: {no_truth['measure']} measure item(s) of seed {seed} have no truth yet, so "
                             f"the holdout rows of measure_quality, which the app quotes, were not replaced; the "
                             f"report is written. Grade the rest (check grade --seed {seed}) and tune again, or run "
                             f"check tune --replace-partly-graded to replace them from the graded part.")
        write_quality(conn, holdout["quality"])
    return path
