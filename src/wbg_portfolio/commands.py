"""The work behind the commands that are not a stage or a check: what cli.py calls once it has read
the arguments. They print what the store holds, publish it, or run one file of the pipeline."""
from wbg_portfolio import stage_processes
from wbg_portfolio.publish import brief, project_summary, release, decision_tables
from wbg_portfolio.shared import db

LIST_COLUMNS = ["project_id", "country_code", "region", "approval_fy", "status", "closing_date",
                "practice", "unit_code"]
SUMMARY_COLUMNS = ["project_id", "country_code", "status", "closing_date", "latest_plan_date",
                   "packages", "coming_up_packages", "coming_up_estimated_usd", "coming_up_without_estimate",
                   "overdue_packages",
                   "still_ahead_packages", "next_date", "open_notices", "contracts_signed"]


def _print_rows(rows, cols):
    if not rows:
        print("(none)")
        return
    width = {c: min(40, max(len(c), *(len(str(r.get(c, ""))) for r in rows))) for c in cols}
    print("  ".join(c.ljust(width[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, ""))[:40].ljust(width[c]) for c in cols))


def list_projects(sel):
    _print_rows(sel.rows, LIST_COLUMNS)
    print(f"\n{len(sel)} projects")


def summary(sel, data):
    _print_rows(project_summary.summary(sel, data), SUMMARY_COLUMNS)


def status(data):
    """One screen: the code and data release, what the store holds and what was spent."""
    print("\n".join(release.status(data)))
    print("\n".join(brief.brief()))


def publish(data):
    """Every decision table read again from the scores, then the views."""
    with db.connect() as conn:
        db.ensure(conn)
        decision_tables.publish(conn, data)


def record_release(data):
    stage_processes.run_file("publish/release.py", data=data)


def sensitivity(data, docs):
    stage_processes.run_file("prepare/sensitivity.py", "--docs", str(docs), data=data)
