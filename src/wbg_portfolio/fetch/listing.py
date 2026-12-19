"""Paged calls to the World Bank documents, notices and awards interfaces, and the log of every
call (data/raw/fetch_log.csv). The page checks are fetch/pages.py's."""
import time
import urllib.parse

from wbg_portfolio.shared.http import get
from wbg_portfolio.fetch.pages import PAGE, check_keys, json_body, last_page, page_total
from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.shared.files import read_csv, sha_text, write_csv

WDS = control_panel.require("fetch.documents_url")
NOTICES = control_panel.require("fetch.notices_url")
AWARDS = control_panel.require("fetch.awards_url")
PLAN_PAGE = int(control_panel.require("fetch.plans_page"))      # documents per page, plan listing
# When a fetch that failed is tried again (corpus_update.bring_up_to_date: a project not fully fetched is fetched again on
# the next day's run, or at once with --update), as a skipped item's line says it.
RETRY_NOTE = "the project is fetched again on the next day's run, or now with --update"

FETCH_LOG_COLS = ["fetch_id", "source", "endpoint", "query_params", "fetched_at",
                  "record_count", "response_sha256"]


class FetchLog:
    """Every interface call, keyed so a re-run updates rather than repeats."""

    def __init__(self, path):
        self.path = path
        self.rows = {r["fetch_id"]: r for r in read_csv(path)}

    def record(self, source, endpoint, params, record_count, response_sha256):
        fid = sha_text("|".join([source, endpoint, params]).encode())[:16]
        earlier = self.rows.get(fid)
        # The same answer as last time keeps its time, so a rerun on unchanged input writes
        # the same file.
        same = earlier and earlier["response_sha256"] == response_sha256 \
            and str(earlier["record_count"]) == str(record_count)
        self.rows[fid] = {
            "fetch_id": fid, "source": source, "endpoint": endpoint,
            "query_params": params,
            "fetched_at": earlier["fetched_at"] if same else utc_stamp(),
            "record_count": record_count, "response_sha256": response_sha256,
        }

    def write(self):
        write_csv(self.path, FETCH_LOG_COLS, [self.rows[k] for k in sorted(self.rows)])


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
        if last_page(batch, records, j, offset, page=page, what=what):
            break
        time.sleep(delay)
    total = page_total(j)
    if total is not None and len(records) < total:
        raise RuntimeError(f"{what}: {len(records)} of {total} records returned; "
                           f"a truncated list is not written")
    return records, total
