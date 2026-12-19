"""Clean one description: fold characters, cut the other cells and a stitched-on record, read
the lot, phase and rebid marks, name the language, flag a placeholder, and normalise a reference.

The vocabulary repair is spacing.py; the component a description ends with is component_match.py.
"""
import re
import unicodedata
from collections import Counter

from wbg_portfolio.fetch import plan_table
from wbg_portfolio.prepare.text_rules import fold_chars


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


def enum_key(value):
    """The lookup key for a closed value set: collapsed, unaccented, casefolded."""
    stripped = unicodedata.normalize("NFKD", collapse(value))
    stripped = "".join(c for c in stripped if not unicodedata.combining(c))
    return stripped.replace("\u2019", "'").casefold().strip(" .:;")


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
