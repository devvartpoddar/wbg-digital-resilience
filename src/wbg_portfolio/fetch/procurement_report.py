"""The run report of the procurement fetch: counts, the parser's column variants and every
failure list (data/reports/fetch_procurement.txt)."""
import os


def write_report(report, *, projects, prep, package_rows, notices, awards, seen_hash,
                 section_columns, no_estimated_column, wrap_seams_total, free_chars,
                 bundle_docs, no_plan, empty_docs, emptied, listing_fail, pdf_report,
                 plan_fail, notice_fail, award_fail):
    """Write the run report. It holds no time of the run, so a rerun on unchanged input writes
    the same file."""
    distinct_versions = len({(r["project_id"], r["plan_version"]) for r in prep})
    distinct_hashes = len({r["content_sha256"] for r in prep})
    by_project = {}
    for r in prep:
        by_project.setdefault(r["project_id"], set()).add(r["plan_version"])

    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"projects included {len(projects)}\n")
        fh.write(f"projects with plans {len(by_project)}\n")
        fh.write(f"plan documents fetched/cached: {len(seen_hash)} "
                 f"(distinct content hashes {distinct_hashes})\n")
        fh.write(f"package rows (one per plan version x package): {len(prep):,}\n")
        fh.write(f"distinct (project, plan document) pairs: {distinct_versions:,}\n")
        fh.write(f"notices rows: {len(notices):,}\n")
        fh.write(f"awards rows: {len(awards):,}\n")

        # Which columns each STEP section printed, and in how many rows.
        fh.write("\ncolumns found per STEP section (rows read with that set)\n")
        for section in ("WORKS", "GOODS", "NON CONSULTING SERVICES",
                        "CONSULTING FIRMS", "INDIVIDUAL CONSULTANTS"):
            variants = [(cols, n) for (sec, cols), n in section_columns.items()
                        if sec == section]
            total = sum(n for _, n in variants)
            fh.write(f"  {section}  ({total:,} rows)\n")
            for cols, n in sorted(variants, key=lambda v: -v[1])[:4]:
                shown = cols.replace("|", ", ") or "(none read)"
                fh.write(f"      {n:>7,}  {shown}\n")
        # Counted from the parser's own decision, not the column list above.
        fh.write(f"  rows from a table printing NO Estimated Amount column: "
                 f"{no_estimated_column:,} "
                 f"({100 * no_estimated_column / max(1, len(prep)):.1f}%) - "
                 f"their estimated_amount is left blank, never filled from the "
                 f"actual\n")
        fh.write(f"cell fragments glued (no space inserted, never guessed): "
         f"{wrap_seams_total:,}\n")
        fh.write(f"preamble characters outside the plan tables: {sum(free_chars):,}\n")
        cut = [d for d, k in bundle_docs if k == "cut"]
        lost = [d for d, k in bundle_docs if k == "not_found"]
        fh.write(f"bundled renditions cut to this project's plan ({len(cut)}): "
                 f"{', '.join(cut)}\n")
        fh.write(f"bundled renditions not naming this project, not parsed "
                 f"({len(lost)}): {', '.join(lost)}\n")
        fh.write(f"projects returning no procurement plan ({len(no_plan)}): "
                 f"{', '.join(no_plan)}\n")
        parsed_pids = {r["project_id"] for r in package_rows}
        zero_rows = sorted({p["project_id"] for p in projects}
                           - parsed_pids - set(no_plan))
        fh.write(f"projects whose parse yielded no package row ({len(zero_rows)}): "
                 f"{', '.join(zero_rows)}\n")
        # The per-DOCUMENT view, which the project-level line above hides: a project with
        # one readable plan and four unreadable ones looks fine.
        failed = [(d, p) for d, p, looks in empty_docs if looks]
        fh.write(f"renditions that parsed to zero package rows ({len(empty_docs)}): "
                 f"{len(empty_docs) - len(failed)} carry no reference-shaped token "
                 f"anywhere (an empty package table - not a failure), "
                 f"{len(failed)} carry one (a real parse failure)\n")
        for n, (did, pid) in enumerate(failed):
            fh.write(f"{did}/{pid}{chr(10) if n % 4 == 3 else '  '}")
        if failed:
            fh.write("\n")
        fh.write(f"projects with a plan re-read to no package row, earlier rows kept ({len(emptied)}): "
                 f"{', '.join(sorted(emptied))}\n")
        fh.write(f"plan listing failures ({len(listing_fail)}):\n")
        for pid, exc in listing_fail:
            fh.write(f"  {pid}\t{exc}\n")
        fh.write(f"plan PDFs: {pdf_report['fetched']} downloaded, {pdf_report['cached']} already on "
                 f"disk, {len(pdf_report['no_pdf'])} plans list no PDF address, "
                 f"{len(pdf_report['failed'])} could not be fetched (skipped; the text rendition "
                 f"is read alone)\n")
        fh.write(f"plan PDFs skipped: {len(pdf_report['not_referenced'])} listed plans are not a "
                 f"plan document the cleaned packages draw on (their PDFs are not downloaded; "
                 f"--all-plan-pdfs downloads every one)\n")
        for pid, did, exc in pdf_report["failed"]:
            fh.write(f"  {pid}\t{did}\t{exc}\n")
        fh.write(f"plan fetch failures ({len(plan_fail)}):\n")
        for pid, did, exc in plan_fail:
            fh.write(f"  {pid}\t{did}\t{exc}\n")
        fh.write(f"notice failures ({len(notice_fail)}):\n")
        for pid, exc in notice_fail:
            fh.write(f"  {pid}\t{exc}\n")
        fh.write(f"award failures ({len(award_fail)}):\n")
        for pid, exc in award_fail:
            fh.write(f"  {pid}\t{exc}\n")
