"""Read a component list from the tables of a PDF page: a data sheet's component table or a
restructuring paper's table of changes.

Reads  the pages of a PDF given by prepare/components.py (read_table_pages)
Writes nothing: rows are returned to prepare/components.py, which caches and assembles them.

Costs are US$ millions: a figure of component.dollars_from or more is read as dollars. The
rules that read a heading are in prepare/component_tags.py, and the code of this file is part of
components.READER_VERSION, the cache key of a table read.
"""
import re

from wbg_portfolio.prepare import component_tags
from wbg_portfolio.shared import control_panel


NUM = re.compile(r"^\s*\$?\s*([\d,]+(?:\.\d+)?)\s*$")
# A row that ends the component list: what the data sheet prints after it.
STOP_ROW = re.compile(r"^(?:implementing agency|organizations|project financing|total"
                      r"|borrower|financing|summary|front.end fee|(?:ida|ibrd)\s*$)", re.I)


def _has_name(name):
    """Does a cell hold a name at all? '+2.5 +3.3' read from the wrong column
    does not: a name has a word of three letters or more."""
    return bool(re.search(r"[A-Za-z\u00C0-\u024F]{3}", name or ""))


def _num(v):
    # A figure wrapped inside its cell ('125,000,000.0' over '0') comes back with a space in
    # it; digits on both sides of a space are one figure.
    v = re.sub(r"(?<=[\d,.])\s+(?=\d)", "", v or "") if re.fullmatch(r"[\d,.\s$]+", v or "") else v
    m = NUM.match(v or "")
    return float(m.group(1).replace(",", "")) if m else None


DOLLARS_FROM = control_panel.require("component.dollars_from")


def to_millions(value, header_text):
    """Data sheets state costs in US$ millions, except the 2024 template, which
    prints full dollars ('58,000,000.00'). A figure at component.dollars_from or over cannot be a
    component cost in millions, so it is read as dollars."""
    if value is None:
        return ""
    if "million" in (header_text or "").lower() and value < DOLLARS_FROM:
        return f"{value:.2f}"
    return f"{value / 1e6:.2f}" if value >= DOLLARS_FROM else f"{value:.2f}"


def _cell(c):
    from wbg_portfolio.prepare import text_rules as C
    parts = [p for p in (c or "").split("\n") if "@#&OPS" not in p]
    return re.sub(r"\s+", " ", C.fold_chars(" ".join(parts))).strip()


NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_CNUM = rf"(?:\d{{1,2}}|{'|'.join(NUMBER_WORDS)}|{component_tags.LETTER})"
COMP_START = re.compile(rf"^\s*{component_tags.COMP_WORD}\s*{_CNUM}(?![A-Za-z\d])", re.I)


def _split_number(name, order):
    """('2', 'Digital Connectivity') from 'Component 2: Digital Connectivity',
    'Component Two - Digital Connectivity' or '2. Digital Connectivity'; the
    row order when the name carries no number. A name never runs into the next
    component: the 2024 data sheet prints every name in one cell."""
    m = re.match(rf"^\s*(?:{component_tags.COMP_WORD}\s*)?(\d{{1,2}}|{'|'.join(NUMBER_WORDS)})"
                 r"\s*[.:)\-–]?\s+(.+)$", name, re.I)
    # A letter or numeral is a number only after the word 'Component' ('A. Plan' may be a name).
    ml = component_tags.real_number(re.match(rf"^\s*{component_tags.COMP_WORD}\s*({component_tags.LETTER})\s*[.:)\-–]?\s+(.+)$", name, re.I))
    if ml and not (m and m.group(1).isdigit()):
        number, rest = ml.group(1), ml.group(2).strip()
        m = ml
    elif m:
        n = m.group(1).lower()
        number, rest = str(NUMBER_WORDS.get(n, n)), m.group(2).strip()
    else:
        number, rest = str(order), name
    nxt = re.search(rf"\s{component_tags.COMP_WORD}\s*{_CNUM}(?![A-Za-z\d])", rest, re.I)
    if nxt:
        rest = rest[:nxt.start()]
    return number, rest.strip(" -–:"), bool(m)


def _explode(grid):
    """Split a row that packs several components into one, one line per
    component inside each cell - restructuring tables without row rules. Done
    only when the name lines and the figure lines agree in number."""
    out = []
    for row in grid:
        cells = [(c or "") for c in row]
        lines = [[l for l in c.split("\n") if l.strip() and "@#&OPS" not in l] for c in cells]
        starts = [sum(1 for l in ls if COMP_START.match(l)) for ls in lines]
        j = max(range(len(cells)), key=lambda k: starts[k]) if cells else 0
        k = starts[j] if cells else 0
        if k < 2:
            out.append(row)
            continue
        groups, cur = [], []
        for l in lines[j]:
            if COMP_START.match(l) and cur:
                groups.append(cur)
                cur = []
            cur.append(l)
        groups.append(cur)
        numeric = {c: [l for l in lines[c] if _num(l) is not None] for c in range(len(cells))}
        new_rows = []
        for g_i, g in enumerate(groups):
            r = []
            for c in range(len(cells)):
                if c == j:
                    r.append(" ".join(g))
                elif len(numeric[c]) == len(groups):
                    r.append(numeric[c][g_i])
                elif c != j and lines[c] and not numeric[c] and len(lines[c]) == len(groups):
                    r.append(lines[c][g_i])
                else:
                    r.append("" if g_i else cells[c].replace("\n", " "))
            new_rows.append(r)
        out.extend(new_rows)
    return out


_CID = r"(?:\d|(?-i:[A-Z](?![A-Za-z\d])))"


def read_datasheet(grid):
    """Components from a data-sheet table grid, or []."""
    rows = [[_cell(c) for c in r] for r in _explode(grid)]
    start, header_text = None, ""
    for i, r in enumerate(rows):
        joined = " ".join(r)
        if re.search(r"component\s*name", joined, re.I) and not \
                re.search(r"current component", joined, re.I):
            start, header_text = i + 1, joined
            # The 2024 template packs the first component into the header row.
            if re.search(rf"{component_tags.COMP_WORD}\s*(?:1\b|(?-i:A)(?![A-Za-z\d]))", joined, re.I):
                start = i
            break
        if any(re.match(rf"^{component_tags.COMP_WORD}\s*(?:1|(?-i:A)(?![A-Za-z\d]))\s*[.:]", v, re.I)
               for v in r):
            start = i
            break
    if start is None:
        return []
    out = []
    for r in rows[start:]:
        texts = [v for v in r if v and _num(v) is None
                 and not re.search(r"component\s*name|cost \(", v, re.I)]
        nums = [_num(v) for v in r if _num(v) is not None]
        if texts and STOP_ROW.match(texts[0]):
            break
        if not texts and not nums:
            if out:
                break
            continue
        # In the 2024 template a header cell repeats every name; take the cell that names
        # one component.
        name = next((t for t in texts if re.match(rf"^{component_tags.COMP_WORD}\s*{_CID}", t, re.I)),
                    texts[-1] if texts else "")
        # ... unless it opens with the next component's number ("3. Increasing access ...":
        # a row whose cost is printed on the next page).
        opens_next = re.match(rf"^(?:{component_tags.COMP_WORD}\s*)?(?:{len(out) + 1}|(?-i:{chr(65 + len(out) % 26)}))"
                              r"\s*[.:]\s", name, re.I)
        if not nums and out and name and not opens_next \
                and not re.match(rf"^{component_tags.COMP_WORD}\s*{_CID}", name, re.I):
            out[-1]["name"] = (out[-1]["name"] + " " + name).strip()
            continue
        if not name:
            continue
        number, clean_name, printed = _split_number(name, len(out) + 1)
        out.append({"number": number, "name": clean_name, "number_printed": printed,
                    "cost_usd_m": to_millions(nums[-1] if nums else None, header_text),
                    "action": ""})
    return out


def read_restructuring(grid):
    """Components from a 'Current Component Name | Current Cost | Action |
    Proposed Component Name | Proposed Cost' table, or []. The proposed name
    and cost are what stand after the paper, the current cost is kept as
    cost_before_usd_m, and the action ('Revised', 'New', 'Marked for
    Deletion', 'No Change') says what happened."""
    rows = [[_cell(c) for c in r] for r in _explode(grid)]
    for i, r in enumerate(rows):
        if re.search(r"current component", " ".join(r), re.I):
            head = [v.lower() for v in r]
            break
    else:
        return []

    def col(*words):
        for j, h in enumerate(head):
            if all(w in h for w in words):
                return j
        return None
    a_col = col("action")
    if a_col is None:
        a_col = len(head) // 2
    ACTION = re.compile(r"^(?:revised|new|no change|marked for deletion|dropped|"
                        r"cancelled|unchanged)$", re.I)
    out, side = [], None
    for r in rows[i + 1:]:
        if not any(r):
            continue
        # Merged cells put a figure one column off its heading, so figures are placed by
        # side of the Action column: before it the current cost, after it the proposed one.
        nums = [(j, _num(v)) for j, v in enumerate(r) if v and _num(v) is not None]
        before = [v for j, v in nums if j < a_col]
        after = [v for j, v in nums if j > a_col]
        texts = [(j, v) for j, v in enumerate(r)
                 if v and _num(v) is None and not ACTION.match(v)]
        action = next((v for v in r if v and ACTION.match(v)), "")
        current = " ".join(v for j, v in texts if j < a_col)
        proposed = " ".join(v for j, v in texts if j > a_col)
        if re.fullmatch(r"(?:component\s*)?name|cost", current or proposed, re.I):
            continue                    # a stray heading fragment
        cost = after[-1] if after else (before[-1] if before else None)
        if cost is None and not out:
            continue                    # header fragments before the first row
        if cost is None and out:
            # A continuation line: extend the name from the side it came from.
            extra = proposed if side == "proposed" else current
            if extra:
                out[-1]["name"] = (out[-1]["name"] + " " + extra).strip()
            continue
        # A proposed name cut short ('Component One -') is no name.
        bare = re.sub(rf"^{component_tags.COMP_WORD}\s*\S+\s*[-–:.]?", "", proposed, flags=re.I).strip()
        if len(bare) > 3:
            name, side = proposed, "proposed"
        else:
            name, side = current, "current"
        if not name:
            continue
        if STOP_ROW.match(name):
            break
        number, clean_name, printed = _split_number(name, len(out) + 1)
        out.append({"number": number, "name": clean_name, "number_printed": printed,
                    "cost_usd_m": to_millions(cost, "millions"),
                    # The cost before the paper, when it prints one beside the proposed
                    # cost: a restructuring that cuts or adds funds.
                    "cost_before_usd_m": to_millions(before[-1], "millions")
                    if before and after else "",
                    "action": action})
    return out


def _tidy(found):
    """Collapse rows read twice (the 2024 template prints each name in a cell
    of its own and again in the header cell), and take budget lines that are
    not components - unallocated funds, contingency - out of the numbering."""
    out, seen = [], {}
    for c in found:
        # Budget lines, not components.
        if re.match(r"^(?:unallocated|contingenc(?:y|ies)\s+(?:and|for|reserve)\b)",
                    c["name"], re.I):
            c = dict(c, number="")
            out.append(c)
            continue
        if c["number"] in seen:
            prev = seen[c["number"]]
            if not prev["cost_usd_m"] and c["cost_usd_m"]:
                prev["cost_usd_m"] = c["cost_usd_m"]
            if len(c["name"]) > len(prev["name"]):
                prev["name"] = c["name"]
            continue
        seen[c["number"]] = c
        out.append(c)
    return out



def read_table_pages(pdf_path, pages):
    """The component list from the first of these pages that holds one."""
    import pdfplumber
    with pdfplumber.open(pdf_path) as pdf:
        for pno in pages:
            grid = []
            for q in (pno, pno + 1):
                if q <= len(pdf.pages):
                    for t in sorted(pdf.pages[q - 1].find_tables(), key=lambda t: t.bbox[1]):
                        grid += t.extract()
            width = max((len(r) for r in grid), default=0)
            grid = [list(r) + [None] * (width - len(r)) for r in grid]
            rs = [c for c in read_restructuring(grid) if _has_name(c["name"])]
            src = "restructuring"
            if not rs:
                rs = [c for c in read_datasheet(grid) if _has_name(c["name"])]
                src = "datasheet"
            if rs:
                return [dict(c, source=src, page=pno) for c in _tidy(rs)]
    return []
