#!/usr/bin/env python3
"""Read the tables of a procurement plan PDF: reference, component and estimated amount.

The text rendition the Bank publishes (fetch/plan_table.py, fetch/plan_rows.py) loses the
table's column structure; the PDF keeps it. pdfplumber's table extraction reads the plan's
own Component and Estimated Amount columns on most plans. This module only reads; what to do
with the cells (fill what the text reading left blank, never overwrite) is
plan_pdf_merge.merge_plan_pdf. No model is called.

A table's header row is found by the text of its cells (variants in procurement_vocab.json,
"plan_pdf_headers"), whitespace and case ignored: the PDF breaks a heading mid-word at the
column edge ("Estimated Am / ount (US$)"). A table that continues on the next page repeats
no header, so the last header with the same number of columns is used.

Rows are cached in data/procurement/plan_pdf_rows.csv, keyed on each PDF's checksum and on
READER_VERSION, so a PDF is read once however often the stage runs, and read again when the
reading itself changes.
"""
import argparse
import glob
import os
import re
import sys
import unicodedata

from wbg_portfolio.shared import files
from wbg_portfolio.shared import long_steps
from wbg_portfolio.shared.paths import data_root, file_sha256, where
from wbg_portfolio.fetch.plan_table import VOCAB

HEADERS = VOCAB["plan_pdf_headers"]
SECTIONS = {re.sub(r"\W", "", s.lower()) for s in VOCAB["plan_sections"]}

# Set by hand: raise it whenever a change to the reading above (headers, references, amounts,
# what a row is) should make every cached plan be read again. The version is stored with each
# cached plan; a plan stored with none is taken to be of the current version, so adding the
# version re-reads nothing.
READER_VERSION = "plan-pdf-1"

ROW_COLS = ["doc_id", "pdf_sha256", "reader_version", "row_index", "page", "ref_printed",
            "ref_key", "component_cell", "amount", "unread"]

# A borrower reference followed by the slash that opens the description; read with every
# space removed, since a clipped cell breaks the reference anywhere ("GO-R / FQ"). Text the
# previous row's description left at the top of the cell sits before it; the first field is
# upper case, so the match starts at the reference's own first capital.
REF_IN_CELL = re.compile(r"([A-Z][A-Z0-9]*(?:[-–—]{1,2}[A-Za-z0-9.()]+){2,7})(?:/|$)")
AMOUNT = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
# A dot is a thousands separator, not a decimal point, in a figure whose every dot is followed
# by exactly three digits ('1.500', '12.500', '1.500.000'); '1.5', '12.50' and '0.500' keep a
# decimal point.
DOT_THOUSANDS = re.compile(r"[1-9]\d{0,2}(?:\.\d{3})+")


def _squeezed(text):
    """The cell with every space removed and case ignored: the form headings are compared in."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text or "")).lower()


def cell_text(text):
    """The cell on one line, its whitespace runs made single spaces."""
    return " ".join((text or "").split())


def ref_key(text):
    """The comparison key of a borrower reference: upper case, letters and digits only. The
    plan reader's normaliser (description_text.norm_ref) differs from it only in where a
    hyphen falls, which a clipped PDF cell moves."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def ref_in_cell(cell):
    """The borrower reference a first-column cell opens with (whitespace removed), or ''."""
    m = REF_IN_CELL.search(re.sub(r"\s+", "", cell or ""))
    return m.group(1) if m else ""


def parse_amount(cell):
    """'21,828.00' as '21828.00' (the form the text reading stores), or '' when the cell is
    not a plain number. A dot before exactly three digits is a thousands separator
    ('1.500' is 1500.00, DOT_THOUSANDS)."""
    s = re.sub(r"\s+", "", cell or "")
    if DOT_THOUSANDS.fullmatch(s):
        return f"{float(s.replace('.', '')):.2f}"
    if not AMOUNT.match(s):
        return ""
    try:
        return f"{float(s.replace(',', '')):.2f}"
    except ValueError:
        return ""


def header_map(row):
    """{'ref': i, 'component': j, 'amount': k} when the row is a table's heading row (its
    reference column is named), else None. A column the table lacks is not in the map."""
    cells = [_squeezed(c) for c in row]
    ref = next((i for i, c in enumerate(cells) if c and any(c.startswith(v) for v in HEADERS["reference"])), None)
    if ref is None:
        return None
    m = {"ref": ref}
    for key, field in (("component", "component"), ("amount", "amount")):
        i = next((i for i, c in enumerate(cells) if c and any(c.startswith(v) for v in HEADERS[field])), None)
        if i is not None:
            m[key] = i
    return m


def rows_from_tables(tables):
    """Rows of every table of a plan, in page order.

    tables: a list of (page, table), a table being a list of rows of cell strings (what
    pdfplumber's extract_tables returns). Returns (rows, unread): rows are dicts with
    ref_printed, ref_key, component_cell, amount and page; unread counts
    the data rows whose reference could not be read (they count against the plan in the
    merge's guard)."""
    maps, rows, unread = {}, [], 0
    for page, table in tables:
        for row in table or ():
            row = list(row or ())
            if not row:
                continue
            hm = header_map(row)
            if hm:
                maps[len(row)] = hm
                continue
            hm = maps.get(len(row))
            first = row[hm["ref"]] if hm and hm["ref"] < len(row) else None
            if not hm or not (first or "").strip():
                continue                          # no heading seen yet, or a sub-heading line
            if _squeezed(first) in SECTIONS:
                continue                          # the section's name row
            ref = ref_in_cell(first)
            if not ref:
                unread += 1
                continue

            def cell(k, row=row, hm=hm):
                return cell_text(row[hm[k]]) if k in hm and hm[k] < len(row) else ""
            rows.append({"ref_printed": ref, "ref_key": ref_key(ref), "page": page,
                         "component_cell": cell("component"),
                         "amount": parse_amount(cell("amount"))})
    return rows, unread


def read_pdf(path):
    """(rows, unread) of one plan PDF, with pdfplumber's default line detection."""
    import pdfplumber
    tables = []
    with pdfplumber.open(path) as pdf:
        for n, page in enumerate(pdf.pages, 1):
            for t in page.extract_tables():
                tables.append((n, t))
            # pdfplumber keeps everything it read off a page until told otherwise: about 13 MB a
            # page on a plan, so a 1,800-page plan would hold over 20 GB. Release each page.
            page.close()
    return rows_from_tables(tables)


def _cache_path(data):
    return where(data, "procurement", "plan_pdf_rows.csv")


def cache_rows(write):
    """The cache file's rows: one summary row per PDF (row_index -1, carrying the unread
    count), then that PDF's table rows."""
    flat = []
    for doc in sorted(write):
        d = write[doc]
        stamp = {"doc_id": doc, "pdf_sha256": d["sha"], "reader_version": d["version"]}
        flat.append(dict(stamp, row_index=-1, unread=d["unread"]))
        flat.extend(dict(r, **stamp) for r in d["rows"])
    return flat


def cache_kept(out, cache):
    """What the cache file holds: the documents this run read, plus the ones it was not
    asked for (which keep their rows)."""
    write = dict(out)
    for doc, d in cache.items():
        write.setdefault(doc, d)
    return write


def read_all(data, log=long_steps.say, only=None, read_new=True):
    """Rows of every plan PDF in the data folder, read once per PDF checksum.

    `only`, a set of plan document ids, restricts the read to those PDFs: a plan document no
    package draws on can fill nothing, and reading one costs about a second a page. A PDF left
    out keeps the cache rows it already has, and is read again when a later run asks for it.

    `read_new` False reads no PDF: the plans already in the cache are returned and the rest are
    counted and left for a later run (control panel plan_pdf.read_new: a bundled plan of several
    hundred pages takes ten minutes or more, and a cohort can list hundreds of them).

    Returns {doc_id: {"rows": [...], "unread": n, "sha": ..., "version": READER_VERSION}} for every PDF read; the
    cache file holds them and is rewritten as each plan is read, so a run that stops part way
    through (reading a few hundred plans takes about an hour) keeps every plan already read
    and the next run reads only the rest. Each plan is read in a child process with a time
    limit (long_steps.limited, long_steps.pdf_seconds); one that cannot be read or is not read in time
    is logged and left out, and tried again on the next run. A steady "n of total" line is
    logged as plans are read (long_steps.Progress)."""
    cache = {}
    path = _cache_path(data)
    unversioned = False
    if os.path.exists(path):
        for r in files.read_csv(path):
            d = cache.setdefault(r["doc_id"], {"sha": r["pdf_sha256"], "rows": [], "unread": 0,
                                               "version": r.get("reader_version") or ""})
            if r["row_index"] == "-1":
                d["unread"] = int(r.get("unread") or r.get("ref_printed") or 0)
            else:
                d["rows"].append(r)
        # A plan stored with no version is of the current one, and is written with it now: left
        # blank, a later version would again call it current and never read it again.
        for d in cache.values():
            unversioned |= not d["version"]
            d["version"] = d["version"] or READER_VERSION
    out, changed, todo = {}, unversioned, []
    pdfs = sorted(glob.glob(where(data, "plan_pdf", "*.pdf")))
    if only is not None:
        pdfs = [p for p in pdfs if os.path.splitext(os.path.basename(p))[0] in only]
    for p in pdfs:
        doc = os.path.splitext(os.path.basename(p))[0]
        sha = file_sha256(p, remember=False)
        old = cache.get(doc)
        if old and old["sha"] == sha and old["version"] == READER_VERSION:
            out[doc] = old
        else:
            todo.append((doc, p, sha))
    log(f"plan_pdf: {len(pdfs):,} plans, {len(pdfs) - len(todo):,} already read, {len(todo):,} to read")
    if todo and not read_new:
        log(f"plan_pdf: {len(todo):,} plans NOT read (plan_pdf.read_new is off): their packages keep "
            f"what the text rendition gives; set it on and run again to read them")
        todo = []
    progress = long_steps.Progress("plan_pdf", len(todo), log)
    for (doc, p, sha), got, error in long_steps.limited(lambda t: read_pdf(t[1]), todo,
                                                    lambda t: long_steps.pdf_seconds(t[1])):
        if error:
            progress.skip(doc, f"could not be read: {error[:100]}")
            continue
        rows, unread = got
        for i, r in enumerate(rows):
            r.update(doc_id=doc, pdf_sha256=sha, row_index=i)
        out[doc] = {"sha": sha, "rows": rows, "unread": unread, "version": READER_VERSION}
        changed = True
        files.write_csv(path, ROW_COLS, cache_rows(cache_kept(out, cache)))
        progress.step(f"{doc} read, {len(rows)} rows")
    progress.end()
    # The rows the cache keeps: what this run read, plus the documents it was not asked for.
    write = cache_kept(out, cache)
    if changed or set(cache) != set(write) or not os.path.exists(path):
        files.write_csv(path, ROW_COLS, cache_rows(write))
    return out


def main():
    ap = argparse.ArgumentParser(description="read every plan PDF's tables into the cache")
    ap.add_argument("--data", default=data_root())
    args = ap.parse_args()
    got = read_all(args.data)
    print(f"plan_pdf: {len(got)} PDFs, {sum(len(d['rows']) for d in got.values()):,} rows "
          f"(cache {_cache_path(args.data)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
