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
    ./wbg_portfolio list|prepare|summary [filters]              the cohort, the corpus, where each project stands
    ./wbg_portfolio try <slug> --expand "..." | --definition ... --phrase ...   a scratch measure in minutes (src/wbg_portfolio/decide/scratch.py)
    ./wbg_portfolio status | release | defects | sensitivity

Projects are selected from inputs/config/cohort.csv (src/wbg_portfolio/shared/selection.py).
Every threshold is a line of the control panel; no option here moves a number.
"""
import argparse, sys

from wbg_portfolio import pipeline
from wbg_portfolio.shared.paths import data_root, where
from wbg_portfolio.shared.selection import select
from wbg_portfolio.publish import brief
from wbg_portfolio.decide import ask
from wbg_portfolio.shared import control_panel

JOBS = int(control_panel.require("search.jobs"))     # label sets searched side by side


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


def _print_rows(rows, cols):
    if not rows:
        print("(none)")
        return
    width = {c: min(40, max(len(c), *(len(str(r.get(c, ""))) for r in rows))) for c in cols}
    print("  ".join(c.ljust(width[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, ""))[:40].ljust(width[c]) for c in cols))


def _run(args, data):
    return pipeline.run(args, data, selected=lambda: _sel(args), projects=_projects(args))


def check(args, data):
    from wbg_portfolio.shared import db
    conn = db.connect()
    try:
        return _check(args, data, conn)
    finally:
        conn.close()


def _check(args, data, conn):
    from wbg_portfolio.shared import db
    from wbg_portfolio.evaluate import draws
    from wbg_portfolio.evaluate import fit
    from wbg_portfolio.evaluate import person_grades
    from wbg_portfolio.decide.corpus import Corpus
    db.ensure(conn)
    if args.what == "import":
        return 0 if person_grades.import_legacy(conn, data) >= 0 else 1
    if args.what == "fill":
        person_grades.fill(conn, data, args.seed, args.file, grader=args.grader or "")
        return 0
    if args.what == "spotcheck":
        out = args.out or where(data, "review", f"spotcheck_s{args.seed}.xlsx")
        print(f"wrote {person_grades.spotcheck(data, args.seed, args.file, out)}")
        return 0
    if args.what in ("grade", "tune") and len(set(args.graders)) != 3:
        raise SystemExit("check: --graders takes three different models")
    if args.what == "sample":
        from wbg_portfolio.evaluate import sample
        sample.draw(conn, data, args.seed, dry_run=args.dry_run)
        return 0
    if args.what == "grade":
        return grade(args, data, conn)
    if args.what == "tune":
        from wbg_portfolio.evaluate import tune
        tune.tune(conn, data, args.seed, graders=args.graders, settings=args.setting)
        return 0
    corpus = Corpus(data)
    if args.what == "draw":
        draws.draw(conn, data, corpus, args.seed, design=args.design, dry_run=args.dry_run)
    else:
        fit.evaluate(conn, data, corpus, grid=args.grid)
    return 0


def grade(args, data, conn):
    """check grade: the graders' answers for a drawn sample (paid: --max-spend), or the person's file."""
    from wbg_portfolio.shared import openrouter
    from wbg_portfolio.shared.spend import close_window, open_window
    from wbg_portfolio.shared import db
    from wbg_portfolio.evaluate import graders
    if args.export_for_person is not None:
        graders.export_for_person(data, args.seed, args.export_for_person)
        return 0
    if args.read_person:
        graders.read_person(conn, data, args.seed, args.read_person, args.graders)
        return 0
    db.check_store(conn, fresh=args.fresh_store)
    command = {"stages": ["grade"], "seed": args.seed, "graders": list(args.graders)}
    if not args.dry_run:
        if args.max_spend is None:
            raise SystemExit("check grade: the graders are paid; give --max-spend <US$> (what you expect it to "
                             "cost), or --dry-run for the estimate")
        print(open_window(data, command, args.max_spend), flush=True)
    ok = graders.grade(conn, data, args.seed, args.graders, api_key="" if args.dry_run else openrouter.key(),
                       dry_run=args.dry_run, workers=args.workers)
    pipeline.refused_report()
    if ok and not args.dry_run:
        close_window(data, command)
    return 0 if ok or args.dry_run else 1


def main(argv=None):
    from wbg_portfolio.evaluate.graders import GRADERS
    ap = argparse.ArgumentParser(prog="wbg_portfolio", description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=None, help="data folder (default: the main checkout's data/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("list", "show the projects a selection covers"),
                       ("prepare", "fetch what is missing and rebuild what changed"),
                       ("summary", "where each selected project stands")):
        p = sub.add_parser(name, help=text)
        _filters(p)
        if name == "prepare":
            p.add_argument("--update", action="store_true", help="fetch the selected projects again")
    p = sub.add_parser("run", help="the pipeline, or any stretch of it")
    p.add_argument("--from", dest="from_stage", choices=pipeline.NAMES, default=None)
    p.add_argument("--to", dest="to_stage", choices=pipeline.NAMES, default=None)
    p.add_argument("--only", choices=pipeline.NAMES, default=None)
    p.add_argument("--measures", nargs="*", default=None, help="the sets (default: every set)")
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
    p = sub.add_parser("check", help="the grading cycle (src/wbg_portfolio/evaluate/)")
    p.add_argument("what", choices=("draw", "fill", "evaluate", "spotcheck", "import", "sample", "grade", "tune"))
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--design", choices=("train", "eval", "elusion"), default="train")
    p.add_argument("--file", help="fill: the JSONL of answers; spotcheck: the fills to check")
    p.add_argument("--grader", help="fill: who or what graded (recorded on every grade)")
    p.add_argument("--out", help="spotcheck: the workbook to write")
    p.add_argument("--grid", action="store_true", help="evaluate: also rank the layer settings (slow)")
    p.add_argument("--graders", nargs="+", default=list(GRADERS),
                   help="grade, tune: the three grader models (default: %(default)s)")
    p.add_argument("--max-spend", type=float, default=None, help="grade: US$ the graders may spend")
    p.add_argument("--fresh-store", action="store_true", help="grade: the answer store is meant to be empty")
    p.add_argument("--workers", type=int, default=ask.WORKERS, help="grade: model requests in flight")
    p.add_argument("--export-for-person", type=int, nargs="?", const=100, default=None, metavar="N",
                   help="grade: write N measure items (default 100) for a person to grade")
    p.add_argument("--read-person", metavar="FILE", help="grade: how the graders agree with a person's grades")
    p.add_argument("--setting", action="append", metavar="NAME=VALUE",
                   help="tune: also report these settings on the holdout set (repeat)")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("defects", help="count known defects in the cleaned text and the procurement tables (reports in data/reports/)")
    p = sub.add_parser("sensitivity", help="how much the cleaned text depends on its settings")
    p.add_argument("--docs", type=int, default=10)
    sub.add_parser("status", help="one screen: the code and data release, what the store holds and what was "
                                  "spent")
    sub.add_parser("release", help="record the store's current data as a release")
    args = ap.parse_args(argv)
    # Every line reaches a log file or a service's journal as it is printed, not when a buffer
    # fills: a watcher tells a working run from a stuck one by them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    data = args.data or data_root()
    if args.cmd == "run":
        return _run(args, data)
    if args.cmd == "add":
        args.from_stage, args.to_stage, args.only = "search", "measure", None
        args.measures, args.update, args.refresh_projects = args.label_set, False, False
        return _run(args, data)
    if args.cmd == "publish":
        from wbg_portfolio.shared import db
        from wbg_portfolio.publish import tables
        with db.connect() as conn:
            db.ensure(conn)
            tables.publish(conn, data)
        return 0
    if args.cmd == "check":
        return check(args, data)
    if args.cmd == "try":
        from wbg_portfolio.decide import scratch
        args.projects = _projects(args)
        return scratch.run(args, data)
    if args.cmd == "status":
        from wbg_portfolio.publish import release
        print("\n".join(release.status(data)))
        print("\n".join(brief.brief(data)))
        return 0
    if args.cmd == "release":
        pipeline.run_file("publish/release.py", data=data)
        return 0
    if args.cmd == "defects":
        pipeline.run_file("prepare/defects.py", data=data, tail=2)
        return 0
    if args.cmd == "sensitivity":
        pipeline.run_file("prepare/sensitivity.py", "--docs", str(args.docs), data=data)
        return 0
    sel = _sel(args)
    if args.cmd == "list":
        _print_rows(sel.rows, ["project_id", "country_code", "region", "approval_fy", "status",
                               "closing_date", "practice", "unit_code"])
        print(f"\n{len(sel)} projects")
    elif args.cmd == "prepare":
        pipeline.bring_up_to_date(sel, update=args.update, data=data)
    elif args.cmd == "summary":
        _print_rows(brief.summary(sel, data), ["project_id", "country_code", "status", "closing_date",
                                         "latest_plan_date", "packages", "coming_up_packages",
                                         "coming_up_estimated_usd", "overdue_packages",
                                         "still_ahead_packages", "next_date",
                                         "open_notices", "contracts_signed"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
