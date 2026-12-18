#!/usr/bin/env python3
"""Clean the procurement tables: packages from the plans, notices and awards.

Reads  data/procurement/{packages_raw,notices_raw,awards_raw}.csv,
       data/appraisal/components.csv, data/appraisal/text/ (vocabulary for src/wbg_portfolio/prepare/spacing.py)
Writes data/procurement/{packages,notices,awards,superseded_packages}.csv,
       data/reports/clean_procurement.txt

Unlike appraisal prose, short rows are kept, codes and digits are kept, case is
folded only in a matching copy and boilerplate is flagged, never dropped.
Characters are folded as on the appraisal side (text_rules.fold_chars). Every
output is rebuilt from the raw tables in one pass.
"""
import argparse, os, re, sys
import unicodedata
from collections import Counter, defaultdict

from wbg_portfolio.shared import files  # noqa: E402
from wbg_portfolio.shared import long_steps  # noqa: E402
from wbg_portfolio.shared.paths import data_root, where  # noqa: E402

from wbg_portfolio.prepare.text_rules import fold_chars                       # noqa: E402
from wbg_portfolio.shared.join_keys import name_key, normal_number, COMPONENT_PREFIX
from wbg_portfolio.shared.dates import iso_date                                # noqa: E402
from wbg_portfolio.fetch import plan_table                                        # noqa: E402
from wbg_portfolio.prepare import spacing                                              # noqa: E402
from wbg_portfolio.prepare import notice_links                                             # noqa: E402
from wbg_portfolio.shared import control_panel                                             # noqa: E402
from wbg_portfolio.prepare import plan_pdf                                          # noqa: E402

CLEAN_VERSION = "proc-clean-11"

# Another package's borrower reference inside a description: the parser missed a record
# boundary and stitched the next record on.
REF_INLINE = re.compile(r"[A-Z]{2,}-[A-Z0-9]{1,12}-[0-9]{2,10}-(?:CW|GD|GO|CS|NC)-\w{2,5}"
                        r"|\b(?=[A-Z0-9-]*[0-9])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}\s*/\s")


WS_RE = re.compile(r"\s+")


def collapse(text):
    """The display string: characters folded, whitespace collapsed."""
    return WS_RE.sub(" ", fold_chars(text or "").replace("\ufffd", "")).strip()


def count_replacement_chars(text):
    return (text or "").count("\ufffd")


def match_key(text):
    """The matching copy with ALL whitespace removed as well as case."""
    return WS_RE.sub("", collapse(text).casefold())


# The published description sometimes carries the borrower reference in front of the words
# ("AA-AGENCY-123-CS-CQS - Supply of ...").
REF_IN_TEXT = re.compile(
    r"^\s*([A-Z]{2}-[A-Z0-9]{1,12}-\d{2,10}-[A-Z]{2}-[A-Z0-9]{2,6})\s*[-:/\u2013]?\s*")

# 'Lot 2', 'Lots 1-3', 'Phase II', 'Lote 3', 'Tranche 2'.
_MARK_NO = r"(?:\d{1,3}|[IVX]{1,4}|[A-H])"
_MARK_RUN = (rf"{_MARK_NO}(?:\s*(?:-|\u2013|&|,|to|and|et|e|y|\u00e0|a)\s*{_MARK_NO})*"
             r"(?![\w-])")
LOT_PHASE_RE = re.compile(
    r"(?i:\b(LOTS?|LOTES?|PHASES?|FASES?|ETAPAS?|TRANCHES?))\s*"
    r"(?i:N[O\u00ba\u00b0]?\.?\s*)?[-#:/\u2013]?\s*(" + _MARK_RUN + ")")
REBID_RE = re.compile(r"[\(\[]?\s*\b(RE-?BID(?:DING)?|RE-?TENDER|RELANCE)\b\s*[\)\]]?", re.I)


def split_markers(description):
    """Steps 3 and 4: reference out, lot / phase / rebid into their own columns."""
    raw = collapse(description)
    text = raw
    ref = ""
    m = REF_IN_TEXT.match(text)
    if m:
        ref = m.group(1)
        text = text[m.end():].strip()
    marks = []
    for m in LOT_PHASE_RE.finditer(text):
        word = m.group(1).lower()
        kind = "Lot" if word.startswith("lot") else "Phase"
        plural = "s" if re.search(r"[-\u2013&,]|\b(?:to|and|et|e|y|a|\u00e0)\b", m.group(2)) else ""
        marks.append(f"{kind}{plural} {WS_RE.sub(' ', m.group(2))}")
    rebid = bool(REBID_RE.search(text))
    if rebid:
        text = REBID_RE.sub(" ", text)
    # Taken out of the text only where it opens or closes it, so what is left still reads:
    # 'Phase 1 and Phase 2 works' keeps its words.
    edge = re.compile(r"^\s*\(?(?:" + LOT_PHASE_RE.pattern + r")\)?\s*[-\u2013:.]\s*"
                      r"|\s*(?:[-\u2013:,]\s*|\()(?:" + LOT_PHASE_RE.pattern + r")\s*\)?\s*$")
    for _ in range(2):
        text = edge.sub(" ", text).strip()
    text = re.sub(r"\s*[-\u2013]\s*$", "", WS_RE.sub(" ", text)).strip(" -\u2013,.;")
    return {"description": text or raw, "ref_in_text": ref,
            "lot_or_phase": "; ".join(dict.fromkeys(marks)), "is_rebid": rebid}


# ------------------------------------------------------------ other cells

# A plan row's other cells can end up inside the description: the Loan / Credit number
# between two wrapped lines ('Rur IDA / 12345 al radio'), and on some layouts the component,
# review type, method and market approach after it.
LOAN_IN_TEXT = re.compile(r"\s*" + plan_table.LOAN_INLINE.pattern + r"\s*")
_METHOD_WORDS = (r"(?:Request for (?:Bids|Quota|Propos)|Direct Selection|Quality And Cost|"
                 r"Quality Based Selection|Consultant Qualification|Least Cost Selection|"
                 r"Individual Consult|S[eé]lection fond|S[eé]lection au moindre|"
                 r"Demande de prix|Appel d'offres|Entente directe|Passation de march|"
                 r"Consultant individuel)")
_APPROACH_WORDS = r"(?:(?:Open|Limited|Direct)\s*-\s*(?:National|Internationa)|Single Stage)"
_REVIEW_WORDS = r"(?:Post|Prior|A posteriori|A priori|Posterior|Previa|Pr[eé]via)"
# A review type ('Post', 'Prior') is cut only when a method or a market approach follows it:
# on its own it is as likely a word of the description ('Mbeya Post', 'Prior Lake').
CELL_TAIL = re.compile(
    rf"\s(?:{_REVIEW_WORDS}\s+(?=.*?(?:{_METHOD_WORDS}|{_APPROACH_WORDS}))"
    rf"|{_METHOD_WORDS}(?=.*?{_APPROACH_WORDS})|{_APPROACH_WORDS}"
    r"|Estimated\s+Actual)")
CELL_HEAD = re.compile(
    rf"^\s*(?:(?:Single Stage\s*-\s*(?:One|Two)(?:\s*E(?:nvelope)?)?|{_APPROACH_WORDS}l?)\s*)+")
COMP_NUMBER = re.compile(r"^(?:(?:Component|Composante|Componente|Comp\.?)\s*)?"
                         r"(\d{1,2}(?:\.\d{1,2})?)\s*[.:)\-–]?\s+(?=\S)", re.I)
# A lettered number ('Component A', 'A.1 Name', 'A. Name'): a letter alone is a number only
# after the word 'Component' or with a dot or colon, since 'A plan for ...' is not one.
COMP_LETTER = re.compile(
    r"^(?:(?:Component|Composante|Componente|Comp\.?)\s*"
    r"((?-i:[A-Z](?:\.?\d{1,2})?|[IVX]{2,4}(?:\.\d{1,2})?))(?![A-Za-z\d])\s*[.:)\-–]?\s+(?=\S)"
    r"|((?-i:[A-Z]\.\d{1,2}|[A-Z](?=[.:)])|[IVX]{2,4}(?=[.:)])))[.:)\-–]?\s+(?=\S))", re.I)
COMP_NAMED = re.compile(r"\b(?:Component|Composante|Componente|Comp\.)\s*"
                        r"(\d{1,2}(?:\.\d{1,2})?)\b", re.I)
COMP_NAMED_LETTER = re.compile(
    r"\b(?:Component|Composante|Componente|Comp\.)\s*"
    r"((?-i:[A-Z](?:\.?\d{1,2})?|[IVX]{2,4}(?:\.\d{1,2})?))(?![A-Za-z\d])", re.I)


class _Num:
    """A plan's component number found in text: what match.group(1) and .end() give."""

    def __init__(self, m, group, bare=False):
        self.m, self._g = m, group
        self.bare = bare                       # a letter read without the word 'Component'

    def group(self, _=1):
        return normal_number(self.m.group(self._g))

    def end(self):
        return self.m.end()


def comp_number(text):
    """The component number a plan cell opens with ('Component 2', '2.1 Name', 'Component
    A', 'A.1 Name', 'A. Name'), as an object with group(1) and end(), or None."""
    m = COMP_NUMBER.match(text)
    if m:
        return _Num(m, 1)
    m = COMP_LETTER.match(text)
    return _Num(m, 1 if m.group(1) else 2, bare=not m.group(1)) if m else None


def comp_named(text):
    """The first 'Component N' (N digits, a letter or a numeral) a text names."""
    m = COMP_NAMED.search(text)
    n = COMP_NAMED_LETTER.search(text)
    if m and (not n or m.start() <= n.start()):
        return _Num(m, 1)
    return _Num(n, 1) if n else None


def split_cells(desc):
    """(description, text of the other cells that had run into it)."""
    tail = []
    out = desc
    while True:
        m = LOAN_IN_TEXT.search(out)
        if not m:
            break
        after = out[m.end():]
        if after[:1].islower():
            out = out[:m.start()] + " " + after       # the line wrapped round it
        else:
            tail.insert(0, after)
            out = out[:m.start()]
    m = CELL_TAIL.search(out)
    if m:
        tail.insert(0, out[m.start():])
        out = out[:m.start()]
    # The same cells printed before the description on some layouts.
    m = CELL_HEAD.match(out)
    if m and out[m.end():].strip():
        tail.insert(0, out[:m.end()])
        out = out[m.end():]
    return WS_RE.sub(" ", out).strip(), WS_RE.sub(" ", " ".join(tail)).strip()


def _flat(text):
    return re.sub(r"[\W_]+", "", enum_key(text))


class Components:
    """The components of each project, from the appraisal side
    (components.csv), to name the component a procurement package belongs to."""

    def __init__(self, rows=()):
        self.by_project = defaultdict(list)
        seen = set()
        for r in sorted(rows, key=lambda r: (r.get("disclosure_date") or ""), reverse=True):
            name = COMPONENT_PREFIX.sub("", r.get("name") or "", count=1).strip()
            for pid in (r.get("project_ids") or "").split("|"):
                key = (pid, name_key(name))
                if not pid or len(key[1]) < 4 or key in seen:
                    continue
                seen.add(key)
                self.by_project[pid].append((r.get("number") or "", name, key[1],
                                             r.get("doc_id") or ""))

    def _by_name(self, pid, flat, partial_ok):
        """The one component whose name the text carries, as (number, name, doc_id)."""
        best, found = 0, {}
        for num, name, f, doc in self.by_project.get(pid, ()):
            if partial_ok:
                n = len(f)
                while n >= 12 and f[:n] not in flat:
                    n -= 1
                if n < 12 or (n < len(f) and n < 15):
                    continue
            else:
                n = len(f) if f.startswith(flat) and len(flat) >= 12 else 0
                if not n:
                    continue
            if n > best:
                best, found = n, {num: (name, doc)}
            elif n == best:
                found.setdefault(num, (name, doc))
        if len(found) != 1:
            return None
        num, (name, doc) = next(iter(found.items()))
        return num, name, doc

    def plan_number(self, pid, text):
        """comp_number(text) for this project's plan. A bare lettered start ('J. Smith Consulting',
        'A. Supply of laptops', 'B) Works') is a component only when the project's appraisal
        documents have that lettered component, and never when only one capitalised word follows
        it (a person's initial and surname)."""
        m = comp_number(text)
        if m is None or not m.bare:
            return m
        letter = m.group(1).split(".")[0]
        if letter.isdigit():
            return m
        rest = text[m.end():].strip()
        initial = m.group(1).isalpha() and text[:m.end()].lstrip()[1:2] == "."          # 'J. Smith'
        if initial and re.fullmatch(r"(?-i:[A-Z][a-zà-ÿ'’\-]+)", rest):
            return None
        have = {n.split(".")[0].upper() for n, *_ in self.by_project.get(pid, ())}
        return m if letter.upper() in have else None

    def strip_tail(self, pid, desc):
        """A component at the end of a description: (description, component)."""
        starts = [m.start() for m in re.finditer(r"(?:(?<=\s)|^)\S", desc)]
        for p in starts[2:]:
            seg = desc[p:]
            m = self.plan_number(pid, seg)
            rest = seg[m.end():] if m else seg
            flat = _flat(rest)
            if len(flat) < 12:
                continue
            hit = self._by_name(pid, flat, partial_ok=False)
            if hit:
                return desc[:p].rstrip(" -\u2013,;:/("), (hit[0], hit[1], "name_match", hit[2])
            if m and re.match(r"(?:Component|Composante|Componente|Comp\.)", seg, re.I):
                return desc[:p].rstrip(" -\u2013,;:/("), (m.group(1), "", "number_only", "")
        return desc, None

    def in_cells(self, pid, cells):
        """The component a row's other cells name: by the longest stretch of a
        component's name they carry, else by the number the plan prints."""
        hit = self._by_name(pid, _flat(cells), partial_ok=True)
        if hit:
            return hit[0], hit[1], "name_match", hit[2]
        m = comp_named(cells) or self.plan_number(pid, cells)
        if not m:
            return None
        # The plan's own number.
        head = _flat(cells[m.end():])[:12]
        for num, name, f, doc in self.by_project.get(pid, ()):
            if num == m.group(1) and len(head) >= 8 and f.startswith(head[:min(len(head), len(f))]):
                return num, name, "name_match", doc
        return m.group(1), "", "number_only", ""


def read_components(data):
    path = where(data, "appraisal", "components.csv")
    return Components(files.read_csv(path)) if os.path.exists(path) else Components()


SEPARATORS = re.compile(r"[^A-Z0-9]+")


def norm_ref(ref):
    """Case, whitespace and separators, and nothing else."""
    if not ref:
        return ""
    return SEPARATORS.sub("-", collapse(ref).upper()).strip("-")


# Function words that separate the four languages this corpus actually carries.
LANG_MARKERS = {lang: set(words) for lang, words in plan_table.VOCAB["lang_markers"].items()}

WORD_RE = re.compile(r"[a-záàâãéêíóôõúüçñ]+", re.I)


def detect_lang(text, default="en"):
    """Record the language of the description; never translate it."""
    if not text:
        return default
    toks = [t.lower() for t in WORD_RE.findall(text)]
    if not toks:
        return default
    scores = Counter()
    for lang, markers in LANG_MARKERS.items():
        scores[lang] = sum(1 for t in toks if t in markers)
    best = scores.most_common(2)
    if not best or best[0][1] == 0:
        return default
    if len(best) > 1 and best[1][1] == best[0][1]:
        return default
    return best[0][0]


PLACEHOLDER_EXACT = set(plan_table.VOCAB["placeholder_exact"])
PLACEHOLDER_CATEGORY = set(plan_table.VOCAB["placeholder_category"])
REF_ONLY_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,12}-\d{2,10}-[A-Z]{2}-[A-Z0-9]{2,6}$")


CELL_WORDS_ONLY = re.compile(
    r"^(?:\s|post(?:erior)?|prior|open|limited|direct|national|international|"
    r"individual|single|stage|one|two|envelope|internationa|international|[-/,.()])+$", re.I)


def is_placeholder(description):
    """Flag, never drop."""
    s = collapse(description)
    if not s:
        return True
    key = s.casefold().strip(" .:;")
    if key in PLACEHOLDER_EXACT or key in PLACEHOLDER_CATEGORY:
        return True
    if REF_ONLY_RE.match(s.upper().replace(" ", "")):
        return True
    # The parser took the wrong cells: the 'description' is the review type, method and
    # market approach - 'Posterior Individual Open - National'.
    if CELL_WORDS_ONLY.match(s):
        return True
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ]{2,}", s)]
    return len(words) < 2


# The status as STEP prints it, in STEP's own English words.
STATUS_MAP = plan_table.VOCAB["status_map"]
# A status that says the contract exists.
CONTRACT_EXISTS = {"Signed", "Completed", "Terminated"}

# The Bank's own procurement method codes, as STEP writes them in the borrower reference
# ('...-GO-RFB', '...-CS-QCBS'), with the name the Procurement Regulations give each.
METHOD_NAMES = plan_table.VOCAB["method_names"]
# The Method cell's words, in the four languages the plans use.
METHOD_TEXT = plan_table.VOCAB["method_text"]
# The code at the end of a borrower reference, including the older and French spellings the
# corpus carries.
REF_METHOD = {code: code for code in METHOD_NAMES}
REF_METHOD.update(plan_table.VOCAB["ref_method_aliases"])
REF_METHOD_RE = re.compile(r"(?:^|-)(?:CW|GO|CS|NC)-?([A-Z]+)")


def ref_method(ref):
    """The method code in a borrower reference, or ''. The reference is
    normalised first ('...- CS-CQS' reads as '...-CS-CQS'), and the code may
    run on into a suffix ('-CW-RFBREBID', '-GO-RFQ2'): the longest known code
    it opens with is taken. 'RF' alone is a clipped RFB, RFQ or RFP and stays
    unread."""
    m = REF_METHOD_RE.search(norm_ref(ref))
    if not m:
        return ""
    token = m.group(1)
    # A two-letter code must be the whole token: 'IC' is not the start of 'ICT'.
    return next((REF_METHOD[k] for k in sorted(REF_METHOD, key=lambda c: (-len(c), c))
                 if token == k or (len(k) > 2 and token.startswith(k))), "")

CATEGORY_MAP = plan_table.VOCAB["category_map"]


def norm_category(value):
    """The four procurement categories: goods, works, consultant services and
    non-consulting services."""
    key = collapse(value).casefold().strip(" .:;")
    if key in CATEGORY_MAP:
        return CATEGORY_MAP[key]
    # STEP writes 'GO-RFB' / 'CW-RFB' inside a reference; the group letters win.
    m = re.search(r"-(GO|CW|CS|NC)-", collapse(value).upper())
    if m:
        return CATEGORY_MAP[m.group(1).lower()]
    return "unknown"


def enum_key(value):
    """The lookup key for a closed value set: collapsed, unaccented, casefolded."""
    stripped = unicodedata.normalize("NFKD", collapse(value))
    stripped = "".join(c for c in stripped if not unicodedata.combining(c))
    return stripped.replace("\u2019", "'").casefold().strip(" .:;")


def norm_status(value):
    """packages.status: the STEP label, or `unknown`, counted."""
    key = enum_key(value)
    if not key:
        return "unknown"
    if key in STATUS_MAP:
        return STATUS_MAP[key]
    # The clipped cell can INSERT a space mid-word - 'Under Implement ation', "En cours
    # d'exécut ion" - so compare with every space removed.
    flat = key.replace(" ", "")
    flat_map = {k.replace(" ", ""): v for k, v in STATUS_MAP.items()}
    if flat in flat_map:
        return flat_map[flat]
    # A cell clipped at the column edge: "En attente d'" or 'Pending Impleme' is the start
    # of exactly one status.
    if len(flat) >= 6:
        hits = {v for k, v in flat_map.items() if k.startswith(flat)}
        if len(hits) == 1:
            return hits.pop()
    return "unknown"


def norm_method(method_raw, category=""):
    """The Bank's method code (RFB, RFQ, QCBS, INDV ...) from the Method cell's
    words or a reference's code, or 'unknown' (counted, so the map can grow)."""
    code = ref_method(method_raw)
    if code:
        return code
    key = enum_key(method_raw)
    flat = re.sub(r"[\s-]+", "", key)
    code = METHOD_TEXT.get(key) or next(
        (v for k, v in METHOD_TEXT.items() if re.sub(r"[\s-]+", "", k) == flat), None)
    if code is None:
        return "unknown"
    if code == "DIR" and category == "consultant_services":
        return "CDS"
    return code


def cut_stitched(desc, own_ref, counters):
    """Drop a stitched-on record: everything from the first borrower reference
    that is not this package's own (that package has its own row)."""
    for m in REF_INLINE.finditer(desc):
        if norm_ref(m.group(0).split("/")[0].strip()) == norm_ref(own_ref):
            continue
        # A borrower reference has at least three parts; 'COVID-19 / ' has two and is
        # ordinary text.
        if len(re.split(r"[-–]", m.group(0).split("/")[0].strip())) < 3:
            continue
        # The glued-on reference may be preceded by a stray word fragment
        # ('WarehouseFM-...', 'PATNUCCM-...'); cut at the reference itself.
        start = m.start()
        head = desc[:start].rstrip(" /-;,–")
        # The front of the stitched reference can stay glued to the last word:
        # 'l'internetCG-PATN-0029', 'NetworkMV', 'Emergências1'.
        head = re.sub(r"(?<=[a-zà-ÿ).])(?:[A-Z]{2,}[A-Z0-9]*(?:[-–/][A-Z0-9]+)*|\d{1,2})$",
                      "", head).rstrip(" /-;,–")
        if len(head.split()) >= 3:
            counters["stitched_records_cut"] += 1
            return head
    return desc


# The Method cell clipped at its column edge, as it appears among a row's other cells:
# 'Request for Propo', 'Consultant Qualifi cation'.
METHOD_PREFIX = (
    ("requestforpropo", "RFP"), ("requestforquota", "RFQ"), ("requestforbid", "RFB"),
    ("individualconsult", "INDV"), ("consultantqualifi", "CQS"),
    ("qualityandcost", "QCBS"), ("qualitybasedsel", "QBS"), ("leastcostsel", "LCS"),
    ("fixedbudgetsel", "FBS"), ("directselection", "DIR"),
    ("selectionfondeesurlaqualiteetlecout", "QCBS"),
    ("selectionfondeesurlesqualifications", "CQS"), ("selectionaumoindrecout", "LCS"),
    ("selectiondeconsultantsparententedirecte", "CDS"),
    ("demandedeprix", "RFQ"), ("appeldoffres", "RFB"), ("ententedirecte", "DIR"),
    ("passationdemarchedegreagre", "DIR"), ("consultantindividuel", "INDV"),
    ("solicituddeoferta", "RFB"), ("solicituddecotiza", "RFQ"),
    ("solicituddepropuesta", "RFP"), ("selecciondirecta", "DIR"),
    ("seleccionbasadaencalidadycosto", "QCBS"),
    ("seleccionbasadaenlascalificaciones", "CQS"),
    ("selecaobaseadanaqualidadeecusto", "QCBS"),
    ("selecaobaseadanasqualificacoes", "CQS"),
    ("solicitacaodecot", "RFQ"), ("solicitacaodeofe", "RFB"),
    ("solicitacaodepro", "RFP"), ("selecaodireta", "DIR"),
    ("consultorindividual", "INDV"), ("consultoriaindividual", "INDV"),
)


def method_in_cells(cells, category=""):
    flat = re.sub(r"[\s\-']+", "", enum_key(cells))
    hits = [(flat.find(k), code) for k, code in METHOD_PREFIX if k in flat]
    if not hits:
        return "unknown"
    code = min(hits)[1]
    return "CDS" if code == "DIR" and category == "consultant_services" else code


def resolve_method(r):
    """(method code, where it came from)."""
    code = norm_method(r.get("method_raw") or "", r.get("category") or "")
    if code != "unknown":
        return code, "method_cell"
    code = method_in_cells(r.get("cells_raw") or "", r.get("category") or "")
    if code != "unknown":
        return code, "clipped_method_cell"
    code = norm_method(r.get("borrower_ref") or "")
    if code != "unknown":
        return code, "reference"
    return "unknown", ""


def norm_approach(value):
    """The Market Approach cell as STEP prints it ('Open - National'), with the
    wrapped 'Open - Internationa l' put back together."""
    v = collapse(value)
    v = re.sub(r"Internationa\s+l\b", "International", v)
    return re.sub(r"\s*[-/]\s*", " - ", v).strip()


DATELINE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
                         r"\d{1,2}[- ][A-Za-z]{3}[- ]\d{4})\b")
# A figure with a currency mark on either side, and the scale word a plan sometimes writes
# after it ('US$ 1.5 million', 'USD 2 M', '3 milliards FCFA').
_SCALE = r"(?:millions?|mn|m|millones|milh[oõ]es|milliards?|billions?|bn|b)"
MONEY_RE = re.compile(
    rf"(?:US\$|USD|\$|EUR|€|GBP|£)\s?([\d.,]+)(?:\s?({_SCALE})\b)?"
    rf"|([\d.,]+)(?:\s?({_SCALE}))?\s?(?:US\$|USD|EUR|€|GBP|£)", re.I)
_MILLION = {"million", "millions", "mn", "m", "millones", "milhoes", "milhões"}
_BILLION = {"billion", "billions", "bn", "b", "milliard", "milliards"}


def money_value(figure, scale=""):
    """The figure as printed, read as a number: '12,500.00' and '1,5' (a
    decimal comma: a comma followed by one or two digits and no point) and
    scaled by a following 'million' or 'billion'. None when unreadable."""
    raw = (figure or "").strip().strip(".,")
    if not raw:
        return None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    s = (scale or "").lower()
    if s in _MILLION:
        value *= 1e6
    elif s in _BILLION:
        value *= 1e9
    return value


def extract_amount_and_date(text):
    """Amounts and dates sometimes sit inside the description string. Pull them
    out so they are not matched as text later."""
    amount = ""
    m = MONEY_RE.search(text or "")
    if m:
        value = money_value(m.group(1) or m.group(3), m.group(2) or m.group(4))
        amount = "" if value is None else f"{value:.2f}"
    # Stored as ISO or not at all: the summaries compare dates as strings.
    date = ""
    m = DATELINE_RE.search(text or "")
    if m:
        date = iso_date(m.group(1))
    return amount, date


# ------------------------------------------------------------------ assemble

PACKAGE_COLS = [
    "package_id", "project_id", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256",
    "description_lang", "lot_or_phase", "component_number", "component",
    "component_source", "component_doc_id",
    "glue_repairs", "is_rebid", "is_placeholder", "clean_version",
    "category", "method", "method_name", "method_source", "method_raw",
    "market_approach", "status", "status_raw", "status_source", "status_as_of",
    "planned_date", "revised_date", "estimated_amount", "currency",
    "amount_source", "actual_amount",
    "plan_version", "plan_disclosure_date", "in_latest_plan", "fetched_at",
]
NOTICE_COLS = [
    "notice_id", "project_id", "notice_type", "notice_status", "publication_date",
    "deadline_date", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256", "description_lang",
    "is_placeholder", "glue_repairs", "category", "method", "method_name",
    "country_name", "package_id", "package_link", "clean_version",
]
AWARD_COLS = [
    "contract_id", "project_id", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256",
    "description_lang", "is_placeholder", "glue_repairs",
    "clean_version", "signed_date", "no_objection_date", "total_amount", "currency",
    "category", "method", "method_name", "review_type", "supplier_name",
    "supplier_country", "supplier_amount", "region", "sector",
    "package_id", "package_link", "notice_ids",
]
SUPERSEDED_COLS = ["package_id", "project_id", "plan_version", "borrower_ref",
                   "borrower_ref_norm", "description", "status", "estimated_amount",
                   "superseded_by", "clean_version"]


def read_csv(path):
    if not os.path.exists(path):
        raise SystemExit(f"clean_procurement: {path} is missing - run "
                         f"src/wbg_portfolio/fetch/procurement.py first")
    return files.read_csv(path)


write_csv = files.write_csv


def clean_description(text, vocab, names, lang, own_ref, counters, comps=None, pid=""):
    """The order matters: other cells out, words repaired, then the lot or
    phase read - a marker read before the repair takes a broken word's last
    letters for a lot number ('Phase s')."""
    text, cells = split_cells(collapse(text))
    if cells:
        counters["descriptions_with_other_cells_cut"] += 1
    text, repairs = spacing.repair(text, vocab, names, lang)
    marks = split_markers(text)
    text = cut_stitched(collapse(marks["description"]), own_ref, counters)
    comp = None
    if comps is not None:
        text, comp = comps.strip_tail(pid, text)
        if comp:
            counters["component_cut_from_description"] += 1
    return text, repairs, marks, cells, comp


def clean_packages(rows, counters, vocab=None, names=None, comps=None):
    vocab = vocab or {}
    comps = comps or Components()
    out = []
    for r in rows:
        raw_desc = collapse(r["description"])
        lang = r.get("description_lang") or detect_lang(raw_desc)
        pid = r["project_id"]
        clean, repairs, marks, cells, comp = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "",
            counters, comps, pid)
        counters["glue_repairs_packages"] += repairs
        if not comp:
            comp = comps.in_cells(pid, " ".join(
                x for x in (cells, r.get("cells_raw") or "") if x))
        number, comp_name, comp_source, comp_doc = comp or ("", "", "", "")
        counters[f"component_source_{comp_source or 'none'}"] += 1
        stored_amount = r.get("estimated_amount") or ""
        amount_source = "plan" if stored_amount else ""
        amount_in_text, date_in_text = extract_amount_and_date(raw_desc)
        if not stored_amount and amount_in_text:
            stored_amount = amount_in_text
            amount_source = "description"
            counters["amount_read_from_text"] += 1
        planned = r.get("planned_date") or date_in_text
        if not r.get("planned_date") and date_in_text:
            counters["date_read_from_text"] += 1
        counters["packages_in"] += 1
        category = norm_category(r.get("category_raw") or "")
        method, method_source = resolve_method(dict(r, category=category))
        out.append({
            "package_version_id": r.get("package_version_id") or "",
            "project_id": pid,
            "borrower_ref": r["borrower_ref"],
            "borrower_ref_norm": norm_ref(r["borrower_ref"]),
            "description": raw_desc,
            "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "lot_or_phase": marks["lot_or_phase"],
            "component_number": number,
            "component": comp_name,
            "component_source": comp_source, "component_doc_id": comp_doc,
            "glue_repairs": repairs,
            "is_rebid": str(marks["is_rebid"]).lower(),
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "clean_version": CLEAN_VERSION,
            "category": category,
            "method": method,
            "method_name": METHOD_NAMES.get(method, ""),
            "method_source": method_source,
            "method_raw": r.get("method_raw") or "",
            "market_approach": norm_approach(r.get("market_approach") or ""),
            # Re-mapped here from the borrower's own word, so a change to STATUS_MAP needs a
            # re-clean, not a re-fetch.
            "status": norm_status(r.get("status_raw") or ""),
            "status_raw": r.get("status_raw") or "",
            "planned_date": planned,
            "revised_date": r.get("revised_date") or "",
            "estimated_amount": stored_amount,
            "currency": r.get("currency") or "USD",
            "amount_source": amount_source,
            "actual_amount": r.get("actual_amount") or "",
            "plan_version": r["plan_version"],
            "fetched_at": r["fetched_at"],
            "_plan_disclosure_date": r.get("plan_disclosure_date") or "",
            "plan_disclosure_date": r.get("plan_disclosure_date") or "",
        })
    return out


PDF_KEYS = ("plan_pdf_plans_read", "plan_pdf_plans_accepted", "plan_pdf_plans_rejected_by_guard",
            "packages_component_from_plan_pdf", "packages_amount_from_plan_pdf",
            "packages_plan_pdf_component_disagrees")
PDF_LINE = ("plan PDF: {plan_pdf_plans_read} plans read, {plan_pdf_plans_accepted} accepted, "
            "{plan_pdf_plans_rejected_by_guard} rejected by the guard; packages that gained a component "
            "{packages_component_from_plan_pdf}, an amount {packages_amount_from_plan_pdf}; "
            "component disagreements kept as the text reading had them "
            "{packages_plan_pdf_component_disagrees}\n")


def _components_differ(today_number, today_name, found):
    """Whether the PDF's component (number, name, ...) names another component than the text
    reading's: by number when both have one, else by name."""
    if today_number and found[0]:
        return today_number != found[0]
    if today_name and found[1]:
        return _flat(today_name) != _flat(found[1])
    return False


def merge_plan_pdf(packages, pdf, comps, min_share, counters):
    """Fill what the text reading left blank from the plan PDF's own columns.

    packages: the cleaned rows of every plan version (before dedupe); pdf: {plan document id:
    {"rows": [...], "unread": n}} from plan_pdf.read_all. A package is matched to a PDF row
    by plan document and normalised borrower reference. Per plan document:

    - Guard: the PDF's table is used only when at least min_share of its data rows carry a
      reference that is one of this plan's packages (rows whose reference could not be read
      count against it). A plan whose cell text is scrambled reads no reference and is
      rejected.
    - A reference printed twice in the PDF, or by two packages of the plan, is not matched
      (nothing is linked on a guess).
    - Component: only where the text reading found none. The PDF's cell goes through
      Components.in_cells, the matcher the text reading uses; component_source is "plan_pdf".
      Where the text reading has one and the PDF names another, the text reading stays and
      the disagreement is counted.
    - Estimated amount: only where the text reading has none (neither the plan's cell nor the
      description's figure); amount_source is "plan_pdf". A different amount is counted.
    Nothing the text reading produced is overwritten."""
    by_doc = defaultdict(list)
    for r in packages:
        by_doc[r["plan_version"]].append(r)
    for doc in sorted(pdf):
        rows = by_doc.get(doc)
        if not rows:
            counters["plan_pdf_not_in_any_plan"] += 1
            continue
        counters["plan_pdf_plans_read"] += 1
        data_rows = pdf[doc]["rows"]
        keys = Counter(plan_pdf.ref_key(norm_ref(r["borrower_ref"])) for r in rows)
        total = len(data_rows) + int(pdf[doc].get("unread") or 0)
        hit = sum(1 for d in data_rows if d["ref_key"] in keys)
        counters["plan_pdf_rows_read"] += total
        counters[f"plan_pdf_plan {doc}: rows read"] = total
        counters[f"plan_pdf_plan {doc}: rows matched"] = hit
        counters[f"plan_pdf_plan {doc}: packages"] = len(rows)
        if not total or hit / total < min_share:
            counters[f"plan_pdf_plan {doc}: rejected by the guard"] = 1
            counters["plan_pdf_plans_rejected_by_guard"] += 1
            counters["plan_pdf_rows_in_rejected_plans"] += total
            continue
        counters["plan_pdf_plans_accepted"] += 1
        counters["plan_pdf_rows_matched"] += hit
        printed = Counter(d["ref_key"] for d in data_rows)
        by_key = {d["ref_key"]: d for d in data_rows if printed[d["ref_key"]] == 1}
        for r in rows:
            key = plan_pdf.ref_key(norm_ref(r["borrower_ref"]))
            d = by_key.get(key)
            if d is None or keys[key] != 1:
                if key in printed:
                    counters["plan_pdf_rows_ambiguous_reference"] += 1
                continue
            cell = d["component_cell"]
            found = comps.in_cells(r["project_id"], cell) if cell else None
            if r["component_number"] or r["component"]:
                if found and _components_differ(r["component_number"], r["component"], found):
                    r["_plan_pdf_disagrees"] = 1
                    counters[f"plan_pdf_plan {doc}: component disagreements"] += 1
            elif found:
                r["component_number"], r["component"] = found[0], found[1]
                r["component_source"], r["component_doc_id"] = "plan_pdf", found[3]
                counters[f"plan_pdf_plan {doc}: components filled"] += 1
            if d["amount"]:
                if not r["estimated_amount"]:
                    r["estimated_amount"] = d["amount"]
                    r["amount_source"] = "plan_pdf"
                    counters[f"plan_pdf_plan {doc}: amounts filled"] += 1
                elif float(r["estimated_amount"]) != float(d["amount"]):
                    r["_plan_pdf_amount_differs"] = 1


def dedupe_packages(rows, counters):
    """One row per package: the newest plan version's row, whole."""
    # The key is the normalised reference ('EDGE- G13' and 'EDGE-G13' are one package).
    per_version = Counter((r["project_id"], r["plan_version"], r["borrower_ref_norm"])
                          for r in rows)
    shared = {(p, ref) for (p, _v, ref), n in per_version.items() if n > 1}
    # A plan that prints the same reference AND description twice with different figures,
    # status or dates lists two packages (EDGE-G1A at 13.0m and at 13.06m): the second and
    # later in a version are told apart by their order in it, so neither is lost behind the
    # other.
    occurrence = Counter()
    printed = set()
    groups = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["project_id"], r["plan_version"],
                                         r.get("package_version_id") or "")):
        same = (r["project_id"], r["plan_version"], r["borrower_ref_norm"],
                r.get("description_match"), r.get("estimated_amount"), r.get("actual_amount"),
                r.get("status"), r.get("planned_date"), r.get("revised_date"),
                r.get("method"), r.get("market_approach"), r.get("category"),
                r.get("component_number"))
        if same in printed:
            counters["package_rows_printed_twice_in_a_version"] += 1
            continue
        printed.add(same)
        key = (r["project_id"], r["borrower_ref_norm"])
        suffix = ""
        if key in shared:
            key += (r["description_match"],)
            suffix = ":" + files.sha_text(key[2])[:8]
        occurrence[(r["plan_version"],) + key] += 1
        n = occurrence[(r["plan_version"],) + key]
        if n > 1:
            key += (f"#{n}",)
            suffix += f":{n}"
            counters["packages_repeated_within_a_version"] += 1
        r["package_id"] = ":".join(key[:2]) + suffix
        groups[key].append(r)
    # The project's latest plan: every plan version disclosed on its most recent disclosure
    # date.
    latest_date = {}
    for r in rows:
        d = r["_plan_disclosure_date"]
        if d > latest_date.get(r["project_id"], ""):
            latest_date[r["project_id"]] = d
    kept, superseded = [], []
    for key, versions in groups.items():
        versions.sort(key=lambda x: (x["_plan_disclosure_date"], x["plan_version"]))
        newest = dict(versions[-1])
        newest_version = newest.get("plan_version", "")
        newest["in_latest_plan"] = str(
            newest["_plan_disclosure_date"] == latest_date[newest["project_id"]]).lower()
        kept.append(newest)

        for old in versions[:-1]:
            superseded.append({
                "package_id": old["package_id"], "project_id": old["project_id"],
                "plan_version": old["plan_version"], "borrower_ref": old["borrower_ref"],
                "borrower_ref_norm": old["borrower_ref_norm"],
                "description": old["description"], "status": old["status"],
                "estimated_amount": old["estimated_amount"],
                "superseded_by": newest_version, "clean_version": CLEAN_VERSION,
            })
        if len(versions) > 1:
            counters["packages_seen_in_more_than_one_version"] += 1
            counters["package_versions_superseded"] += len(versions) - 1
    for r in kept:
        r["_disclosed"] = r.pop("_plan_disclosure_date", None) or ""
    kept.sort(key=lambda r: (r["project_id"], r["package_id"], r["plan_version"]))
    superseded.sort(key=lambda r: (r["project_id"], r["package_id"], r["plan_version"]))
    counters["packages_out"] = len(kept)
    return kept, superseded


def resolve_status(kept, awards, counters):
    """Give every package the best-evidenced status there is, and say where it
    came from and as of when."""
    signed = {}
    for a in awards:
        d = a.get("signed_date") or ""
        if a.get("package_id") and d > signed.get(a["package_id"], ""):
            signed[a["package_id"]] = d
    for r in kept:
        cands = []
        # (date, precedence, ...): on the same date a signed contract is the firmer fact, so
        # it wins rather than the alphabet deciding.
        if r["status"] != "unknown":
            cands.append((r.get("_disclosed", ""), 0, r["status"], "plan"))
        d = signed.get(r["package_id"])
        if d and r["status"] not in CONTRACT_EXISTS:
            cands.append((d, 1, "Signed", "award"))
        if cands:
            when, _, st, src = max(cands)
            r["status"], r["status_source"], r["status_as_of"] = st, src, when
        else:
            r["status_source"], r["status_as_of"] = "none", ""
        counters[f"status_source_{r['status_source']}"] += 1
        r.pop("_disclosed", None)


def clean_notices(rows, counters, vocab=None, names=None):
    vocab = vocab or {}
    out = []
    for r in rows:
        raw = collapse(r["description"])
        lang = detect_lang(raw)
        clean, repairs, _, _, _ = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "", counters)
        counters["glue_repairs_notices"] += repairs
        counters["notices_in"] += 1
        counters["replacement_chars_removed"] += count_replacement_chars(r["description"])
        category = norm_category(r.get("category_raw") or "")
        # The notice interface gives the Bank's method code directly.
        method = r.get("method_code") or norm_method(r.get("method_raw") or "", category)
        out.append({
            "notice_id": r["notice_id"], "project_id": r["project_id"],
            "notice_type": r["notice_type"], "notice_status": r.get("notice_status") or "",
            "publication_date": r["publication_date"],
            "deadline_date": r["deadline_date"],
            "borrower_ref": r.get("borrower_ref") or "",
            "borrower_ref_norm": norm_ref(plan_table.chain_ref(r.get("borrower_ref"))),
            "description": raw, "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "glue_repairs": repairs,
            "category": category,
            "method": method or "unknown",
            "method_name": METHOD_NAMES.get(method, ""),
            "country_name": r.get("country_name") or "",
            "clean_version": CLEAN_VERSION,
        })
    return out


def clean_awards(rows, counters, vocab=None, names=None):
    vocab = vocab or {}
    out = []
    for r in rows:
        raw = collapse(r["description"])
        lang = detect_lang(raw)
        clean, repairs, _, _, _ = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "", counters)
        counters["glue_repairs_awards"] += repairs
        counters["awards_in"] += 1
        counters["replacement_chars_removed"] += count_replacement_chars(r["description"])
        category = norm_category(r.get("category_raw") or "")
        method = norm_method(r.get("method_raw") or "", category)
        out.append({
            "contract_id": r["contract_id"], "project_id": r["project_id"],
            "borrower_ref": r["borrower_ref"],
            "borrower_ref_norm": norm_ref(plan_table.chain_ref(r["borrower_ref"])),
            "description": raw, "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "glue_repairs": repairs,
            "clean_version": CLEAN_VERSION,
            "signed_date": r.get("signed_date") or "",
            "no_objection_date": r.get("no_objection_date") or "",
            "total_amount": r.get("total_amount") or "",
            "currency": r.get("currency") or "USD",
            "category": category,
            "method": method,
            "method_name": METHOD_NAMES.get(method, ""),
            "review_type": r.get("review_type") or "",
            "supplier_name": collapse(r.get("supplier_name")),
            "supplier_country": r.get("supplier_country") or "",
            "supplier_amount": r.get("supplier_amount") or "",
            "region": r.get("region") or "", "sector": r.get("sector") or "",
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    args = ap.parse_args()

    proc = where(args.data, "procurement")
    pkg_raw = read_csv(os.path.join(proc, "packages_raw.csv"))
    notices_raw = read_csv(os.path.join(proc, "notices_raw.csv"))
    awards_raw = read_csv(os.path.join(proc, "awards_raw.csv"))

    counters = Counter()
    vocab, names = spacing.corpus_vocab(
        [r["description"] for r in pkg_raw]
        + [r["description"] for r in notices_raw]
        + [r["description"] for r in awards_raw], args.data)
    comps = read_components(args.data)
    packages = clean_packages(pkg_raw, counters, vocab, names, comps)
    # The plan PDFs worth reading: the plan documents the published table draws on, one row
    # per package. A plan version the table never keeps can fill nothing. Found with the
    # dedupe's own grouping, on a copy, so this run's rows and counters are untouched.
    docs = {r["plan_version"] for r in
            dedupe_packages([dict(r) for r in packages], Counter())[0]}
    # The plan PDF's own columns fill what the text reading left blank (never overwrite).
    merge_plan_pdf(packages, plan_pdf.read_all(args.data, only=docs,
                                               read_new=control_panel.flag("plan_pdf.read_new")), comps,
                   float(control_panel.require("plan_pdf.min_match_share")), counters)
    kept, superseded = dedupe_packages(packages, counters)
    for r in kept:
        counters["packages_component_from_plan_pdf"] += r["component_source"] == "plan_pdf"
        counters["packages_amount_from_plan_pdf"] += r["amount_source"] == "plan_pdf"
        counters["packages_plan_pdf_component_disagrees"] += r.get("_plan_pdf_disagrees", 0)
        counters["packages_plan_pdf_amount_differs"] += r.get("_plan_pdf_amount_differs", 0)
    notices = clean_notices(notices_raw, counters, vocab, names)
    awards = clean_awards(awards_raw, counters, vocab, names)
    notice_links.link_all(notices, kept, counters, "notices")
    notice_links.link_all(awards, kept, counters, "awards")
    notice_links.link_awards_to_notices(awards, notices, counters)
    resolve_status(kept, awards, counters)
    # Coverage of the closed value sets, on the packages as written.
    for field in ("status", "method", "category"):
        c = Counter(r[field] for r in kept)
        counters[f"{field}_values"] = len(c)
        counters[f"{field}_unknown"] = c.get("unknown", 0)

    write_csv(os.path.join(proc, "packages.csv"), PACKAGE_COLS, kept)
    write_csv(os.path.join(proc, "notices.csv"), NOTICE_COLS, notices)
    write_csv(os.path.join(proc, "awards.csv"), AWARD_COLS, awards)
    write_csv(os.path.join(proc, "superseded_packages.csv"), SUPERSEDED_COLS, superseded)

    report = where(args.data, "reports", "clean_procurement.txt")
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"clean_version {CLEAN_VERSION}\n\n")
        fh.write(f"packages raw rows            {counters['packages_in']:,}\n")
        fh.write(f"packages (one row each)      {counters['packages_out']:,}\n")
        fh.write(f"package versions superseded  {counters['package_versions_superseded']:,}\n")
        fh.write(f"packages in >1 plan version  "
                 f"{counters['packages_seen_in_more_than_one_version']:,}\n")
        fh.write(f"notices rows                 {counters['notices_in']:,}\n")
        fh.write(f"awards rows                  {counters['awards_in']:,}\n")
        fh.write(f"amounts read out of the description text: "
                 f"{counters['amount_read_from_text']:,}\n")
        fh.write(f"dates read out of the description text:   "
                 f"{counters['date_read_from_text']:,}\n")
        fh.write(PDF_LINE.format(**{k: counters[k] for k in PDF_KEYS}))
        fh.write("\nvalue coverage on the packages written:\n")
        for field in ("category", "method", "status"):
            fh.write(f"  {field:<10} distinct={counters[f'{field}_values']:<5}"
                     f" unmapped={counters[f'{field}_unknown']:,}\n")
        fh.write("\nall counters:\n")
        for key in sorted(counters):
            if key.endswith("_values"):
                continue
            fh.write(f"  {key:<44}{counters[key]:,}\n")

    print(f"packages {counters['packages_out']:,} (from {counters['packages_in']:,} "
          f"rows), superseded {counters['package_versions_superseded']:,}")
    print(f"notices {counters['notices_in']:,}  awards {counters['awards_in']:,}")
    print(PDF_LINE.format(**{k: counters[k] for k in PDF_KEYS}), end="")
    print(f"wrote {proc}/{{packages,notices,awards,superseded_packages}}.csv")
    return 0


if __name__ == "__main__":
    sys.exit(long_steps.exit_status(main()))
