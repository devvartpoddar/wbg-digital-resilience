"""./wbg_portfolio check: the grading cycle, one subcommand per step (src/wbg_portfolio/evaluate/).
cli.py reads the arguments and calls check()."""
from wbg_portfolio import run as the_run
from wbg_portfolio.shared.paths import where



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
        return 0 if person_grades.import_file_grades(conn, data) >= 0 else 1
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
        tune.tune(conn, data, args.seed, graders=args.graders, settings=args.setting,
                  replace_partly_graded=args.replace_partly_graded)
        return 0
    corpus = Corpus(data)
    if args.what == "draw":
        draws.draw_tasks(conn, data, corpus, args.seed, design=args.design, dry_run=args.dry_run)
    else:
        fit.fit_and_report(conn, data, corpus, grid=args.grid)
    return 0


def grade(args, data, conn):
    """check grade: the graders' answers for a drawn sample (paid: --max-spend), or the person's file."""
    from wbg_portfolio.shared import openrouter
    from wbg_portfolio.shared.spend import close_window, open_paid_window
    from wbg_portfolio.shared import db
    from wbg_portfolio.evaluate import graders
    if args.export_for_person is not None:
        graders.export_agreement_sheet(data, args.seed, args.export_for_person)
        return 0
    if args.read_person:
        graders.read_agreement_sheet(conn, data, args.seed, args.read_person, args.graders)
        return 0
    db.check_store(conn, fresh=args.fresh_store)
    command = {"stages": ["grade"], "seed": args.seed, "graders": list(args.graders)}
    if not args.dry_run:
        open_paid_window(data, command, args.max_spend, "check grade: the graders are paid")
    ok = graders.grade(conn, data, args.seed, args.graders, api_key="" if args.dry_run else openrouter.key(),
                       dry_run=args.dry_run, workers=args.workers)
    the_run.refused_report()
    if ok and not args.dry_run:
        close_window(data, command)
    return 0 if ok or args.dry_run else 1
