"""The closed value sets of a plan: status, procurement method, category and market approach,
read from the words a plan prints (word lists in fetch/procurement_vocab.json)."""
import re

from wbg_portfolio.fetch import plan_table
from wbg_portfolio.prepare.description_text import collapse, enum_key, norm_ref


# The status as STEP prints it, in STEP's own English words.
STATUS_MAP = plan_table.VOCAB["status_map"]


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
