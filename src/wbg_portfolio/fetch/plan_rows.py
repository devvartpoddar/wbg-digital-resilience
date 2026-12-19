"""A procurement plan's text rendition read into rows: one record per borrower reference, with its
description, method, market approach, status, amount and milestone dates as the plan prints them
(docs/method/procurement.md). The reference grammar and the closed value sets are
fetch/plan_table.py's, so where a table's rows begin and where a record begins are one rule."""
import re, unicodedata

from wbg_portfolio.fetch import plan_table


# A date and a figure as a plan prints them in its milestone and amount cells.
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
AMOUNT_RE = re.compile(r"^[\d,]+\.\d{2}$")
# The reference grammar is plan_table's (REF_TOKEN), so where a table's rows begin and where
# a record begins are one rule.
_SEP, _FIELD = plan_table.REF_SEP, plan_table.REF_FIELD
REF_TOKEN = plan_table.REF_TOKEN
REF_RE = re.compile(rf"^\s*({REF_TOKEN})\s*/\s*(.*)$")
# Does a rendition's text look like it carries borrower references at all?
PLAN_REF_SHAPE = re.compile(r"\b[A-Z]{2,}[-\u2013][A-Z0-9]{1,12}[-\u2013][0-9]{3,}")
LENDER_RE = re.compile(r"\s*" + plan_table.LOAN_INLINE.pattern + r"\s*$")
# Column headings the rendition repeats down every page.
HEADER_LINE_RE = re.compile(
    r"^\s*(Activity Reference No\.|Project information|"
    r"Project Implementation agency|Loan / Credit No|Description\b.*Component|"
    r"General Information|Country:|Project ID|Project Name|Executing Agency|"
    r"Date of the Procurement Plan|Period covered|Revised Plan Date|"
    r"PROCUREMENT|PLAN\s*$|"
    # The 'Planned  Actual' band under the milestone headings, reprinted on a page turn:
    # read as a cell it was taken for the status 'Planned'.
    r"(?:Planned|Actual)(?:\s+(?:Planned|Actual))*\s*$)")
# The closed value sets STEP prints in the Method, Market Approach and Process Status cells.
METHOD_TOKENS = tuple(sorted(plan_table.VOCAB["method_text"], key=lambda k: (-len(k), k)))
STATUS_TOKENS = tuple(sorted(plan_table.VOCAB["status_map"], key=lambda k: (-len(k), k)))
APPROACH_TOKENS = ("Open - International", "Open - National", "Limited - International",
                   "Limited - National", "Direct - International", "Direct - National",
                   "Open - international", "Open - national", "Open / National",
                   "Limited", "Direct", "Open")


# ---------------------------------------------------------------- plan parsing

def _join_wrapped(parts):
    """Stitch a column's line fragments back into one string."""
    out, seams = "", 0
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if out and out[-1].isalnum() and p[0].isalnum():
            # Two alphanumerics run together with nothing between them, which is the only
            # seam where a space could have been lost.
            seams += 1
        out += p
    return out, seams


# Some renditions clip the column edge INSIDE the reference itself, so the last segment of
# the reference sits at the start of the next line and NO line carries 'reference /'.
REF_WRAP_HEAD = re.compile(
    rf"^\s*({REF_TOKEN}(?:[-\u2013\u2014]\(?[0-9.]*)?)(\s{{2,}}.*)?$")
REF_WRAP_TAIL = re.compile(r"^\s*([A-Z0-9(][A-Z0-9().\u2013\u2014-]{0,20})\s*/\s*(.*)$")

# A reference complete on its own line whose '/ description' arrives one to four lines
# later, other columns' text in between (wide layouts interleave columns).
REF_ALONE = re.compile(
    rf"^\s*([A-Z][A-Z0-9]{{1,}}(?:{_SEP}{_FIELD}){{2,7}})(\s{{2,}}\S.*)?\s*$")
SLASH_TAIL = re.compile(r"^\s*(/\s*\S.*)$")
MAX_ORPHAN_GAP = 4      # lines a wrapped reference's tail may sit below its head
MAX_GAPPED_TAIL = 6     # characters of a tail not on the adjacent line ('V', 'DV', 'RFB')


def _join_wrapped_refs(lines):
    """Put a reference that wrapped across two physical lines back on one."""
    out, i = [], 0
    while i < len(lines):
        head = REF_WRAP_HEAD.match(lines[i])
        if head and re.search(r"\d", head.group(1)):
            joined = False
            for d in range(1, MAX_ORPHAN_GAP + 1):
                j = i + d
                if j >= len(lines):
                    break
                # A head ending on a dash or bracket was clipped: a record-shaped next line
                # ('GO-RFB / Procurement of') is its tail.
                clipped = re.search(r"[-\u2013\u2014(.]$", head.group(1))
                early = REF_WRAP_TAIL.match(lines[j]) if clipped and d == 1 else None
                if early and not re.search(r"\d{3,}", early.group(1)):
                    candidate = f"{head.group(1)}{early.group(1)} / {early.group(2)}"
                    candidate += head.group(2) or ""
                    if REF_RE.match(candidate):
                        out.append(candidate)
                        i = j + 1
                        joined = True
                        break
                if REF_RE.match(lines[j]) or REF_ALONE.match(lines[j]):
                    break               # the next record started; do not cross it
                if SLASH_TAIL.match(lines[j]):
                    # A line opening with the slash is the orphan shape below: the head
                    # was complete, not clipped.
                    break
                # A Loan / Credit cell ('IDA / X1111') has a tail's shape; gluing it on
                # would fabricate a reference. It sits between head and tail, so skip it.
                if plan_table.LOAN_RE.match(lines[j]):
                    continue
                tail = REF_WRAP_TAIL.match(lines[j])
                if not tail:
                    continue
                # Beyond the adjacent line a tail is a clipped fragment, never a phrase.
                if d > 1 and len(tail.group(1)) > MAX_GAPPED_TAIL:
                    continue
                # Head + tail token, then the tail's description and the head's columns.
                candidate = f"{head.group(1)}{tail.group(1)} / {tail.group(2)}"
                candidate += head.group(2) or ""
                if REF_RE.match(candidate):
                    out.append(candidate)
                    # The lines in between are this record's other cells; kept in place.
                    out.extend(lines[i + 1:j])
                    i = j + 1
                    joined = True
                    break
            if joined:
                continue

        # The orphan shape: a complete reference alone, its slash a line or two later.
        alone = REF_ALONE.match(lines[i])
        if alone and re.search(r"\d", alone.group(1)):
            joined = False
            for d in range(1, MAX_ORPHAN_GAP + 1):
                j = i + d
                if j >= len(lines):
                    break
                if REF_ALONE.match(lines[j]) or REF_RE.match(lines[j]):
                    break               # the next record started; do not cross it
                tail = SLASH_TAIL.match(lines[j])
                if not tail:
                    continue
                candidate = f"{alone.group(1)} {tail.group(1)}"
                if REF_RE.match(candidate):
                    # The reference line's other columns are carried onto the joined line,
                    # the lines between kept in place; only the slash line is consumed.
                    out.append(candidate + (alone.group(2) or ""))
                    out.extend(lines[i + 1:j])
                    i = j + 1
                    joined = True
                    break
            if joined:
                continue

        out.append(lines[i])
        i += 1
    return out


def segment_for_project(text, project_id):
    """Cut a bundled rendition down to this project's own plan."""
    lines = text.split("\n")
    preambles = [i for i, ln in enumerate(lines) if ln.startswith("Project information")]
    if len(preambles) < 2:
        return text, "single"
    bounds = preambles + [len(lines)]
    for a, b in zip(bounds, bounds[1:]):
        head = "\n".join(lines[a:min(a + 6, b)])
        if project_id in head:
            return "\n".join(lines[a:b]), "cut"
    return text, "not_found"


def _parse_collapsed(tables, doc_meta):
    """The rows of a rendition that prints the table with no column positions."""
    rows, all_rows, refused = [], [], False
    per_table = []
    for table in tables:
        read = plan_table.read_collapsed_table(table)
        per_table.append((table, read))
        all_rows.extend(read)
    if not plan_table.collapsed_is_aligned(all_rows):
        refused = True

    n = 0
    for table, read in per_table:
        columns = "|".join(plan_table.present_columns(table))
        for rec in read:
            ref, desc = plan_table.split_ref_chain(collapse_ws(rec["description"]), "")
            if not ref:
                continue
            block = rec["block"]
            dates = [] if refused else rec["dates"]
            rows.append({
                "project_id": doc_meta["project_id"],
                "plan_version": doc_meta["doc_id"],
                "plan_doc_id": doc_meta["doc_id"],
                "plan_disclosure_date": doc_meta["disclosure_date"],
                "borrower_ref": ref,
                "description": desc,
                "category_raw": rec["section"],
                "method_raw": "" if refused else _first_token(block, METHOD_TOKENS),
                "market_approach": "" if refused else _first_token(block, APPROACH_TOKENS),
                "status_raw": "" if refused else rec["status_raw"],
                "cells_raw": rec["cells"],
                "planned_date": dates[0] if dates else "",
                "revised_date": dates[-1] if len(dates) > 1 else "",
                "estimated_amount": ""
                    if refused else _as_amount(rec["estimated_amount"]),
                "actual_amount": ""
                    if refused else _as_amount(rec["actual_amount"]),
                "currency": "USD",
                "content_sha256": doc_meta["content_sha256"],
                "fetched_at": doc_meta["fetched_at"],
                "section": rec["section"],
                "record_index": n,
                "_wrap_seams": 0,
                "_dates": len(dates),
                "_columns": columns,
                "_no_est": not plan_table.has_column(table, plan_table.ESTIMATED_LABEL),
                "_layout": "collapsed_refused" if refused else "collapsed",
            })
            n += 1
    return rows


def _as_amount(value):
    try:
        return f"{float((value or '0').replace(',', '')):.2f}" if value else ""
    except ValueError:
        return ""


def collapse_ws(text):
    return re.sub(r"\s+", " ", text or "").strip()


def parse_plan_text(text, doc_meta):
    """Pull the STEP plan tables out of a plan's text rendition."""
    lines = _join_wrapped_refs(text.replace("\r\n", "\n").split("\n"))
    tables = plan_table.find_tables(lines)
    if not tables:
        return [], lines
    covered = set()
    for table in tables:
        start, end = plan_table.table_span(table)
        covered.update(range(start, end))
    free_text = [l for i, l in enumerate(lines) if i not in covered]
    if sum(plan_table.is_collapsed(t) for t in tables) > len(tables) / 2:
        return _parse_collapsed(tables, doc_meta), free_text

    out, n = [], 0
    for table in tables:
        # Asked of THIS table's heading band.
        has_estimated = plan_table.has_column(table, plan_table.ESTIMATED_LABEL)
        columns = "|".join(plan_table.present_columns(table))
        for rec in _records_in_table(table):
            row = _plan_row(rec, table.section, has_estimated, doc_meta, n)
            row["_columns"] = columns
            row["_no_est"] = not has_estimated
            out.append(row)
            n += 1
    return out, free_text


def _records_in_table(table):
    """Split one table's rows into records."""
    records, cur = [], None
    for ln in table.data:
        m = REF_RE.match(ln)
        if m:
            if cur:
                records.append(cur)
            rest = re.split(r" {2,}", m.group(2), maxsplit=1)
            cur = {"ref": m.group(1), "col0": [_clip_tail(rest[0])], "body": []}
            if len(rest) > 1:
                cur["body"].append(rest[1])
            continue
        if cur is None:
            continue
        if HEADER_LINE_RE.match(ln):
            continue
        cell = re.split(r" {2,}", ln, maxsplit=1)
        head = _clip_tail(cell[0])
        if head.strip():
            cur["col0"].append(head)
        if len(cell) > 1:
            cur["body"].append(cell[1])
    if cur:
        records.append(cur)
    return records


def _plan_row(rec, section, has_estimated, doc_meta, index):
    """One package row from one record of a fixed-width table."""
    desc, seams = _join_wrapped(rec["col0"])
    ref, desc = plan_table.split_ref_chain(desc, rec["ref"])
    body = " ".join(rec["body"])
    numbers = DATE_RE.findall(body)
    # The figures in print order: Estimated then Actual where the table has an Estimated
    # column; only the Actual where it does not (older plans).
    figures = []
    for tok in re.split(r"\s+", body):
        if AMOUNT_RE.match(tok.strip()):
            try:
                figures.append(float(tok.replace(",", "")))
            except ValueError:
                continue
    estimated = figures[0] if has_estimated and figures else None
    actual = (figures[1] if len(figures) > 1 else None) if has_estimated else \
        (figures[0] if figures else None)
    return {
        "project_id": doc_meta["project_id"],
        "plan_version": doc_meta["doc_id"],
        "plan_doc_id": doc_meta["doc_id"],
        "plan_disclosure_date": doc_meta["disclosure_date"],
        "borrower_ref": ref,
        "description": desc,
        "category_raw": section,
        "method_raw": _first_token(body, METHOD_TOKENS),
        "market_approach": _first_token(body, APPROACH_TOKENS),
        "status_raw": _status_token(body),
        "cells_raw": _cells_text(body),
        "planned_date": numbers[0] if numbers else "",
        "revised_date": numbers[-1] if len(numbers) > 1 else "",
        "estimated_amount": "" if estimated is None else f"{estimated:.2f}",
        "actual_amount": "" if actual is None else f"{actual:.2f}",
        "currency": "USD",
        "content_sha256": doc_meta["content_sha256"],
        "fetched_at": doc_meta["fetched_at"],
        "section": section,
        "record_index": index,
        "_wrap_seams": seams,
        "_dates": len(numbers),
    }


def _cells_text(body):
    """The record's other cells as one string, figures and dates taken out:
    the text the component is read from at clean time (clean_procurement)."""
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b[\d,]+\.\d{2}\b", " ", body)
    return collapse_ws(text)


def _clip_tail(cell):
    """A fragment's tail may be the next column: 'Supply of four f' + loan id."""
    return LENDER_RE.sub("", cell)


def _match_form(value):
    """Fold a cell to the form the closed value sets are written in."""
    folded = unicodedata.normalize("NFKD", value or "")
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = folded.replace("\u2019", "'").replace("\u02bc", "'").casefold()
    return folded, re.sub(r"\s+", "", folded)


def _status_token(body):
    """The Process Status cell's word. A status too wide for its column wraps
    and is interleaved with the next columns' text: 'Pending Impl' ... 'ementat'
    ... 'ion', or 'Under Imple' ... 'mentation'. An exact match would take the
    first piece for 'Pending' (a different STEP value) or find nothing, so a
    clipped head is matched too - only when it opens exactly one status."""
    found = _first_token(body, STATUS_TOKENS)
    folded, flat = _match_form(body)
    if found.lower() == "pending" and re.search(r"pending\b.{0,80}?\bimpl", folded):
        return "Pending Implementation"
    if found:
        return found
    # Each status by the longest head of it the row prints (ten characters at least).
    best, length = set(), 0
    for tok in STATUS_TOKENS:
        _, dt = _match_form(tok)
        n = next((k for k in range(len(dt), 9, -1) if dt[:k] in flat), 0)
        if n > length:
            best, length = {tok}, n
        elif n and n == length:
            best.add(tok)
    if len(best) != 1:
        return ""
    t = best.pop()
    return t[:1].upper() + t[1:]


def _fold_same_length(text):
    """_match_form's folding, one character for one, so a match position in the
    folded text is the same position in the printed text. It differs from _match_form on
    purpose: a ligature such as 'fi' stays one character here and becomes two there."""
    out = []
    for ch in text or "":
        base = unicodedata.normalize("NFKD", ch)[:1] or ch
        base = "'" if base in "\u2019\u02bc" else base
        low = base.lower()
        out.append(low if len(low) == 1 else base)
    return "".join(out)


def _first_token(text, tokens):
    """The words of the first of `tokens` found in `text`, as printed, or ''."""
    ftext = _fold_same_length(text)
    _, dtext = _match_form(text)
    for t in tokens:
        ft, _ = _match_form(t)
        m = re.search(r"(?<!\w)" + re.escape(ft) + r"(?!\w)", ftext)
        if m:
            return re.sub(r"\s+", " ", text[m.start():m.end()])
    for t in tokens:
        _, dt = _match_form(t)
        if len(dt) >= 6 and dt in dtext:
            return t[:1].upper() + t[1:]
    return ""
