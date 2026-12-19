#!/usr/bin/env python3
"""Fetch the cohort's appraisal documents (PDFs).

Reads  inputs/config/cohort.csv (included=true rows)
Writes data/raw/pdf/{doc_id}.pdf, data/raw/documents.csv (one row per document),
       data/reports/fetch.txt, data/reports/fetch_status/appraisal.json

Resumable: a PDF already on disk is not fetched again.
"""
import argparse, os, re, sys, time
import urllib.parse

from wbg_portfolio.fetch.pages import check_keys, json_body, last_page
from wbg_portfolio.shared import control_panel, http  # noqa: E402
from wbg_portfolio.shared.files import read_csv, sha_text, write_atomic, write_csv
from wbg_portfolio.shared.cohort import included_rows
from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.shared.paths import cohort_path, data_root, where, write_fetch_status  # noqa: E402
WDS = control_panel.require("fetch.documents_url")
WDS_PAGE = int(control_panel.require("fetch.documents_page"))      # documents per page of one type for one project

# The appraisal document of an investment operation, and of its additional financings.
DOC_TYPES = ("Project Appraisal Document", "Project Paper")

# One row per document, not per project-document pair.
DOC_COLS = ["doc_id", "project_ids", "doc_type", "doc_kind", "title",
            "disclosure_date", "lang", "fetched_at", "pdf_url", "pdf_bytes", "pdf_sha256",
            "owner_unit"]


def appraisal_kind(doc_type, title):
    """docty='Project Paper' conflates two different things: the appraisal of an
    additional financing, and a restructuring paper that merely records changes.
    Only the first is an appraisal document. Keep both, label them, decide later."""
    if doc_type == "Project Appraisal Document":
        return "pad"
    low = (title or "").lower()
    if "additional financ" in low:
        return "additional_financing"
    if "restructur" in low:
        return "restructuring"
    return "project_paper_other"


REDIRECTS = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 5
# A PDF is whole when it opens with %PDF and its %%EOF marker sits in this many final bytes
# (an incremental update or trailing newline can follow it).
PDF_TAIL = 2048


def get(url, *, timeout, tries=http.FETCH_TRIES):
    """GET through http.request (the retry policy of shared/http.py), following redirects here so an http://
    Location is upgraded to https: the proxy refuses plain http and answers
    with a 403 page that would be stored as the document."""
    for _ in range(MAX_REDIRECTS):
        r = http.request("GET", url, timeout=timeout, tries=tries, retry=http.FETCH_RETRY,
                        headers=http.FETCH_HEADERS, allow_redirects=False)
        if r.status_code not in REDIRECTS:
            return r
        url = urllib.parse.urljoin(url, r.headers.get("location", ""))
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
    raise http.Transport(f"too many redirects from {url}")


def complete_pdf(blob):
    """Whether a body is a whole PDF: the %PDF header and %%EOF near the end."""
    return blob.startswith(b"%PDF") and b"%%EOF" in blob[-PDF_TAIL:]


def list_docs(project_id, doc_type):
    """Every document of one type for one project, page after page until the interface's own total
    is reached (fetch/pages.py: the same checks and offset cap as every paged listing). A listing
    shorter than that total raises: a project must not be marked fetched with documents (its PAD
    among them) lost."""
    what = f"{project_id} {doc_type}"
    out, offset = [], 0
    while True:
        q = urllib.parse.urlencode({
            "format": "json", "rows": str(WDS_PAGE), "os": str(offset), "projectid": project_id,
            "docty": doc_type, "fl": "id,docty,display_title,disclosure_date,pdfurl,lang,owner"})
        r = get(f"{WDS}?{q}", timeout=control_panel.require("fetch.documents_list_timeout_seconds"))
        data = json_body(r, what)
        batch = [v for k, v in (data.get("documents") or {}).items() if k != "facets"]
        check_keys(batch, ("id", "display_title"), what)
        for val in batch:
            out.append({
                "doc_id": str(val.get("id") or "").strip(),
                "doc_type": doc_type,
                "title": (val.get("display_title") or "").replace("\xa0", " ").strip(),
                "disclosure_date": (val.get("disclosure_date") or "")[:10],
                "lang": val.get("lang") or "",
                "pdfurl": val.get("pdfurl") or "",
                "owner_unit": " ".join((val.get("owner") or "").split()),
            })
        offset += WDS_PAGE
        if last_page(batch, out, data, offset, page=WDS_PAGE, what=what):
            break
    try:
        total = int(data.get("total"))
    except (TypeError, ValueError):
        total = None
    if total is not None and len(out) < total:
        raise RuntimeError(f"{what}: {len(out)} of {total} documents returned; "
                           f"a truncated list is not used")
    return [d for d in out if d["doc_id"]]


def fetch_pdf(doc, pdf_dir, counts, notes, pid, delay):
    """(bytes, fetched_at) of the PDF behind a document, cached on disk;
    fetched_at is the time of this download, blank for a cached file.
    (None, "") when it cannot be had: prepare/paragraphs.py reads the PDF only."""
    dest = os.path.join(pdf_dir, f"{doc['doc_id']}.pdf")
    if os.path.exists(dest):
        counts["pdf_cached"] += 1
        with open(dest, "rb") as fh:
            return fh.read(), ""
    if not doc.get("pdfurl"):
        counts["pdf_missing"] += 1
        # A fact the interface publishes, not a failed fetch: listed in the report, and not
        # retried each day (which a FAILED note would do).
        notes.append(f"{pid}\t{doc['doc_id']}\tno pdfurl published")
        return None, ""
    try:
        stamp = utc_stamp()
        blob = get(doc["pdfurl"], timeout=control_panel.require("fetch.file_timeout_seconds")).content
    except Exception as exc:
        counts["pdf_missing"] += 1
        notes.append(f"{pid}\t{doc['doc_id']}\tPDF FETCH FAILED\t{exc}")
        return None, ""
    if not complete_pdf(blob):
        # A throttled interface answers with an HTML page and status 200, and a cut
        # connection leaves a truncated file: a failed download, tried again on the next
        # run, not a fact about the document.
        counts["pdf_missing"] += 1
        notes.append(f"{pid}\t{doc['doc_id']}\tPDF FETCH FAILED\t"
                     f"pdfurl did not return a whole PDF ({len(blob)} bytes)")
        return None, ""
    write_atomic(dest, blob)
    counts["pdf_fetched"] += 1
    time.sleep(delay)
    return blob, stamp


def _keep_earlier(previous, listed, by_doc, pdf_dir, counts):
    """Carry into by_doc the documents an earlier run recorded for projects this run did not
    list, so a partial run never shrinks the corpus."""
    for old in previous.values():
        kept = {p for p in old["project_ids"].split("|") if p and p not in listed}
        if not kept and old["doc_id"] not in by_doc and \
                os.path.exists(os.path.join(pdf_dir, f"{old['doc_id']}.pdf")):
            # Listed, but the listing omits a document whose PDF is on disk: a shorter
            # (paged or throttled) listing must not shrink the corpus.
            kept = {p for p in old["project_ids"].split("|") if p}
            counts["kept_not_relisted"] = counts.get("kept_not_relisted", 0) + 1
        if not kept:
            continue
        if old["doc_id"] in by_doc:
            by_doc[old["doc_id"]]["_projects"] |= kept
        else:
            row = {c: old.get(c, "") for c in DOC_COLS if c != "project_ids"}
            by_doc[old["doc_id"]] = dict(row, _projects=kept)
            counts["kept_from_earlier_run"] = counts.get("kept_from_earlier_run", 0) + 1


def _write_report(report, projects, rows, seen, missing, counts, notes):
    """Write the fetch report: counts, documents by kind, silent projects and every note."""
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"projects in cohort (included): {len(projects)}\n")
        fh.write(f"projects with >=1 document:    {len(seen)}\n")
        fh.write(f"documents written:             {len(rows)}\n")
        for k, v in counts.items():
            fh.write(f"  {k}: {v}\n")
        kinds = {}
        for r in rows:
            kinds[r["doc_kind"]] = kinds.get(r["doc_kind"], 0) + 1
        fh.write("by kind:\n")
        for k in sorted(kinds):
            fh.write(f"  {k}: {kinds[k]}\n")
        fh.write(f"\nprojects yielding nothing ({len(missing)}):\n")
        for p in missing:
            fh.write(f"  {p}\n")
        fh.write("\nnotes:\n")
        for line in notes:
            fh.write(f"  {line}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", default=cohort_path())
    ap.add_argument("--out", default=data_root())
    ap.add_argument("--limit", type=int, default=0, help="first N projects only (for a smoke run)")
    ap.add_argument("--projects", default="",
                    help="comma-separated project ids: fetch only these; the rest keep "
                         "what earlier runs recorded")
    ap.add_argument("--delay", type=float, default=control_panel.require("fetch.documents_delay_seconds"),
                    help="seconds between requests")
    ap.add_argument("--workers", type=int, default=control_panel.require("fetch.documents_workers"),
                    help="projects fetched at once")
    args = ap.parse_args()

    projects = included_rows(args.cohort)
    if args.projects:
        wanted = {p.strip() for p in args.projects.split(",") if p.strip()}
        projects = [p for p in projects if p["project_id"] in wanted]
    if args.limit:
        projects = projects[:args.limit]
    print(f"cohort: {len(projects)} projects included", flush=True)

    by_doc, notes, listed = {}, [], set()
    counts = {"no_docs": 0, "error": 0, "pdf_fetched": 0, "pdf_cached": 0,
              "pdf_missing": 0}
    pdf_dir = where(args.out, "pdf")
    os.makedirs(pdf_dir, exist_ok=True)

    def one(proj):
        """List and download one project's documents. Returns (pid, listed,
        [(doc, blob or None)], counts, notes): its own tallies, merged on
        the main thread, so four projects can run at once."""
        pid = proj["project_id"]
        c = {"no_docs": 0, "error": 0, "pdf_fetched": 0, "pdf_cached": 0, "pdf_missing": 0}
        nts, got = [], []
        try:
            docs = []
            for dt in DOC_TYPES:
                docs += list_docs(pid, dt)
                time.sleep(args.delay)
        except Exception as exc:
            c["error"] += 1
            nts.append(f"{pid}\tLISTING FAILED\t{exc}")
            return pid, False, got, c, nts
        if not docs:
            c["no_docs"] += 1
            nts.append(f"{pid}\tno appraisal documents returned")
        for doc in docs:
            got.append((doc, *fetch_pdf(doc, pdf_dir, c, nts, pid, args.delay)))
        return pid, True, got, c, nts

    docs_csv = where(args.out, "documents")
    previous = {r["doc_id"]: r for r in read_csv(docs_csv)}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = pool.map(one, projects)
        for n, (pid, ok, got, c, nts) in enumerate(results, 1):
            for k, v in c.items():
                counts[k] += v
            notes.extend(nts)
            if not ok:
                print(f"[{n}/{len(projects)}] {pid} listing failed", flush=True)
                continue
            listed.add(pid)
            for doc, pdf_blob, stamp in got:
                if doc["doc_id"] in by_doc:
                    by_doc[doc["doc_id"]]["_projects"].add(pid)
                    continue
                if not pdf_blob:
                    continue
                sha = sha_text(pdf_blob)
                # An unchanged PDF keeps the time it was first fetched, so a re-listing
                # leaves documents.csv as it was.
                old = previous.get(doc["doc_id"], {})
                if old.get("pdf_sha256") == sha and old.get("fetched_at"):
                    stamp = old["fetched_at"]
                by_doc[doc["doc_id"]] = {
                    "_projects": {pid},
                    "doc_id": doc["doc_id"], "doc_type": doc["doc_type"],
                    "doc_kind": appraisal_kind(doc["doc_type"], doc["title"]),
                    "title": doc["title"], "disclosure_date": doc["disclosure_date"],
                    "lang": doc["lang"],
                    "fetched_at": stamp or utc_stamp(),
                    # The interface gives some addresses as http; the same address serves
                    # https, which a browser will open.
                    "pdf_url": re.sub(r"^http://", "https://", doc["pdfurl"]),
                    "pdf_bytes": len(pdf_blob),
                    "pdf_sha256": sha,
                    "owner_unit": doc["owner_unit"],
                }
            if n % 10 == 0:
                print(f"  ...{n}/{len(projects)} projects, {len(by_doc)} documents", flush=True)

    _keep_earlier(previous, listed, by_doc, pdf_dir, counts)
    rows = []
    for did in sorted(by_doc):
        row = dict(by_doc[did])
        row["project_ids"] = "|".join(sorted(row.pop("_projects")))
        rows.append(row)
    rows.sort(key=lambda r: r["doc_id"])
    write_csv(docs_csv, DOC_COLS, rows)
    # A project whose listing or a PDF download failed is not counted as fetched: the next
    # run tries it again.
    asked = {p["project_id"] for p in projects}
    failed = {n.split("\t")[0] for n in notes if "FAILED" in n} & asked
    write_fetch_status(args.out, "appraisal", sorted(asked - failed), sorted(failed))

    seen = {p for r in rows for p in r["project_ids"].split("|")}
    missing = [p["project_id"] for p in projects if p["project_id"] not in seen]
    report = where(args.out, "reports", "fetch.txt")
    _write_report(report, projects, rows, seen, missing, counts, notes)

    print(f"\n{len(rows)} documents from {len(seen)}/{len(projects)} projects")
    print("  " + "  ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"wrote {docs_csv}")
    print(f"wrote {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
