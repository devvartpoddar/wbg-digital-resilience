#!/usr/bin/env python3
"""The pipeline's command line: it reads the arguments and calls the code that does the work.

    ./wbg_portfolio run [--from S] [--to S] [--only S] [--measures a b] [--max-spend US$] [--dry-run]
        fetch > prepare > embed > search > classify > measure > link > publish (> defects):
        the run sheet, src/wbg_portfolio/pipeline.py
    ./wbg_portfolio add <set>...        a measure from its files to Postgres (run --from search --to measure)
    ./wbg_portfolio publish             every decision read again from the scores, then the views
    ./wbg_portfolio check draw|fill|evaluate|spotcheck|import   the grading cycle (src/wbg_portfolio/evaluate/)
    ./wbg_portfolio check sample|grade|tune --seed n             the evaluation sample: draw it, have three models
        grade it (--max-spend), tune on one part and report on the other (docs/method/evaluation.md)
    ./wbg_portfolio list|summary [filters]    the cohort, where each project stands
    ./wbg_portfolio prepare [filters] [--update]   the fetch stage, then the prepare stage (run --to prepare)
    ./wbg_portfolio try <slug> --expand "..." | --definition ... --phrase ...   a scratch measure in minutes (src/wbg_portfolio/decide/scratch.py)
    ./wbg_portfolio status | release | defects | sensitivity

Projects are selected from inputs/config/cohort.csv (src/wbg_portfolio/shared/selection.py).
Every threshold is a line of the control panel. The options that name a number (--max-spend, --jobs,
--workers, --seed, --docs) say how much to run or spend, not what a threshold is; `check tune --setting
NAME=VALUE` reports a setting's other value on the holdout set and changes nothing.
"""
import argparse, sys

from wbg_portfolio import commands, corpus_update, pipeline, stages
from wbg_portfolio.shared.paths import data_root
from wbg_portfolio.shared.selection import select
from wbg_portfolio.decide import ask
from wbg_portfolio.shared import control_panel

JOBS = int(control_panel.require("search.jobs"))     # label sets searched side by side
SENSITIVITY_DOCS = int(control_panel.require("sensitivity.docs"))
PERSON_EXPORT_ITEMS = int(control_panel.require("evaluation.person_export_items"))


def _filters(ap):
    ap.add_argument("--project", action="append", help="project id (repeat or comma-separate)")
    ap.add_argument("--set", action="append", dest="cohort_set",
                    help="the cohort's set: digital, digital_contributor or sectoral")
    ap.add_argument("--country", action="append", help="country code as in the cohort")
    ap.add_argument("--region", action="append", help="region name, or part of one")
    ap.add_argument("--fy", action="append", help="approval fiscal year")
    ap.add_argument("--practice", action="append",
                    help="Global Practice name or code, or part of one ('digital')")
    ap.add_argument("--unit", action="append",
                    help="managing unit or its code, or part of one ('IDD04')")


def _projects(args):
    """The project ids a command is cut to when a selection filter was given, else None."""
    if not any(getattr(args, k, None) for k in
               ("project", "cohort_set", "country", "region", "fy", "practice", "unit")):
        return None
    return sorted(_sel(args).ids)


def _sel(args):
    return select(project=args.project and ",".join(args.project),
                  country=args.country and ",".join(args.country),
                  region=args.region and ",".join(args.region),
                  fy=args.fy and ",".join(args.fy),
                  cohort_set=args.cohort_set and ",".join(args.cohort_set),
                  practice=args.practice and ",".join(args.practice),
                  unit=args.unit and ",".join(args.unit))


def _run(args, data):
    return pipeline.run(args, data, selected=lambda: _sel(args), projects=_projects(args))


def _parser():
    from wbg_portfolio.evaluate.graders import GRADERS
    ap = argparse.ArgumentParser(prog="wbg_portfolio", description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=None, help="data folder (default: the main checkout's data/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _selection_commands(sub)
    _run_commands(sub)
    _try_command(sub)
    _check_command(sub, GRADERS)
    sub.add_parser("defects", help="count known defects in the cleaned text and the procurement tables (reports in data/reports/)")
    p = sub.add_parser("sensitivity", help="how much the cleaned text depends on its settings")
    p.add_argument("--docs", type=int, default=SENSITIVITY_DOCS)
    sub.add_parser("status", help="one screen: the code and data release, what the store holds and what was "
                                  "spent")
    sub.add_parser("release", help="record the store's current data as a release")
    return ap


def _selection_commands(sub):
    for name, text in (("list", "show the projects a selection covers"),
                       ("prepare", "fetch what is missing, then rebuild the tables whose code or inputs changed; no model, no cap "
                                   "(the run sheet's fetch stage, then its prepare stage: run --to prepare)"),
                       ("summary", "where each selected project stands")):
        p = sub.add_parser(name, help=text)
        _filters(p)
        if name == "prepare":
            p.add_argument("--update", action="store_true", help="fetch the selected projects again")


def _run_commands(sub):
    p = sub.add_parser("run", help="the pipeline, or any stretch of it")
    p.add_argument("--from", dest="from_stage", choices=pipeline.NAMES, default=None)
    p.add_argument("--to", dest="to_stage", choices=pipeline.NAMES, default=None)
    p.add_argument("--only", choices=pipeline.NAMES, default=None)
    p.add_argument("--measures", nargs="+", default=None, help="the sets (default: every set)")
    p.add_argument("--jobs", type=int, default=JOBS, help="search sets side by side (search.jobs)")
    p.add_argument("--workers", type=int, default=ask.WORKERS, help="model requests in flight (ask.workers)")
    p.add_argument("--update", action="store_true", help="fetch the selected projects again")
    p.add_argument("--refresh-projects", action="store_true", help="fetch every project record again")
    p.add_argument("--dry-run", action="store_true", help="estimates only; nothing asked or written")
    p.add_argument("--max-spend", type=float, default=None, help="US$ the run may spend on models")
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    _filters(p)
    p = sub.add_parser("add", help="a new measure from its files: its search, first pass and later questions "
                                   "(run --from search --to measure); then run --from link for its links and "
                                   "the publish")
    p.add_argument("label_set", nargs="+")
    p.add_argument("--jobs", type=int, default=JOBS)
    p.add_argument("--workers", type=int, default=ask.WORKERS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-spend", type=float, default=None)
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    _filters(p)
    sub.add_parser("publish", help="every decision read again from the scores, then the views")


def _try_command(sub):
    p = sub.add_parser("try", help="a scratch measure against the corpus in minutes (src/wbg_portfolio/decide/scratch.py)")
    p.add_argument("slug", nargs="?", help="a short name: e_waste")
    p.add_argument("--expand", metavar="ASK", help="one cheap generative call writes the definition, phrases and patterns from this ask")
    p.add_argument("--name")
    p.add_argument("--definition")
    p.add_argument("--phrase", action="append", help="a search phrase (repeat)")
    p.add_argument("--pattern", action="append", help="a whole-word regular expression (repeat)")
    p.add_argument("--note")
    p.add_argument("--list", action="store_true", help="what has been tried, with counts")
    p.add_argument("--workers", type=int, default=ask.WORKERS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-spend", type=float, default=None, help="US$ the try may spend on models")
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    for k in ("project", "country", "region", "fy", "practice", "unit"):
        p.add_argument(f"--{k}", action="append")
    p.add_argument("--set", action="append", dest="cohort_set")


def _check_command(sub, graders):
    p = sub.add_parser("check", help="the grading cycle (src/wbg_portfolio/evaluate/)")
    p.add_argument("what", choices=("draw", "fill", "evaluate", "spotcheck", "import", "sample", "grade", "tune"))
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--design", choices=("train", "eval", "elusion"), default="train")
    p.add_argument("--file", help="fill: the JSONL of answers; spotcheck: the fills to check")
    p.add_argument("--grader", help="fill: who or what graded (recorded on every grade)")
    p.add_argument("--out", help="spotcheck: the workbook to write")
    p.add_argument("--grid", action="store_true", help="evaluate: also rank the layer settings (slow)")
    p.add_argument("--graders", nargs="+", default=list(graders),
                   help="grade, tune: the three grader models (default: %(default)s)")
    p.add_argument("--max-spend", type=float, default=None, help="grade: US$ the graders may spend")
    p.add_argument("--fresh-store", action="store_true", help="grade: the answer store is meant to be empty")
    p.add_argument("--workers", type=int, default=ask.WORKERS, help="grade: model requests in flight")
    p.add_argument("--export-for-person", type=int, nargs="?", const=PERSON_EXPORT_ITEMS, default=None, metavar="N",
                   help=f"grade: write N measure items (default {PERSON_EXPORT_ITEMS}) for a person to grade")
    p.add_argument("--read-person", metavar="FILE", help="grade: how the graders agree with a person's grades")
    p.add_argument("--setting", action="append", metavar="NAME=VALUE",
                   help="tune: also report these settings on the holdout set (repeat)")
    p.add_argument("--replace-partly-graded", action="store_true",
                   help="tune: replace the holdout rows of measure_quality although some measure items have no truth yet")
    p.add_argument("--dry-run", action="store_true")


def main(argv=None):
    args = _parser().parse_args(argv)
    # Every line reaches a log file or a service's journal as it is printed, not when a buffer
    # fills: a watcher tells a working run from a stuck one by them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    data = args.data or data_root()
    if args.cmd == "run":
        return _run(args, data)
    if args.cmd == "add":
        return pipeline.add_measures(args, data, selected=lambda: _sel(args), projects=_projects(args))
    if args.cmd == "check":
        from wbg_portfolio import check
        return check.check(args, data)
    if args.cmd == "try":
        from wbg_portfolio.decide import scratch
        args.projects = _projects(args)
        return scratch.run(args, data)
    return _simple(args, data)


def _simple(args, data):
    """The commands with nothing to ask a model: they print, publish or run one file."""
    if args.cmd == "publish":
        commands.publish(data)
    elif args.cmd == "status":
        commands.status(data)
    elif args.cmd == "release":
        commands.record_release(data)
    elif args.cmd == "defects":
        stages.count_defects(data)
    elif args.cmd == "sensitivity":
        commands.sensitivity(data, args.docs)
    elif args.cmd == "list":
        commands.list_projects(_sel(args))
    elif args.cmd == "prepare":
        corpus_update.bring_up_to_date(_sel(args), update=args.update, data=data)
    elif args.cmd == "summary":
        commands.summary(_sel(args), data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
