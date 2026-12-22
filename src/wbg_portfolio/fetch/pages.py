"""What a page of a paged World Bank listing must be before its records are used: JSON and not
an HTML page, carrying the fields the reader expects, and whether it was the last page.
Pure functions: no request is made here (fetch/listing.py and fetch/documents.py ask)."""
from wbg_portfolio.shared import control_panel

PAGE = int(control_panel.require("fetch.records_page"))         # records per page, notices and awards
OFFSET_CAP = int(control_panel.require("fetch.offset_cap"))     # a listing stops past this offset

# The first listing that gave no total is named, so an interface that stopped giving one is
# seen; naming every one would print a line per project.
_no_total_named = []


def page_total(response):
    """The interface's own record count of a listing, or None when it gave none."""
    try:
        return int(response.get("total"))
    except (TypeError, ValueError):
        return None


def last_page(batch, records, response, offset, cap=OFFSET_CAP, page=PAGE, what=""):
    """Whether a paged listing is done: its own total is reached when it gives
    one, else a page came back empty or short."""
    total = page_total(response)
    if total is not None:
        return len(records) >= total or not batch or offset > cap
    if what and not _no_total_named:
        _no_total_named.append(what)
        print(f"note: the interface gave no total for {what}; its end is taken from a short "
              f"page (later listings without a total are not named)", flush=True)
    return len(batch) < page or offset > cap


def document_records(response):
    """The records of a documents-interface page (its 'facets' entry is not one)."""
    return [v for k, v in (response.get("documents") or {}).items() if k != "facets"]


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
