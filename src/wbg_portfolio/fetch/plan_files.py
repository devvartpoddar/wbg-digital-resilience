"""Fetch the cohort's procurement plans: list each project's plans, download the text rendition
and the PDF of each, and parse the renditions into package rows (fetch/plan_rows.py).

Every plan version is kept and content-hashed; a stored file is not fetched again and
--refresh keeps an earlier, different copy beside the new one (fetch/stored_files.py)."""
import os, time
from concurrent.futures import ThreadPoolExecutor, as_completed

from wbg_portfolio.fetch import plan_rows
from wbg_portfolio.fetch.documents import complete_pdf
from wbg_portfolio.shared.http import get
from wbg_portfolio.fetch.listing import PLAN_PAGE, RETRY_NOTE, WDS, fetch_pages
from wbg_portfolio.fetch.pages import refuse_page
from wbg_portfolio.fetch.stored_files import store_keeping_old
from wbg_portfolio.shared import control_panel, long_steps
from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.shared.files import read_csv, sha_text
from wbg_portfolio.shared.paths import where

PLAN_DOCTY = "Procurement Plan"
PLAN_LIST_KEYS = ("id", "display_title")


def _documents(j):
    """The records of a documents-interface page (its 'facets' entry is not one)."""
    return [v for k, v in (j.get("documents") or {}).items() if k != "facets"]


# --------------------------------------------------------------- plan listing

def list_plans(project_id, log, delay):
    """One project's plan listing: [{doc_id, title, disclosure_date, lang, txturl, pdfurl}]."""
    recs, _ = fetch_pages(WDS, {"projectid": project_id, "docty": PLAN_DOCTY,
                                "fl": "id,docty,display_title,disclosure_date,txturl,pdfurl,lang,projectid"},
                          _documents, what=f"plan listing {project_id}", expected=PLAN_LIST_KEYS,
                          page=PLAN_PAGE, delay=delay, timeout=control_panel.require("fetch.list_timeout_seconds"), log=log,
                          source="documents")
    docs = []
    for val in recs:
        did = str(val.get("id") or "").strip()
        if not did:
            continue
        # The documents interface returns the identifier with a D prefix on some routes and
        # without it on others.
        did = did[1:] if did.startswith("D") and did[1:].isdigit() else did
        docs.append({
            "doc_id": did,
            "title": (val.get("display_title") or "").replace("\xa0", " ").strip(),
            "disclosure_date": (val.get("disclosure_date") or "")[:10],
            "lang": val.get("lang") or "",
            "txturl": val.get("txturl") or "",
            "pdfurl": val.get("pdfurl") or "",
        })
    time.sleep(delay)
    return docs


def collect_plans(projects, data, log, refresh, delay, workers, previous=None,
                  referenced=None):
    """List every project's plans, download the renditions, then parse them."""
    previous = previous or {}
    raw_dir = where(data, "plans")
    os.makedirs(raw_dir, exist_ok=True)
    listing_failures, no_plan, tasks = [], [], []
    total = len(projects)
    for n, proj in enumerate(projects, 1):
        pid = proj["project_id"]
        try:
            docs = list_plans(pid, log, delay)
        except Exception as exc:                       # noqa: BLE001
            listing_failures.append((pid, str(exc)))
            print(f"[{n}/{total}] {pid} plan listing failed: {exc}", flush=True)
            continue
        docs = [d for d in docs if d["txturl"]]
        if not docs:
            no_plan.append(pid)
            continue
        for d in docs:
            tasks.append((pid, d))
        print(f"[{n}/{total}] {pid}: {len(docs)} plans listed, "
              f"{len(tasks)} renditions to have", flush=True)

    pdf_report = fetch_plan_pdfs(tasks, data, log, refresh, delay, workers,
                                 referenced=referenced)
    rows, fetch_failures, free_text_chars, bundle_docs = [], [], [], []
    empty_docs = []
    blobs, stamps = {}, {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(_fetch_plan_file, os.path.join(raw_dir, f"{d['doc_id']}.txt"),
                        d["txturl"], refresh, delay): (pid, d)
            for pid, d in tasks
        }
        done = 0
        for fut in as_completed(futures):
            pid, d = futures[fut]
            done += 1
            try:
                blob, stamp = fut.result()
                blobs[(pid, d["doc_id"])] = blob
                stamps[d["doc_id"]] = stamp
            except Exception as exc:                   # noqa: BLE001
                fetch_failures.append((pid, d["doc_id"], str(exc)))
            if done % 200 == 0:
                print(f"  downloaded {done}/{len(tasks)} renditions", flush=True)

    n_blobs = 0
    for pid, d in sorted(tasks, key=lambda t: (t[0], t[1]["doc_id"])):
        # Dropped as it is parsed: the renditions of a few hundred projects together are
        # several gigabytes, and the parsed rows are all that is kept.
        blob = blobs.pop((pid, d["doc_id"]), None)
        if blob is None:
            continue
        n_blobs += 1
        text = blob.decode("utf-8", errors="replace")
        text, kind = plan_rows.segment_for_project(text, pid)
        if kind != "single":
            bundle_docs.append((d["doc_id"], kind))
        if kind == "not_found":
            # A bundle that does not name this project: kept on disk, counted, and not
            # parsed, so no other operation's packages land here.
            continue
        sha = sha_text(blob)
        old_sha, old_at = previous.get(d["doc_id"], ("", ""))
        meta = {
            "project_id": pid, "doc_id": d["doc_id"],
            "disclosure_date": d["disclosure_date"],
            "content_sha256": sha,
            "fetched_at": (old_at if old_sha == sha and old_at else
                           stamps.get(d["doc_id"]) or utc_stamp()),
        }
        parsed, free = plan_rows.parse_plan_text(text, meta)
        free_text_chars.append(sum(len(x) for x in free))
        if not parsed:
            # Parsed to nothing: an empty package table (no reference-shaped token
            # anywhere) or a parse failure; the report counts them apart.
            empty_docs.append((d["doc_id"], pid,
                               bool(plan_rows.PLAN_REF_SHAPE.search(text))))
        for r in parsed:
            # Position in the plan, not the reference: a plan can list two packages under
            # one generic reference ('CS-INDV').
            r["package_version_id"] = f"{d['doc_id']}:{r['record_index']:05d}"
            rows.append(r)

    print(f"  parsed {len(rows):,} package rows from {n_blobs:,} renditions",
          flush=True)
    return (rows, listing_failures, no_plan, fetch_failures, free_text_chars,
            bundle_docs, empty_docs, pdf_report)


def _fetch_plan_pdf(path, url, refresh, delay):
    """(sha256, True) of a plan PDF downloaded now, ("", False) when the file was already on
    disk. Only a whole PDF is stored (fetch.complete_pdf): a throttled interface answers an
    HTML page with status 200, a cut connection truncates."""
    if os.path.exists(path) and not refresh:
        return "", False
    blob = get(url, timeout=control_panel.require("fetch.plan_pdf_timeout_seconds")).content
    if not complete_pdf(blob):
        raise RuntimeError(f"plan PDF {os.path.basename(path)}: not a whole PDF "
                           f"({len(blob)} bytes), not stored")
    store_keeping_old(path, blob)
    time.sleep(delay)
    return sha_text(blob), True


def fetch_plan_pdfs(tasks, data, log, refresh, delay, workers, referenced=None):
    """Download the PDF beside each plan rendition (same document id), data/raw/plan_pdf/
    <doc id>.pdf. A plan with no PDF address or whose PDF cannot be fetched is listed and
    skipped: the pipeline reads its text rendition alone, as before. Returns
    {"fetched": n, "cached": n, "no_pdf": [doc ids], "failed": [(project, doc, why)],
     "not_referenced": [doc ids]}.

    `referenced` is the set of plan document ids the cleaned packages table draws on
    (referenced_plan_docs). Only those plans' PDFs are downloaded: a plan version the
    published table never reads can fill nothing, and the corpus lists about thirteen
    thousand renditions against a few hundred referenced documents. None (the default)
    downloads every plan that has a PDF address."""
    out = {"fetched": 0, "cached": 0, "no_pdf": [], "failed": [], "not_referenced": []}
    pdf_dir = where(data, "plan_pdf")
    jobs = []
    for pid, d in tasks:
        if not d.get("pdfurl"):
            out["no_pdf"].append(d["doc_id"])
        elif referenced is not None and d["doc_id"] not in referenced:
            out["not_referenced"].append(d["doc_id"])
        else:
            jobs.append((pid, d))
    if not jobs:
        return out
    os.makedirs(pdf_dir, exist_ok=True)
    progress = long_steps.Progress("  plan PDFs", len(jobs), retry=RETRY_NOTE)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(_fetch_plan_pdf, os.path.join(pdf_dir, f"{d['doc_id']}.pdf"),
                               d["pdfurl"], refresh, delay): (pid, d) for pid, d in jobs}
        for fut in as_completed(futures):
            pid, d = futures[fut]
            try:
                sha, new = fut.result()
            except Exception as exc:                   # noqa: BLE001
                out["failed"].append((pid, d["doc_id"], str(exc)[:200]))
                progress.skip(d["doc_id"], f"not downloaded: {str(exc)[:100]}")
                continue
            progress.step(f"{out['fetched'] + new} downloaded, {out['cached'] + (not new)} on disk")
            if new:
                out["fetched"] += 1
                log.record("plan_pdf", d["pdfurl"], f"doc={d['doc_id']}", 1, sha)
            else:
                out["cached"] += 1
    progress.end()
    out["no_pdf"].sort()
    out["failed"].sort()
    out["not_referenced"].sort()
    return out


def fully_fetched(asked, plans_ok, notices_ok, awards_ok, pdf_report, skip_plans=False):
    """The projects a fetch read in full: their plans (unless skipped), notices and awards, and every
    plan PDF they reference. A failed PDF download leaves its project not fully fetched, so it is fetched
    again on the schedule of every failed fetch (RETRY_NOTE)."""
    pdf_failed = {f[0] for f in pdf_report["failed"]}
    return ((set(asked) if skip_plans else set(plans_ok)) & set(notices_ok) & set(awards_ok)) - pdf_failed


def referenced_plan_docs(data):
    """The plan document ids the cleaned packages table draws on: the distinct plan_version
    values of data/procurement/packages.csv (one row per package, its newest plan version).

    A plan version the published table never reads can fill nothing, so its PDF is not worth
    downloading or parsing. The set comes from the last clean, which is a step behind the
    plan listing being fetched; a run therefore downloads the referenced plans' PDFs and the
    next run (after the clean has written the new packages.csv) picks up the documents a new
    plan version brought in. Empty when the table has not been cleaned yet."""
    path = os.path.join(where(data, "procurement"), "packages.csv")
    if not os.path.exists(path):
        return set()
    return {r["plan_version"] for r in read_csv(path) if r.get("plan_version")}


def _fetch_plan_file(path, url, refresh, delay):
    """(bytes, fetched_at) of a plan rendition; fetched_at is blank when the
    file was already on disk."""
    if os.path.exists(path) and not refresh:
        with open(path, "rb") as fh:
            return fh.read(), ""
    stamp = utc_stamp()
    blob = get(url, timeout=control_panel.require("fetch.file_timeout_seconds")).content
    refuse_page(blob, f"plan rendition {os.path.basename(path)}")
    store_keeping_old(path, blob)
    time.sleep(delay)
    return blob, stamp
