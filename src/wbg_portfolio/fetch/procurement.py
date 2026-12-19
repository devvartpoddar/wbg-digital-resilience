"""Fetch the cohort's procurement plans, notices and awards.

Reads  inputs/config/cohort.csv
Writes data/raw/{plans,notices,awards}/ (stored responses), data/raw/fetch_log.csv,
       data/procurement/{packages,notices,awards}_raw.csv,
       data/reports/fetch_procurement.txt

Every plan version is kept and content-hashed; a stored file is not fetched again
and --refresh keeps an earlier, different copy beside the new one. Plan renditions
are fixed-width text whose cells clip at the column edge; fetch/plan_rows.py reads
the STEP tables in them. Everything derived (codes, labels, language) is computed
in prepare/packages.py."""
import argparse, json, os, re, sys, time, urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from wbg_portfolio.fetch import plan_rows
from wbg_portfolio.fetch.documents import complete_pdf, get
from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.prepare.text_rules import fold_chars
from wbg_portfolio.shared import control_panel, files, long_steps
from wbg_portfolio.shared.cohort import included_rows
from wbg_portfolio.shared.dates import iso_date
from wbg_portfolio.shared.files import read_csv, sha_text, write_atomic, write_csv
from wbg_portfolio.shared.paths import cohort_path, data_root, where, write_fetch_status


WDS = control_panel.require("fetch.documents_url")
NOTICES = control_panel.require("fetch.notices_url")
AWARDS = control_panel.require("fetch.awards_url")
PLAN_DOCTY = "Procurement Plan"
PAGE = int(control_panel.require("fetch.records_page"))         # records per page, notices and awards
PLAN_PAGE = int(control_panel.require("fetch.plans_page"))      # documents per page, plan listing
OFFSET_CAP = int(control_panel.require("fetch.offset_cap"))     # a listing stops past this offset
# When a fetch that failed is tried again (pipeline.bring_up_to_date: a project not fully fetched is fetched again on
# the next day's run, or at once with --update), as a skipped item's line says it.
FETCH_RETRY = "the project is fetched again on the next day's run, or now with --update"


def last_page(batch, records, response, offset, cap=OFFSET_CAP, page=PAGE):
    """Whether a paged listing is done: its own total is reached when it gives
    one, else a page came back empty or short."""
    total = _total(response)
    if total is not None:
        return len(records) >= total or not batch or offset > cap
    return len(batch) < page or offset > cap


def _total(response):
    try:
        return int(response.get("total"))
    except (TypeError, ValueError):
        return None


def fetch_pages(url, params, items, *, what, expected=(), page=PAGE, delay=None, timeout=None,
                log=None, source=""):
    """(records, total) of a paged listing. `params` is the query without
    paging, `items(json)` the page's records; every page is checked for HTML,
    for JSON and for the `expected` keys, and recorded in `log`. Raises
    RuntimeError when fewer records came back than the interface's own total,
    so a truncated list is never written. delay and timeout not given are the panel's
    fetch.delay_seconds and fetch.records_timeout_seconds."""
    delay = control_panel.require("fetch.delay_seconds") if delay is None else delay
    timeout = timeout or control_panel.require("fetch.records_timeout_seconds")
    records, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"format": "json", "rows": str(page), "os": str(offset),
                                    **params})
        r = get(f"{url}?{q}", timeout=timeout)
        j = json_body(r, what)
        batch = items(j)
        check_keys(batch, expected, what)
        if log is not None:
            log.record(source, url, q, len(batch), sha_text(r.content))
        records.extend(batch)
        offset += page
        if last_page(batch, records, j, offset, page=page):
            break
        time.sleep(delay)
    total = _total(j)
    if total is not None and len(records) < total:
        raise RuntimeError(f"{what}: {len(records)} of {total} records returned; "
                           f"a truncated list is not written")
    return records, total


def _documents(j):
    """The records of a documents-interface page (its 'facets' entry is not one)."""
    return [v for k, v in (j.get("documents") or {}).items() if k != "facets"]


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
FETCH_LOG_COLS = ["fetch_id", "source", "endpoint", "query_params", "fetched_at",
                  "record_count", "response_sha256"]

# ------------------------------------------------------------------ utilities

class FetchLog:
    """Append every interface call, keyed so a re-run updates rather than repeats."""

    def __init__(self, path):
        self.path = path
        self.rows = {r["fetch_id"]: r for r in read_csv(path)}

    def record(self, source, endpoint, params, record_count, response_sha256):
        fid = sha_text("|".join([source, endpoint, params]).encode())[:16]
        self.rows[fid] = {
            "fetch_id": fid, "source": source, "endpoint": endpoint,
            "query_params": params, "fetched_at": utc_stamp(),
            "record_count": record_count, "response_sha256": response_sha256,
        }

    def write(self):
        write_csv(self.path, FETCH_LOG_COLS, [self.rows[k] for k in sorted(self.rows)])


# --------------------------------------------------------------- plan listing

def list_plans(project_id, log, delay):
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


# ---------------------------------------------------------------- main stages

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
    progress = long_steps.Progress("  plan PDFs", len(jobs), retry=FETCH_RETRY)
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
    again on the schedule of every failed fetch (FETCH_RETRY)."""
    pdf_failed = {f[0] for f in pdf_report["failed"]}
    return ((set(asked) if skip_plans else set(plans_ok)) & set(notices_ok) & set(awards_ok)) - pdf_failed


def projects_emptied(plans_ok, new_rows, packages_path):
    """The projects among plans_ok that have package rows on disk and none in new_rows: a plan
    that parses to nothing this time must not wipe what an earlier read found."""
    have = {r["project_id"] for r in new_rows}
    return {r["project_id"] for r in files.iter_csv(packages_path)} & (plans_ok - have)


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


def store_keeping_old(path, blob):
    """Write a fetched file. When one is already there with different bytes -
    a re-published plan, a changed interface response - the old one is kept
    beside it, named by its own checksum, never overwritten."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            old = fh.read()
        if old == blob:
            return
        stem, ext = os.path.splitext(path)
        keep = f"{stem}.{sha_text(old)[:12]}{ext}.old"
        if not os.path.exists(keep):
            os.replace(path, keep)
    write_atomic(path, blob)


def refuse_page(blob, what):
    """Raise when a body is empty or an HTML page: a throttled or failing
    interface answers 200 with one, and it must not be stored as data."""
    head = blob[:512].lstrip().lower()
    if not head:
        raise RuntimeError(f"{what}: empty body, not stored")
    if head.startswith((b"<!doctype html", b"<html")) or b"<html" in head:
        raise RuntimeError(f"{what}: an HTML page, not stored")


def json_body(r, what):
    """The parsed JSON of a response, refusing an empty body or HTML page."""
    refuse_page(r.content, what)
    try:
        return r.json()
    except ValueError:
        raise RuntimeError(f"{what}: response is not JSON") from None


def check_keys(records, expected, what):
    """Stop the run when the interface renamed a field: an expected key absent
    from every record of a non-empty page would otherwise be read as blank."""
    if not records:
        return
    for k in expected:
        if not any(isinstance(r, dict) and k in r for r in records):
            raise SystemExit(f"{what}: no record carries '{k}'; the interface's "
                             f"response changed, update the reader")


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


# Fields naming or reaching a person: the procurement contact on a notice and the Bank staff
# member on an award.
PERSONAL = {"contact_name", "contact_email", "contact_phone_no", "contact_address",
            "teammemfullname"}


# Keys every page of the interface's records carries; absent from a whole page, the
# interface changed (check_keys).
NOTICE_KEYS = ("id", "notice_type", "noticedate")
AWARD_KEYS = ("contr_id", "contr_desc", "contr_sgn_date")
PLAN_LIST_KEYS = ("id", "display_title")


def _without_personal(record):
    return {k: v for k, v in record.items() if k not in PERSONAL}


def _stored_records(path, refresh, delay, fetch):
    """One project's records: the stored response, or `fetch()`ed, stripped of
    personal fields and stored (an earlier, different copy is kept)."""
    if os.path.exists(path) and not refresh:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    records = [_without_personal(r) for r in fetch()[0]]
    store_keeping_old(path, json.dumps(records, ensure_ascii=False, sort_keys=True,
                                       indent=0).encode())
    time.sleep(delay)
    return records


def _collect(projects, data, folder, refresh, delay, fetch, to_row):
    """(rows, failures) over projects: each project's records, stored under
    data/<folder>/<project_id>.json, made rows by to_row(record, pid)."""
    raw_dir = where(data, folder)
    os.makedirs(raw_dir, exist_ok=True)
    rows, failures = [], []
    progress = long_steps.Progress(f"  {folder}", len(projects), retry=FETCH_RETRY)
    for proj in projects:
        pid = proj["project_id"]
        try:
            records = _stored_records(os.path.join(raw_dir, f"{pid}.json"), refresh, delay,
                                      lambda: fetch(pid))
        except Exception as exc:                       # noqa: BLE001
            failures.append((pid, str(exc)))
            progress.skip(pid, str(exc)[:100])
            continue
        rows.extend(to_row(rec, pid) for rec in records)
        progress.step(pid)
    progress.end()
    return rows, failures


def collect_notices(projects, data, log, refresh, delay):
    def fetch(pid):
        return fetch_pages(NOTICES, {"project_id": pid}, lambda j: j.get("procnotices") or [],
                           what=f"notices {pid}", expected=NOTICE_KEYS, delay=delay, log=log,
                           source="notices")
    return _collect(projects, data, "notices_json", refresh, delay, fetch, _notice_row)


def _notice_row(rec, pid):
    return {
        "notice_id": str(rec.get("id") or ""),
        "project_id": rec.get("project_id") or pid,
        "notice_type": rec.get("notice_type") or "",
        "notice_status": rec.get("notice_status") or "",
        "publication_date": iso_date(rec.get("noticedate")),
        "deadline_date": iso_date(rec.get("submission_deadline_date")),
        # The borrower reference the notice was issued under: the key that ties a notice to
        # its plan package and its award.
        "borrower_ref": (rec.get("bid_reference_no") or "").strip(),
        "description": _clean_space(rec.get("bid_description") or ""),
        "category_raw": rec.get("procurement_group") or "",
        "method_code": rec.get("procurement_method_code") or "",
        "method_raw": rec.get("procurement_method_name") or "",
        "country_name": rec.get("project_ctry_name") or "",
        "notice_lang": rec.get("notice_lang_name") or "",
    }


def collect_awards(projects, data, log, refresh, delay):
    def fetch(pid):
        return fetch_pages(AWARDS, {"projectid": pid}, lambda j: j.get("contract") or [],
                           what=f"awards {pid}", expected=AWARD_KEYS, delay=delay, log=log,
                           source="awards")
    return _collect(projects, data, "awards_json", refresh, delay, fetch, _award_row)


def _award_row(rec, pid):
    supp = rec.get("suppinfo") or []
    if isinstance(supp, dict):
        supp = [supp]
    supp = [s for s in supp if isinstance(s, dict)]
    names = [s.get("name") for s in supp if s.get("name")]
    countries = [c for c in (s.get("countryname") or s.get("countryshortname") for s in supp) if c]
    amounts = []
    for s in supp:
        try:
            amounts.append(float(s.get("supplier_contr_amount") or 0))
        except (TypeError, ValueError):
            pass
    return {
        "contract_id": str(rec.get("contr_id") or ""),
        "project_id": rec.get("projectid") or pid,
        "borrower_ref": (rec.get("contr_refnum") or "").strip(),
        "description": _clean_space(rec.get("contr_desc") or ""),
        "signed_date": iso_date(rec.get("contr_sgn_date")),
        "no_objection_date": iso_date(rec.get("contr_no_obj_dat")),
        "total_amount": _num(rec.get("total_contr_amnt")),
        "currency": "USD",
        "category_raw": rec.get("procurement_group") or "",
        "method_raw": (rec.get("procu_meth_text") or "").strip(),
        "review_type": (rec.get("rvw_type") or "").strip().lower(),
        "supplier_name": "|".join(dict.fromkeys(n for n in names if n)),
        "supplier_country": "|".join(dict.fromkeys(countries)),
        "supplier_amount": "" if not amounts else f"{sum(amounts):.2f}",
        "region": rec.get("regionname") or "",
        "sector": _join_sector(rec.get("sector")),
    }


def _clean_space(s):
    return re.sub(r"\s+", " ", fold_chars(s)).strip()


def _num(v):
    try:
        return f"{float(v):.2f}"
    except (TypeError, ValueError):
        return ""


def _join_sector(v):
    if isinstance(v, list):
        return "|".join(str(x) for x in v)
    return str(v or "")


# -------------------------------------------------------------------- the diff

def plan_pdfs_only(projects, args, log):
    """Download the plan PDFs the cleaned packages draw on, and nothing else. The run's second
    pass (pipeline.bring_up_to_date) uses it: the renditions were parsed and the tables written minutes before,
    and doing both again for the whole cohort holds several gigabytes for no change. A project
    whose PDF could not be downloaded is moved to the failed list of the fetch status, so it is
    fetched again on the schedule of every failed fetch."""
    import json
    referenced = None if args.all_plan_pdfs else referenced_plan_docs(args.data)
    tasks = []
    for proj in projects:
        pid = proj["project_id"]
        try:
            docs = list_plans(pid, log, args.delay)
        except Exception as exc:                       # noqa: BLE001
            print(f"{pid} plan listing failed: {exc}", flush=True)
            continue
        tasks.extend((pid, d) for d in docs if d["txturl"])
    report = fetch_plan_pdfs(tasks, args.data, log, args.refresh, args.delay, args.workers,
                             referenced=referenced)
    log.write()
    failed = {f[0] for f in report["failed"]}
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


def _write_report(report, *, t0, projects, prep, package_rows, notices, awards, seen_hash,
                  section_columns, no_estimated_column, wrap_seams_total, free_chars,
                  bundle_docs, no_plan, empty_docs, emptied, listing_fail, pdf_report,
                  plan_fail, notice_fail, award_fail):
    """Write the run report: counts, the parser's column variants, and every failure list."""
    distinct_versions = len({(r["project_id"], r["plan_version"]) for r in prep})
    distinct_hashes = len({r["content_sha256"] for r in prep})
    by_project = {}
    for r in prep:
        by_project.setdefault(r["project_id"], set()).add(r["plan_version"])

    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"run at            {utc_stamp()}   ({time.time() - t0:.0f}s)\n")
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
        fh.write(f"projects re-read to no package row, earlier rows kept ({len(emptied)}): "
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
    t0 = time.time()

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
    emptied = projects_emptied(plans_ok, package_rows, os.path.join(proc_dir, "packages_raw.csv"))
    if emptied:
        print(f"WARNING: {len(emptied)} project(s) re-read to NO package row, their earlier rows are "
              f"KEPT and they are fetched again ({FETCH_RETRY}): {', '.join(sorted(emptied))}",
              flush=True)
        plans_ok -= emptied
    notices_ok = asked - {p for p, _ in notice_fail}
    awards_ok = asked - {p for p, _ in award_fail}
    _write_tables(proc_dir, prep, notices, awards, plans_ok, notices_ok, awards_ok)
    log.write()
    # With --skip-plans the plan rows are kept as they were, which is not a failed fetch:
    # the status covers only what this run asked for. A project with a plan PDF that could not be
    # downloaded is not fully fetched: its rows are written, and it is fetched again on the schedule of
    # every failed fetch (FETCH_RETRY), so the PDF is asked for again.
    done = fully_fetched(asked, plans_ok, notices_ok, awards_ok, pdf_report, args.skip_plans)
    write_fetch_status(args.data, "procurement", sorted(done), sorted(asked - done))

    report = where(args.data, "reports", "fetch_procurement.txt")
    _write_report(report, t0=t0, projects=projects, prep=prep, package_rows=package_rows,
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
