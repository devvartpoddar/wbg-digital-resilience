"""Fetch the cohort's procurement plans, notices and awards, and write the raw tables.

Reads  inputs/config/cohort.csv
Writes data/raw/{plans,notices,awards}/ (stored responses), data/raw/fetch_log.csv,
       data/procurement/{packages,notices,awards}_raw.csv,
       data/reports/fetch_procurement.txt

The pulling is fetch/plan_files.py's (plans) and fetch/notices_awards.py's; this file puts
what they return into the three tables, keeping the rows of a project that was not read in
full, and records which projects were fully fetched. Plan renditions are fixed-width text
whose cells clip at the column edge; fetch/plan_rows.py reads the STEP tables in them.
Everything derived (codes, labels, language) is computed in prepare/packages.py."""
import argparse, json, os, sys
from collections import Counter

from wbg_portfolio.fetch.listing import RETRY_NOTE, FetchLog
from wbg_portfolio.fetch.notices_awards import collect_awards, collect_notices
from wbg_portfolio.fetch.plan_files import (collect_plans, fetch_plan_pdfs, fully_fetched, list_plans,
                                            referenced_plan_docs)
from wbg_portfolio.fetch.procurement_report import write_report
from wbg_portfolio.shared import control_panel, files
from wbg_portfolio.shared.cohort import included_rows
from wbg_portfolio.shared.files import write_csv
from wbg_portfolio.shared.paths import cohort_path, data_root, where, write_fetch_status

RAW_PACKAGE_COLS = [
    "package_version_id", "project_id", "plan_version", "plan_doc_id",
    "plan_disclosure_date", "borrower_ref", "description", "category_raw",
    "method_raw", "market_approach", "status_raw", "planned_date", "revised_date",
    "estimated_amount", "actual_amount", "currency", "content_sha256", "fetched_at",
    "section", "record_index", "cells_raw",
]
RAW_NOTICE_COLS = [
    "notice_id", "project_id", "notice_type", "notice_status", "publication_date",
    "deadline_date", "borrower_ref", "description", "category_raw", "method_code",
    "method_raw", "country_name", "notice_lang",
]
RAW_AWARD_COLS = [
    "contract_id", "project_id", "borrower_ref", "description", "signed_date",
    "no_objection_date", "total_amount", "currency", "category_raw", "method_raw",
    "review_type", "supplier_name", "supplier_country", "supplier_amount", "region",
    "sector",
]


def projects_emptied(plans_ok, new_rows, packages_path, empty_docs=()):
    """The projects among plans_ok whose earlier package rows must stay: a project that has rows
    on disk and none in new_rows, or one of whose plan versions has rows on disk and read to
    nothing now (empty_docs: (doc id, project id, looks_like_a_plan)). A plan that parses to
    nothing this time must not wipe what an earlier read found."""
    have = {r["project_id"] for r in new_rows}
    earlier = {(r["project_id"], r["plan_version"]) for r in files.iter_csv(packages_path)}
    whole = {p for p, _ in earlier} & (plans_ok - have)
    partly = {pid for did, pid, _ in empty_docs if (pid, did) in earlier} & plans_ok
    return whole | partly


def plan_pdfs_only(projects, args, log):
    """Download the plan PDFs the cleaned packages draw on, and nothing else. The run's second
    pass (corpus_update.bring_up_to_date) uses it: the renditions were parsed and the tables written minutes before,
    and doing both again for the whole cohort holds several gigabytes for no change. The plan
    listings are asked for again over the network. A project whose listing or PDF download
    failed is moved to the failed list of the fetch status, so it is fetched again on the
    schedule of every failed fetch. A project is not moved back to ok when its PDF comes here:
    the status keeps no reason, and the project may have failed on a notice or an award."""
    referenced = None if args.all_plan_pdfs else referenced_plan_docs(args.data)
    tasks, listing_failed = [], set()
    for proj in projects:
        pid = proj["project_id"]
        try:
            docs = list_plans(pid, log, args.delay)
        except Exception as exc:                       # noqa: BLE001
            listing_failed.add(pid)
            print(f"{pid} plan listing failed: {exc}", flush=True)
            continue
        tasks.extend((pid, d) for d in docs if d["txturl"])
    report = fetch_plan_pdfs(tasks, args.data, log, args.refresh, args.delay, args.workers,
                             referenced=referenced)
    log.write()
    failed = {f[0] for f in report["failed"]} | listing_failed
    path = where(args.data, "fetch_status", "procurement.json")
    if failed:
        status = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                status = json.load(fh)
        write_fetch_status(args.data, "procurement", set(status.get("ok", [])) - failed,
                           set(status.get("failed", [])) | failed)
    print(f"plan PDFs: {report['fetched']} downloaded, {report['cached']} on disk, "
          f"{len(report['failed'])} failed, {len(report['no_pdf'])} with no PDF address, "
          f"{len(report['not_referenced'])} not referenced by the cleaned packages", flush=True)
    return 0


def _strip_parse_keys(package_rows):
    """Take the parse's working keys off each row in place and count what they carried:
    (plan_doc_id -> content hash, glued fragments, columns per section, rows without an
    Estimated Amount column)."""
    seen_hash = {}
    wrap_seams_total = 0
    section_columns = Counter()
    no_estimated_column = 0
    # The parse's working keys are taken off each row in place: a second copy of half a
    # million rows does not fit in memory beside the first.
    for row in package_rows:
        wrap_seams_total += row.pop("_wrap_seams", 0)
        row.pop("_dates", None)
        row.pop("_layout", None)
        section_columns[(row["section"], row.pop("_columns", ""))] += 1
        no_estimated_column += 1 if row.pop("_no_est", False) else 0
        if not seen_hash.get(row["plan_doc_id"]):
            seen_hash[row["plan_doc_id"]] = row["content_sha256"]
    return seen_hash, wrap_seams_total, section_columns, no_estimated_column


def _write_tables(proc_dir, prep, notices, awards, plans_ok, notices_ok, awards_ok):
    """Write the three raw tables: rows of projects fully re-read replace their old rows,
    every other project's old rows stay."""
    for name, cols, rows, order, ok in (
            ("packages_raw.csv", RAW_PACKAGE_COLS, prep,
             ("project_id", "plan_version", "record_index"), plans_ok),
            ("notices_raw.csv", RAW_NOTICE_COLS, notices, ("project_id", "notice_id"),
             notices_ok),
            ("awards_raw.csv", RAW_AWARD_COLS, awards, ("project_id", "contract_id"), awards_ok)):
        path = os.path.join(proc_dir, name)
        rows = [r for r in rows if r["project_id"] in ok] + \
            [r for r in files.iter_csv(path) if r["project_id"] not in ok]
        rows.sort(key=lambda r: tuple(str(r.get(k, "")).zfill(8) if k == "record_index"
                                      else str(r.get(k, "")) for k in order))
        write_csv(path, cols, rows)




def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", default=cohort_path())
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--limit", type=int, default=0, help="first N projects (smoke run)")
    ap.add_argument("--projects", default="",
                    help="comma-separated project ids: fetch only these; the other "
                         "projects' rows are kept from the earlier run")
    ap.add_argument("--delay", type=float, default=control_panel.require("fetch.delay_seconds"))
    ap.add_argument("--workers", type=int, default=control_panel.require("fetch.plan_workers"),
                    help="concurrent plan rendition downloads")
    ap.add_argument("--refresh", action="store_true",
                    help="re-download even where a raw file exists")
    ap.add_argument("--refresh-records", action="store_true",
                    help="request notices and awards again (they change); plan "
                         "renditions already on disk are kept")
    ap.add_argument("--skip-plans", action="store_true")
    ap.add_argument("--all-plan-pdfs", action="store_true",
                    help="download the PDF of every listed plan rendition; by default only "
                         "the plans the cleaned packages table draws on are downloaded")
    ap.add_argument("--plan-pdfs-only", action="store_true",
                    help="only download the PDFs of the plans the cleaned packages draw on; "
                         "no rendition is parsed and no table is written")
    args = ap.parse_args()

    projects = included_rows(args.cohort)
    if args.projects:
        wanted = {p.strip() for p in args.projects.split(",") if p.strip()}
        projects = [p for p in projects if p["project_id"] in wanted]
    if args.limit:
        projects = projects[:args.limit]
    proc_dir = where(args.data, "procurement")
    os.makedirs(proc_dir, exist_ok=True)

    log = FetchLog(where(args.data, "fetch_log"))

    if args.plan_pdfs_only:
        return plan_pdfs_only(projects, args, log)

    package_rows, listing_fail, no_plan, plan_fail, free_chars = [], [], [], [], []
    bundle_docs, empty_docs = [], []
    pdf_report = {"fetched": 0, "cached": 0, "no_pdf": [], "failed": [], "not_referenced": []}
    if not args.skip_plans:
        # Only the plan documents the cleaned packages draw on: the rest can fill nothing.
        referenced = None if args.all_plan_pdfs else referenced_plan_docs(args.data)
        previous = {}
        for r in files.iter_csv(os.path.join(proc_dir, "packages_raw.csv")):
            previous.setdefault(r["plan_doc_id"], (r["content_sha256"], r["fetched_at"]))
        (package_rows, listing_fail, no_plan, plan_fail, free_chars, bundle_docs,
         empty_docs, pdf_report) = collect_plans(projects, args.data, log, args.refresh,
                                                 args.delay, workers=args.workers,
                                                 previous=previous,
                                                 referenced=referenced)

    # Prepare at output, not at input: nothing is dropped for looking irrelevant.
    seen_hash, wrap_seams_total, section_columns, no_estimated_column = _strip_parse_keys(package_rows)
    prep = package_rows

    refresh_records = args.refresh or args.refresh_records
    notices, notice_fail = collect_notices(projects, args.data, log, refresh_records,
                                           args.delay)
    awards, award_fail = collect_awards(projects, args.data, log, refresh_records,
                                        args.delay)

    # Only the rows of projects fully re-read are replaced: a partial or failed run never
    # shrinks a table.
    asked = {p["project_id"] for p in projects}
    plans_ok = set() if args.skip_plans else asked - (
        {p for p, _ in listing_fail} | {f[0] for f in plan_fail})
    emptied = projects_emptied(plans_ok, package_rows, os.path.join(proc_dir, "packages_raw.csv"),
                               empty_docs)
    if emptied:
        print(f"WARNING: {len(emptied)} project(s) with a plan re-read to NO package row, their earlier rows "
              f"are KEPT and they are fetched again ({RETRY_NOTE}): {', '.join(sorted(emptied))}",
              flush=True)
        plans_ok -= emptied
    notices_ok = asked - {p for p, _ in notice_fail}
    awards_ok = asked - {p for p, _ in award_fail}
    _write_tables(proc_dir, prep, notices, awards, plans_ok, notices_ok, awards_ok)
    log.write()
    # With --skip-plans the plan rows are kept as they were, which is not a failed fetch:
    # the status covers only what this run asked for. A project with a plan PDF that could not be
    # downloaded is not fully fetched: its rows are written, and it is fetched again on the schedule of
    # every failed fetch (RETRY_NOTE), so the PDF is asked for again.
    done = fully_fetched(asked, plans_ok, notices_ok, awards_ok, pdf_report, args.skip_plans)
    write_fetch_status(args.data, "procurement", sorted(done), sorted(asked - done))

    report = where(args.data, "reports", "fetch_procurement.txt")
    write_report(report, projects=projects, prep=prep, package_rows=package_rows,
                 notices=notices, awards=awards, seen_hash=seen_hash,
                 section_columns=section_columns, no_estimated_column=no_estimated_column,
                 wrap_seams_total=wrap_seams_total, free_chars=free_chars,
                 bundle_docs=bundle_docs, no_plan=no_plan, empty_docs=empty_docs,
                 emptied=emptied, listing_fail=listing_fail, pdf_report=pdf_report,
                 plan_fail=plan_fail, notice_fail=notice_fail, award_fail=award_fail)

    print(f"plan PDFs: {pdf_report['fetched']} downloaded, {pdf_report['cached']} on disk, "
          f"{len(pdf_report['failed'])} failed (logged, skipped), "
          f"{len(pdf_report['not_referenced'])} not referenced by the cleaned packages")
    print(f"\nplan documents: {len(seen_hash)}  packages: {len(prep):,}  "
          f"notices: {len(notices):,}  awards: {len(awards):,}")
    print(f"wrote {proc_dir}/{{packages_raw,notices_raw,awards_raw}}.csv")
    print(f"wrote {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
