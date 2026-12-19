"""Fetch the cohort's procurement notices and contract awards, one stored response per project
(data/raw/notices/, data/raw/awards/), and make a row of each record.
Personal fields are dropped before anything is stored."""
import json, os, re, time

from wbg_portfolio.fetch.listing import AWARDS, NOTICES, RETRY_NOTE, fetch_pages
from wbg_portfolio.fetch.stored_files import store_keeping_old
from wbg_portfolio.prepare.text_rules import fold_chars
from wbg_portfolio.shared import long_steps
from wbg_portfolio.shared.dates import iso_date
from wbg_portfolio.shared.paths import where

# Fields naming or reaching a person: the procurement contact on a notice and the Bank staff
# member on an award.
PERSONAL = {"contact_name", "contact_email", "contact_phone_no", "contact_address",
            "teammemfullname"}


# Keys every page of the interface's records carries; absent from a whole page, the
# interface changed (check_keys).
NOTICE_KEYS = ("id", "notice_type", "noticedate")
AWARD_KEYS = ("contr_id", "contr_desc", "contr_sgn_date")



def _without_personal(record):
    return {k: v for k, v in record.items() if k not in PERSONAL}


def _stored_records(path, refresh, delay, fetch):
    """One project's records: the stored response, or `fetch()`ed, stripped of
    personal fields and stored (an earlier, different copy is kept). A re-read that comes
    back empty where records are stored raises, and the stored response stays as it is."""
    stored = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            stored = json.load(fh)
        if not refresh:
            return stored
    records = [_without_personal(r) for r in fetch()[0]]
    if not records and stored:
        raise RuntimeError(f"re-read returned no records; the {len(stored)} stored are kept")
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
    progress = long_steps.Progress(f"  {folder}", len(projects), retry=RETRY_NOTE)
    for proj in projects:
        pid = proj["project_id"]
        try:
            records = _stored_records(os.path.join(raw_dir, f"{pid}.json"), refresh, delay,
                                      lambda pid=pid: fetch(pid))
        except Exception as exc:        # noqa: BLE001  one project that fails is noted and the rest go on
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
            # A supplier with no amount counts as 0 (written in docs/method/fetch.md).
            amounts.append(float(s.get("supplier_contr_amount") or 0))
        except (TypeError, ValueError):
            # One supplier's amount that cannot be read leaves the sum blank: a total of the
            # others would look complete.
            amounts = None
            break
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

